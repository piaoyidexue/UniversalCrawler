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


async def test_create_task_with_json_api_config(client: AsyncClient, auth_headers: dict) -> None:
    """创建任务时声明 json_api_config：写入 task config，详情可回读。

    种子域名用 example.com（IANA 保留域，DNS 真实解析到公网 IP 可通过 SSRF 校验）；
    api.example.com 无 DNS 记录会被 SSRF 拦截。
    """
    resp = await client.post(
        "/api/v1/tasks",
        headers=auth_headers,
        json={
            "task_name": "it_json_api_config",
            "seed_urls": ["https://example.com/list.json"],
            "max_depth": 2,
            "max_pages": 100,
            "json_api_config": {
                "pagination": "page_param",
                "page_param": "page",
                "page_size_param": "size",
                "page_size": 20,
                "list_path": "data.item",
                "total_path": "data.numFound",
                "detail_url_template": "https://example.com/detail/{id}.json",
                "ok_code": "0000",
            },
        },
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["id"]

    resp = await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    assert resp.status_code == 200
    cfg = resp.json()["config"]["json_api_config"]
    assert cfg["list_path"] == "data.item"
    assert cfg["detail_url_template"] == "https://example.com/detail/{id}.json"


async def test_create_task_json_api_template_cross_domain_rejected(
    client: AsyncClient, auth_headers: dict
) -> None:
    """detail_url_template 域名不属于种子域名时 422（防跨域 SSRF 扩散）。

    模板域名只做字符串比对不做 DNS 解析，因此可用无 DNS 记录的域名验证。
    """
    resp = await client.post(
        "/api/v1/tasks",
        headers=auth_headers,
        json={
            "task_name": "it_json_api_bad_template",
            "seed_urls": ["https://example.com/list.json"],
            "max_depth": 2,
            "max_pages": 100,
            "json_api_config": {
                "pagination": "none",
                "list_path": "data",
                "detail_url_template": "https://evil.example.org/detail/{id}.json",
            },
        },
    )
    assert resp.status_code == 422
    assert "detail_url_template" in resp.text


async def test_create_task_json_api_optional_fields_defaults(
    client: AsyncClient, auth_headers: dict
) -> None:
    """仅声明最小 json_api_config：可选字段走后端默认值（total_path 等为 null）。"""
    resp = await client.post(
        "/api/v1/tasks",
        headers=auth_headers,
        json={
            "task_name": "it_json_api_minimal",
            "seed_urls": ["https://example.com/list.json"],
            "max_depth": 1,
            "max_pages": 10,
            "json_api_config": {"list_path": "data.rows"},
        },
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["id"]

    resp = await client.get(f"/api/v1/tasks/{task_id}", headers=auth_headers)
    cfg = resp.json()["config"]["json_api_config"]
    assert cfg["list_path"] == "data.rows"
    assert cfg["pagination"] == "none"
    assert cfg["ok_code"] == "0000"
    # model_dump(exclude_none=True)：未声明的可选字段不入库（读取为 None）
    assert cfg.get("total_path") is None
    assert cfg.get("detail_url_template") is None
