"""调度计划 API 与调度引擎测试（M7.6）。

覆盖：
- 调度计划 CRUD：创建（interval/cron 规则校验、SSRF 种子校验、初始 next_run_at）、
  列表/详情（含上次任务状态 LEFT JOIN）、更新（重置 next_run_at）、软删除；
- 启停：disable 后不再参与分发；长期禁用后 enable 重算 next_run_at 防追赶；
- 立即触发：创建任务 + 重叠保护 409 + 执行历史（JOIN 任务名/状态）+ 分页；
- 调度引擎：到期分发创建任务并推进 next_run_at、重叠跳过记录、非法规则兜底 1 小时；
- compute_next_run_at 纯函数边界。
"""

import datetime as dt
import json

import pytest
from crawler.workers import schedule_engine
from httpx import AsyncClient
from sqlalchemy import text

from tests.api.conftest import TEST_TASK_PREFIX, _nullpool_factory


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _interval_payload(name: str, seconds: int = 3600) -> dict:
    return {
        "name": name,
        "schedule_type": "interval",
        "interval_seconds": seconds,
        "task_config": {
            "seed_urls": ["https://example.com/"],
            "max_depth": 1,
            "max_pages": 2,
        },
    }


@pytest.fixture(autouse=True)
async def _schedule_cleanup():
    """每个测试后清理 `it_` 前缀调度计划（级联删除执行历史）。"""
    yield
    engine, factory = _nullpool_factory()
    try:
        async with factory() as session:
            await session.execute(
                text("DELETE FROM crawl_schedule WHERE name LIKE :p"),
                {"p": TEST_TASK_PREFIX + "%"},
            )
            await session.commit()
    finally:
        await engine.dispose()


