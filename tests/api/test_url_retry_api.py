"""失败 URL 手动重试 API 测试：重置入队与任务统计修复。

覆盖：
- 重试失败 URL：状态重置 pending、last_error 清空、retry_count +1；
- 任务统计修复：failed_urls 同步扣减（补抓后按实际结果回填）；
- config 写入一次性 retry_urls 补抓清单（dispatcher 消费）；
- 任务运行中重试 409；未匹配任何 failed URL 时统计与状态不变。
"""

from httpx import AsyncClient
from sqlalchemy import text


async def _create_task(client: AsyncClient, headers: dict, name: str) -> int:
    resp = await client.post(
        "/api/v1/tasks",
        headers=headers,
        json={
            "task_name": name,
            "seed_urls": ["https://example.com/"],
            "max_depth": 1,
            "max_pages": 10,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _insert_failed_urls(session, task_id: int) -> list[int]:
    """插入 2 条 failed URL 并返回 id，同时设置任务 failed_urls=2。"""
    rows = (
        await session.execute(
            text(
                """
                INSERT INTO crawl_url (
                    task_id, url, normalized_url, url_hash, domain, depth,
                    status, retry_count, last_error
                )
                VALUES
                  (:tid, 'https://example.com/fail-1', 'https://example.com/fail-1', 'rh1',
                   'example.com', 0, 'failed', 0, 'timeout'),
                  (:tid, 'https://example.com/fail-2', 'https://example.com/fail-2', 'rh2',
                   'example.com', 0, 'failed', 0, 'HTTP 412')
                RETURNING id
                """
            ),
            {"tid": task_id},
        )
    ).fetchall()
    ids = [int(r.id) for r in rows]
    await session.execute(
        text("UPDATE crawl_task SET failed_urls = 2 WHERE id = :tid"), {"tid": task_id}
    )
    await session.commit()
    return ids


async def test_retry_failed_urls_resets_and_fixes_stats(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """重试失败 URL：重置 pending、清错误、计数扣减、重试次数递增、写入补抓清单。"""
    task_id = await _create_task(client, auth_headers, "it_url_retry")
    ids = await _insert_failed_urls(pg_session, task_id)

    resp = await client.post(
        f"/api/v1/tasks/{task_id}/urls/retry",
        headers=auth_headers,
        json={"url_ids": ids},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["reset_count"] == 2
    assert data["task_status"] == "pending"

    # URL 行：failed -> pending，last_error 清空，retry_count 递增（种子 URL 不受影响）
    url_rows = (
        await pg_session.execute(
            text(
                """
                SELECT url, status, last_error, retry_count
                FROM crawl_url WHERE task_id = :tid
                """
            ),
            {"tid": task_id},
        )
    ).fetchall()
    for r in url_rows:
        if r.url.startswith("https://example.com/fail-"):
            assert r.status == "pending"
            assert r.last_error is None
            assert r.retry_count == 1

    # 任务统计修复：failed_urls 扣减至 0；config 写入一次性补抓清单
    task_row = (
        await pg_session.execute(
            text(
                """
                SELECT task_status, failed_urls, config
                FROM crawl_task WHERE id = :tid
                """
            ),
            {"tid": task_id},
        )
    ).fetchone()
    assert task_row.task_status == "pending"
    assert task_row.failed_urls == 0
    retry_entries = (task_row.config or {}).get("retry_urls") or []
    assert {e["url"] for e in retry_entries} == {
        "https://example.com/fail-1",
        "https://example.com/fail-2",
    }


async def test_retry_while_running_conflict(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """任务运行中禁止重试：409。"""
    task_id = await _create_task(client, auth_headers, "it_url_retry_running")
    await pg_session.execute(
        text("UPDATE crawl_task SET task_status = 'running' WHERE id = :tid"),
        {"tid": task_id},
    )
    await pg_session.commit()

    resp = await client.post(
        f"/api/v1/tasks/{task_id}/urls/retry",
        headers=auth_headers,
        json={"url_ids": [1]},
    )
    assert resp.status_code == 409


async def test_retry_no_matched_failed_urls(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """未匹配任何 failed URL：reset_count=0，任务统计与状态均不被改动。"""
    task_id = await _create_task(client, auth_headers, "it_url_retry_none")
    await pg_session.execute(
        text(
            """
            UPDATE crawl_task SET task_status = 'completed', failed_urls = 1
            WHERE id = :tid
            """
        ),
        {"tid": task_id},
    )
    await pg_session.commit()

    resp = await client.post(
        f"/api/v1/tasks/{task_id}/urls/retry",
        headers=auth_headers,
        json={"url_ids": [99999999]},
    )
    assert resp.status_code == 200
    assert resp.json()["reset_count"] == 0

    row = (
        await pg_session.execute(
            text("SELECT failed_urls, task_status FROM crawl_task WHERE id = :tid"),
            {"tid": task_id},
        )
    ).fetchone()
    assert row.failed_urls == 1
    assert row.task_status == "completed"
