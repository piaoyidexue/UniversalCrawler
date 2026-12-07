"""任务异常事件流水 API 测试：查询/过滤/排序与任务 last_error 摘要透出。"""

from crawler.storage import repositories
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


async def test_task_errors_endpoint_pagination_and_filter(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """异常流水：最新在前分页返回，可按阶段过滤，非法阶段 422，任务不存在 404。"""
    task_id = await _create_task(client, auth_headers, "it_errors_endpoint")

    # 写入 3 条流水：crawl/http_error、parse/parse_error、dispatcher/launch_failure
    async with pg_session.begin():
        for stage, error_type, message, ctx in [
            (
                "crawl",
                "http_error",
                "HTTP 412",
                {"url": "https://example.com/", "status_code": 412},
            ),
            ("parse", "parse_error", "boom", {"page_id": 1}),
            ("dispatcher", "launch_failure", "failed to spawn worker subprocess", {}),
        ]:
            await repositories.ErrorRepository.record_task_error(
                pg_session,
                task_id=task_id,
                stage=stage,
                error_type=error_type,
                message=message,
                context=ctx,
            )

    # 全量查询：按 id DESC（最新在前）
    resp = await client.get(f"/api/v1/tasks/{task_id}/errors", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 3
    assert [item["stage"] for item in data["items"]] == [
        "dispatcher",
        "parse",
        "crawl",
    ]
    first = data["items"][0]
    assert first["error_type"] == "launch_failure"
    assert first["context"] == {}
    assert data["items"][2]["context"] == {
        "url": "https://example.com/",
        "status_code": 412,
    }

    # stage 过滤
    resp = await client.get(
        f"/api/v1/tasks/{task_id}/errors",
        headers=auth_headers,
        params={"stage": "crawl"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["stage"] == "crawl"
    assert data["items"][0]["message"] == "HTTP 412"

    # 非法 stage
    resp = await client.get(
        f"/api/v1/tasks/{task_id}/errors",
        headers=auth_headers,
        params={"stage": "exploded"},
    )
    assert resp.status_code == 422

    # 任务不存在
    resp = await client.get("/api/v1/tasks/99999999/errors", headers=auth_headers)
    assert resp.status_code == 404


async def test_task_detail_exposes_last_error(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """任务详情与列表返回 last_error 摘要；无异常时为空。"""
    task_id = await _create_task(client, auth_headers, "it_detail_last_error")

    # 无异常：last_error 为空
    resp = await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["last_error"] is None

    # 模拟 dispatcher 兜底：任务置 failed 并写 last_error
    await pg_session.execute(
        text("UPDATE crawl_task SET task_status = 'failed', last_error = :err WHERE id = :tid"),
        {"tid": task_id, "err": "worker exited with code 1"},
    )
    await pg_session.commit()

    resp = await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["last_error"] == "worker exited with code 1"

    # 任务列表同样透出
    resp = await client.get(
        "/api/v1/tasks", headers=auth_headers, params={"keyword": "detail_last_error"}
    )
    assert resp.status_code == 200
    item = next(i for i in resp.json()["items"] if i["id"] == task_id)
    assert item["last_error"] == "worker exited with code 1"


async def test_set_task_status_writes_last_error(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """set_task_status(error=...) 仅在 failed 时写入 last_error，completed 不写。"""
    task_id = await _create_task(client, auth_headers, "it_status_error_param")

    await repositories.TaskRepository.set_task_status(
        pg_session, task_id, "failed", error="boom boom"
    )
    await pg_session.commit()
    row = (
        await pg_session.execute(
            text("SELECT task_status, last_error FROM crawl_task WHERE id = :tid"),
            {"tid": task_id},
        )
    ).fetchone()
    assert row.task_status == "failed"
    assert row.last_error == "boom boom"

    # completed 不带 error：last_error 保持不变（failed 历史仍可查）
    await repositories.TaskRepository.set_task_status(pg_session, task_id, "completed")
    await pg_session.commit()
    row = (
        await pg_session.execute(
            text("SELECT task_status, last_error FROM crawl_task WHERE id = :tid"),
            {"tid": task_id},
        )
    ).fetchone()
    assert row.task_status == "completed"
    assert row.last_error == "boom boom"