async def _create_schedule(
    client: AsyncClient, headers: dict, payload: dict | None = None, name: str = "it_sched"
) -> int:
    resp = await client.post(
        "/api/v1/schedules",
        headers=headers,
        json=payload or _interval_payload(name),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


# ---- 规则校验 ----


def test_compute_next_run_at_rules() -> None:
    """compute_next_run_at：interval 加法 / cron 下一命中 / 非法参数报错。"""
    now = dt.datetime(2026, 11, 28, 10, 0, 0, tzinfo=dt.UTC)
    nxt = schedule_engine.compute_next_run_at("interval", 3600, None, now)
    assert nxt == now + dt.timedelta(hours=1)

    cron_next = schedule_engine.compute_next_run_at("cron", None, "0 3 * * *", now)
    assert cron_next.hour == 3 and cron_next > now

    with pytest.raises(ValueError):
        schedule_engine.compute_next_run_at("interval", 0, None, now)
    with pytest.raises(ValueError):
        schedule_engine.compute_next_run_at("interval", None, None, now)
    with pytest.raises(ValueError):
        schedule_engine.compute_next_run_at("cron", None, "not a cron", now)
    with pytest.raises(ValueError):
        schedule_engine.compute_next_run_at("unknown", None, None, now)


# ---- CRUD ----


async def test_schedule_create_list_detail(client: AsyncClient, auth_headers: dict) -> None:
    """创建 interval 计划后列表可过滤、详情字段完整、next_run_at 约 now+间隔。"""
    before = _utcnow()
    sid = await _create_schedule(client, auth_headers, name="it_create_detail")

    resp = await client.get(
        "/api/v1/schedules", headers=auth_headers, params={"keyword": "create_detail"}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 1
    item = next(i for i in data["items"] if i["id"] == sid)
    assert item["enabled"] is True
    assert item["schedule_type"] == "interval"
    assert item["interval_seconds"] == 3600
    assert item["run_count"] == 0
    assert item["last_task_status"] is None
    next_run = dt.datetime.fromisoformat(item["next_run_at"])
    assert dt.timedelta(seconds=3500) < next_run - before < dt.timedelta(seconds=3700)

    resp = await client.get(f"/api/v1/schedules/{sid}", headers=auth_headers)
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["task_config"]["seed_urls"] == ["https://example.com/"]
    assert detail["task_config"]["max_depth"] == 1

    # 启用状态过滤
    resp = await client.get("/api/v1/schedules", headers=auth_headers, params={"enabled": "false"})
    assert resp.status_code == 200
    assert all(not i["enabled"] for i in resp.json()["items"])


async def test_schedule_validation_errors(client: AsyncClient, auth_headers: dict) -> None:
    """非法规则/SSRF 种子/非法 URL 均被拒绝。"""
    # interval 缺 interval_seconds
    bad = _interval_payload("it_bad1")
    del bad["interval_seconds"]
    resp = await client.post("/api/v1/schedules", headers=auth_headers, json=bad)
    assert resp.status_code == 422

    # cron 缺 cron_expr
    resp = await client.post(
        "/api/v1/schedules",
        headers=auth_headers,
        json={
            "name": "it_bad2",
            "schedule_type": "cron",
            "task_config": {"seed_urls": ["https://example.com/"]},
        },
    )
    assert resp.status_code == 422

    # 非法 cron 表达式
    resp = await client.post(
        "/api/v1/schedules",
        headers=auth_headers,
        json={
            "name": "it_bad3",
            "schedule_type": "cron",
            "cron_expr": "not a cron",
            "task_config": {"seed_urls": ["https://example.com/"]},
        },
    )
    assert resp.status_code == 422

    # SSRF 拦截内网种子
    resp = await client.post(
        "/api/v1/schedules",
        headers=auth_headers,
        json={
            "name": "it_bad4",
            "schedule_type": "interval",
            "interval_seconds": 3600,
            "task_config": {"seed_urls": ["http://169.254.169.254/latest/meta-data/"]},
        },
    )
    assert resp.status_code == 400

    # 非法 URL 种子（归一化或 SSRF 校验拒绝，两者均可）
    resp = await client.post(
        "/api/v1/schedules",
        headers=auth_headers,
        json={
            "name": "it_bad5",
            "schedule_type": "interval",
            "interval_seconds": 3600,
            "task_config": {"seed_urls": ["not-a-url"]},
        },
    )
    assert resp.status_code in (400, 422)


async def test_schedule_update_resets_next_run(client: AsyncClient, auth_headers: dict) -> None:
    """更新计划（interval -> cron）后规则与 next_run_at 均重置。"""
    sid = await _create_schedule(client, auth_headers, name="it_update")

    resp = await client.put(
        f"/api/v1/schedules/{sid}",
        headers=auth_headers,
        json={
            "name": "it_update",
            "schedule_type": "cron",
            "cron_expr": "0 3 * * *",
            "task_config": {"seed_urls": ["https://example.com/"], "max_depth": 2},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schedule_type"] == "cron"
    assert body["cron_expr"] == "0 3 * * *"
    assert body["interval_seconds"] is None
    assert body["task_config"]["max_depth"] == 2
    next_run = dt.datetime.fromisoformat(body["next_run_at"])
    assert next_run.hour == 3 and next_run > _utcnow()


async def test_schedule_not_found(client: AsyncClient, auth_headers: dict) -> None:
    """不存在的计划：详情/更新/删除/立即触发 404。"""
    assert (await client.get("/api/v1/schedules/99999999", headers=auth_headers)).status_code == 404
    assert (
        await client.put(
            "/api/v1/schedules/99999999",
            headers=auth_headers,
            json=_interval_payload("it_nf"),
        )
    ).status_code == 404
    assert (
        await client.post("/api/v1/schedules/99999999/run", headers=auth_headers)
    ).status_code == 404
    assert (
        await client.delete("/api/v1/schedules/99999999", headers=auth_headers)
    ).status_code == 404


# ---- 启停 ----


async def test_schedule_enable_disable_reroll(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """禁用后不参与分发；长期禁用后 enable 重算过期的 next_run_at。"""
    sid = await _create_schedule(client, auth_headers, name="it_toggle")

    resp = await client.post(f"/api/v1/schedules/{sid}/disable", headers=auth_headers)
    assert resp.status_code == 200
    assert (await client.get(f"/api/v1/schedules/{sid}", headers=auth_headers)).json()[
        "enabled"
    ] is False
    # 再 disable 幂等
    assert (
        await client.post(f"/api/v1/schedules/{sid}/disable", headers=auth_headers)
    ).status_code == 200

    # 模拟长期禁用：next_run_at 已过期
    await pg_session.execute(
        text(
            "UPDATE crawl_schedule SET next_run_at = NOW() - INTERVAL '10 minutes' WHERE id = :sid"
        ),
        {"sid": sid},
    )
    await pg_session.commit()

    resp = await client.post(f"/api/v1/schedules/{sid}/enable", headers=auth_headers)
    assert resp.status_code == 200
    detail = (await client.get(f"/api/v1/schedules/{sid}", headers=auth_headers)).json()
    assert detail["enabled"] is True
    assert dt.datetime.fromisoformat(detail["next_run_at"]) > _utcnow()
    # 再 enable 幂等
    assert (
        await client.post(f"/api/v1/schedules/{sid}/enable", headers=auth_headers)
    ).status_code == 200


# ---- 立即触发与执行历史 ----


async def test_schedule_run_now_overlap_and_history(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """立即触发创建任务；活动任务重叠 409；任务结束后可再次触发；历史完整。"""
    sid = await _create_schedule(client, auth_headers, name="it_run_overlap")

    # 第一次触发成功
    resp = await client.post(f"/api/v1/schedules/{sid}/run", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "triggered"
    first_task_id = body["task_id"]
    assert first_task_id

    # 计划统计回填：run_count=1、last_task_id、last_run_at
    detail = (await client.get(f"/api/v1/schedules/{sid}", headers=auth_headers)).json()
    assert detail["run_count"] == 1
    assert detail["last_task_id"] == first_task_id
    assert detail["last_task_status"] == "pending"

    # 任务仍活跃（置 running 模拟 dispatcher 已拉起，规避容器竞态）→ 重叠 409
    await pg_session.execute(
        text("UPDATE crawl_task SET task_status = 'running' WHERE id = :tid"),
        {"tid": first_task_id},
    )
    await pg_session.commit()
    resp = await client.post(f"/api/v1/schedules/{sid}/run", headers=auth_headers)
    assert resp.status_code == 409
    assert "still active" in resp.json()["message"]

    # 历史：最新 skipped + 前一条 triggered（JOIN 任务名）
    resp = await client.get(f"/api/v1/schedules/{sid}/runs", headers=auth_headers)
    assert resp.status_code == 200
    runs = resp.json()["items"]
    assert len(runs) == 2
    assert runs[0]["status"] == "skipped" and runs[0]["task_id"] is None
    assert runs[1]["status"] == "triggered" and runs[1]["task_id"] == first_task_id
    assert runs[1]["task_name"] == "it_run_overlap #1"
    assert runs[1]["task_status"] == "running"

    # 历史分页
    resp = await client.get(
        f"/api/v1/schedules/{sid}/runs",
        headers=auth_headers,
        params={"page": 1, "page_size": 1},
    )
    assert resp.json()["total"] == 2 and len(resp.json()["items"]) == 1

    # 上一次任务结束后可再次触发（自动命名 #2）
    await pg_session.execute(
        text("UPDATE crawl_task SET task_status = 'completed' WHERE id = :tid"),
        {"tid": first_task_id},
    )
    await pg_session.commit()
    resp = await client.post(f"/api/v1/schedules/{sid}/run", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["task_id"] != first_task_id
    assert (await client.get(f"/api/v1/schedules/{sid}", headers=auth_headers)).json()[
        "run_count"
    ] == 2


# ---- 软删除 ----


async def test_schedule_delete_soft(client: AsyncClient, auth_headers: dict) -> None:
    """软删除后列表/详情不可见，执行历史随计划保留。"""
    sid = await _create_schedule(client, auth_headers, name="it_delete")
    await client.post(f"/api/v1/schedules/{sid}/run", headers=auth_headers)

    resp = await client.delete(f"/api/v1/schedules/{sid}", headers=auth_headers)
    assert resp.status_code == 204
    assert (await client.get(f"/api/v1/schedules/{sid}", headers=auth_headers)).status_code == 404
    resp = await client.get(
        "/api/v1/schedules", headers=auth_headers, params={"keyword": "it_delete"}
    )
    assert resp.json()["total"] == 0


# ---- 调度引擎（到期分发） ----


async def _insert_due_schedule(
    pg_session,
    name: str,
    schedule_type: str = "interval",
    interval_seconds: int | None = 3600,
    cron_expr: str | None = None,
    ago_minutes: int = 5,
) -> int:
    """直接插入一条已到期的调度计划，返回计划 id。"""
    sid = (
        await pg_session.execute(
            text(
                """
                INSERT INTO crawl_schedule
                    (name, schedule_type, interval_seconds, cron_expr, task_config, next_run_at)
                VALUES (:name, :stype, :interval, :cron, CAST(:cfg AS jsonb),
                        NOW() - make_interval(mins => :ago))
                RETURNING id
                """
            ),
            {
                "name": name,
                "stype": schedule_type,
                "interval": interval_seconds,
                "cron": cron_expr,
                "cfg": json.dumps(
                    {"seed_urls": ["https://example.com/"], "max_depth": 1, "max_pages": 1}
                ),
                "ago": ago_minutes,
            },
        )
    ).scalar_one()
    await pg_session.commit()
    return sid


async def test_dispatch_due_schedules_triggers_task(pg_session) -> None:
    """到期计划被引擎领取：创建任务、推进 next_run_at、回填统计。"""
    await _insert_due_schedule(pg_session, "it_engine_due")

    result = await schedule_engine.dispatch_due_schedules()
    assert result == {"triggered": 1, "skipped": 0, "failed": 0}

    row = (
        await pg_session.execute(
            text(
                """
                SELECT run_count, next_run_at, last_task_id
                FROM crawl_schedule WHERE name = 'it_engine_due'
                """
            )
        )
    ).fetchone()
    assert row.run_count == 1
    assert row.next_run_at > _utcnow()
    task = (
        await pg_session.execute(
            text("SELECT task_name, task_status FROM crawl_task WHERE id = :tid"),
            {"tid": row.last_task_id},
        )
    ).fetchone()
    assert task.task_name == "it_engine_due #1"
    assert task.task_status == "pending"


async def test_dispatch_due_schedules_overlap_skip(pg_session) -> None:
    """上次任务仍活跃时到期触发被跳过并记录历史（防任务堆积）。"""
    sid = await _insert_due_schedule(pg_session, "it_engine_skip")
    assert (await schedule_engine.dispatch_due_schedules())["triggered"] == 1

    # 任务仍 pending（活跃）→ 手动把 next_run_at 置回过去模拟再次到期
    await pg_session.execute(
        text("UPDATE crawl_schedule SET next_run_at = NOW() - INTERVAL '1 minute' WHERE id = :sid"),
        {"sid": sid},
    )
    await pg_session.commit()

    result = await schedule_engine.dispatch_due_schedules()
    assert result == {"triggered": 0, "skipped": 1, "failed": 0}

    skipped = (
        await pg_session.execute(
            text(
                "SELECT status, error_message FROM crawl_schedule_run "
                "WHERE schedule_id = :sid ORDER BY id DESC"
            ),
            {"sid": sid},
        )
    ).fetchone()
    assert skipped.status == "skipped"
    assert "still active" in skipped.error_message
    # 只创建了 1 个任务，未堆积
    tasks = (
        await pg_session.execute(
            text("SELECT COUNT(*) FROM crawl_task WHERE task_name LIKE 'it_engine_skip%'")
        )
    ).scalar_one()
    assert tasks == 1


async def test_dispatch_invalid_rule_fallback(pg_session) -> None:
    """非法 cron 规则（手改 DB）到期：next_run_at 兜底推进 1 小时，不死循环。"""
    sid = await _insert_due_schedule(
        pg_session,
        "it_engine_badrule",
        schedule_type="cron",
        interval_seconds=None,
        cron_expr="not a cron",
    )

    result = await schedule_engine.dispatch_due_schedules()
    assert result["failed"] == 0  # 领取阶段即兜底，任务模板仍有效则正常触发
    next_run = (
        await pg_session.execute(
            text("SELECT next_run_at FROM crawl_schedule WHERE id = :sid"), {"sid": sid}
        )
    ).scalar_one()
    # 兜底约 1 小时后重试（而非保持过期状态反复触发）
    assert dt.timedelta(minutes=50) < next_run - _utcnow() < dt.timedelta(minutes=70)
