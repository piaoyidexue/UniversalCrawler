"""任务管理 API 状态机与详情统计测试（T6.15）。

覆盖：
- 创建 -> 列表/详情闭环；
- pause/resume/cancel 状态机（含非法状态转移 409）；
- 运行中任务禁止软删除；
- 任务详情的域名分布统计与抓取方式统计；
- 日志按字节偏移读取（无日志文件 404）。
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


async def _set_task_status(session, task_id: int, status: str) -> None:
    """直接更新任务状态（模拟 dispatcher 状态流转）。"""
    await session.execute(
        text("UPDATE crawl_task SET task_status = :s WHERE id = :tid"),
        {"s": status, "tid": task_id},
    )
    await session.commit()


async def test_create_list_detail(client: AsyncClient, auth_headers: dict) -> None:
    """创建任务后列表可按关键词过滤，详情返回 config 与统计。"""
    task_id = await _create_task(client, auth_headers, "it_create_list_detail")

    resp = await client.get(
        "/api/v1/tasks", headers=auth_headers, params={"keyword": "create_list"}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 1
    assert any(item["id"] == task_id for item in data["items"])

    resp = await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["task_status"] == "pending"
    assert detail["max_pages"] == 10
    assert detail["config"]["seed_urls"] == ["https://example.com/"]
    # 创建任务会预写种子 URL，域名分布含 example.com 1 条
    assert detail["domain_stats"][0]["domain"] == "example.com"
    assert detail["domain_stats"][0]["total"] == 1
    assert detail["fetch_stats"] == []


async def test_pause_resume_cancel_state_machine(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """pause/resume/cancel 状态机与非法状态转移。"""
    task_id = await _create_task(client, auth_headers, "it_state_machine")

    # pending 不可 pause
    resp = await client.post(f"/api/v1/tasks/{task_id}/pause", headers=auth_headers)
    assert resp.status_code == 409

    # running -> pause：写入 control_signal，由 dispatcher 消费
    await _set_task_status(pg_session, task_id, "running")
    resp = await client.post(f"/api/v1/tasks/{task_id}/pause", headers=auth_headers)
    assert resp.status_code == 200
    row = (
        await pg_session.execute(
            text("SELECT control_signal FROM crawl_task WHERE id = :tid"), {"tid": task_id}
        )
    ).scalar_one()
    assert row == "pause"

    # running 时 resume 幂等返回
    resp = await client.post(f"/api/v1/tasks/{task_id}/resume", headers=auth_headers)
    assert resp.status_code == 200

    # paused -> resume：回到 pending
    await _set_task_status(pg_session, task_id, "paused")
    resp = await client.post(f"/api/v1/tasks/{task_id}/resume", headers=auth_headers)
    assert resp.status_code == 200
    status = (
        await pg_session.execute(
            text("SELECT task_status FROM crawl_task WHERE id = :tid"), {"tid": task_id}
        )
    ).scalar_one()
    assert status == "pending"

    # pending -> cancel：直接置 cancelled
    resp = await client.post(f"/api/v1/tasks/{task_id}/cancel", headers=auth_headers)
    assert resp.status_code == 200
    status = (
        await pg_session.execute(
            text("SELECT task_status FROM crawl_task WHERE id = :tid"), {"tid": task_id}
        )
    ).scalar_one()
    assert status == "cancelled"

    # cancelled 再 cancel 幂等
    resp = await client.post(f"/api/v1/tasks/{task_id}/cancel", headers=auth_headers)
    assert resp.status_code == 200

    # cancelled 不可 resume
    resp = await client.post(f"/api/v1/tasks/{task_id}/resume", headers=auth_headers)
    assert resp.status_code == 409


async def test_running_task_delete_blocked(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """运行中任务禁止软删除；终态任务可删除且详情 404。"""
    task_id = await _create_task(client, auth_headers, "it_delete_guard")
    await _set_task_status(pg_session, task_id, "running")

    resp = await client.delete(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 409

    await _set_task_status(pg_session, task_id, "cancelled")
    resp = await client.delete(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 404


async def test_task_detail_domain_stats(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """详情返回域名分布与错误 Top N 统计。"""
    task_id = await _create_task(client, auth_headers, "it_detail_stats")

    # 插入 3 条 URL（2 域名：1 成功 2 失败）
    await pg_session.execute(
        text(
            """
            INSERT INTO crawl_url (
                task_id, url, normalized_url, url_hash, domain, depth, status, last_error
            )
            VALUES
              (:tid, 'https://a.example.com/1', 'https://a.example.com/1', 'h1',
               'a.example.com', 0, 'completed', NULL),
              (:tid, 'https://a.example.com/2', 'https://a.example.com/2', 'h2',
               'a.example.com', 0, 'failed', 'timeout'),
              (:tid, 'https://b.example.com/3', 'https://b.example.com/3', 'h3',
               'b.example.com', 0, 'failed', 'timeout')
            """
        ),
        {"tid": task_id},
    )
    await pg_session.commit()

    resp = await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 200
    detail = resp.json()
    by_domain = {d["domain"]: d for d in detail["domain_stats"]}
    assert by_domain["a.example.com"]["total"] == 2
    assert by_domain["a.example.com"]["crawled"] == 1
    assert by_domain["a.example.com"]["failed"] == 1
    assert by_domain["b.example.com"]["total"] == 1
    assert detail["top_errors"][0]["error_message"] == "timeout"
    assert detail["top_errors"][0]["count"] == 2


async def test_logs_not_found(client: AsyncClient, auth_headers: dict) -> None:
    """无日志文件的任务返回 404。"""
    resp = await client.get("/api/v1/tasks/99999999/logs", headers=auth_headers)
    assert resp.status_code == 404


async def test_task_not_found(client: AsyncClient, auth_headers: dict) -> None:
    """不存在的任务详情/控制接口 404。"""
    assert (await client.get("/api/v1/tasks/99999999", headers=auth_headers)).status_code == 404
    assert (
        await client.post("/api/v1/tasks/99999999/pause", headers=auth_headers)
    ).status_code == 404


async def test_invalid_status_filter(client: AsyncClient, auth_headers: dict) -> None:
    """非法状态过滤参数 422。"""
    resp = await client.get("/api/v1/tasks", headers=auth_headers, params={"status": "exploded"})
    assert resp.status_code == 422
