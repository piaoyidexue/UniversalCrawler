"""BT 资源发现 API 测试：magnet 提交/检索/封锁/任务/数据源/配置/统计。

测试数据统一 it_ 前缀，autouse 夹具级联清理（bt_* 与 res_*/crawl_* 无关）。
"""

import pytest
from sqlalchemy import text

PREFIX = "it_bt"
HASH_A = "a" * 40
HASH_B = "b" * 40
MAGNET_A = f"magnet:?xt=urn:btih:{HASH_A}&dn=it_bt+alpha"
MAGNET_B = f"magnet:?xt=urn:btih:{HASH_B}"


@pytest.fixture(autouse=True)
async def _bt_cleanup(nullpool_factory):
    yield
    async with nullpool_factory() as session:
        await session.execute(
            text("DELETE FROM bt_resource WHERE name LIKE :p OR info_hash_v1 IN (:a, :b)"),
            {"p": PREFIX + "%", "a": HASH_A, "b": HASH_B},
        )
        await session.execute(
            text("DELETE FROM bt_source WHERE source_code LIKE :p"), {"p": PREFIX + "%"}
        )
        await session.execute(
            text("DELETE FROM bt_collect_job WHERE stats::text LIKE :p"),
            {"p": "%" + PREFIX + "%"},
        )
        await session.commit()


async def test_bt_requires_auth(client):
    resp = await client.get("/api/v1/bt/resources")
    assert resp.status_code == 401


async def test_submit_magnet_and_dedup(client, auth_headers, pg_session):
    resp = await client.post(
        "/api/v1/bt/resources",
        json={"magnet_uri": MAGNET_A, "title_hint": "it_bt alpha"},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["created"] is True
    rid = body["resource_id"]

    # 重复提交：不新建资源，活跃任务不重复入队
    resp2 = await client.post(
        "/api/v1/bt/resources", json={"magnet_uri": MAGNET_A}, headers=auth_headers
    )
    assert resp2.status_code == 201
    assert resp2.json()["created"] is False
    assert resp2.json()["resource_id"] == rid

    tasks = (
        await pg_session.execute(
            text(
                "SELECT COUNT(*) FROM bt_metadata_task WHERE resource_id = :rid "
                "AND status IN ('pending', 'running', 'retry')"
            ),
            {"rid": rid},
        )
    ).scalar_one()
    assert tasks == 1


async def test_submit_invalid_magnet(client, auth_headers):
    resp = await client.post(
        "/api/v1/bt/resources", json={"magnet_uri": "magnet:?dn=nope"}, headers=auth_headers
    )
    assert resp.status_code == 422


async def test_list_search_and_detail(client, auth_headers):
    await client.post(
        "/api/v1/bt/resources",
        json={"magnet_uri": MAGNET_A, "title_hint": "it_bt alpha"},
        headers=auth_headers,
    )
    resp = await client.get("/api/v1/bt/resources", params={"q": "it_bt"}, headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 1
    item = next(i for i in body["items"] if i["name"] == "it_bt alpha")
    assert item["metadata_status"] == "pending"

    detail = await client.get(f"/api/v1/bt/resources/{item['id']}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["files"] == []
    assert detail.json()["sources"][0]["magnet_uri"].startswith("magnet:?xt=urn:btih:")

    missing = await client.get("/api/v1/bt/resources/99999999", headers=auth_headers)
    assert missing.status_code == 404


async def test_block_and_refresh(client, auth_headers, pg_session):
    rid = (
        await client.post(
            "/api/v1/bt/resources", json={"magnet_uri": MAGNET_B}, headers=auth_headers
        )
    ).json()["resource_id"]

    resp = await client.put(
        f"/api/v1/bt/resources/{rid}/block",
        json={"blocked": True, "reason": "it_bt takedown"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    blocked = (
        await pg_session.execute(
            text("SELECT blocked FROM bt_resource WHERE id = :rid"), {"rid": rid}
        )
    ).scalar_one()
    assert blocked is True

    # 封锁后在途任务终止，refresh 拒绝
    status = (
        await pg_session.execute(
            text("SELECT status FROM bt_metadata_task WHERE resource_id = :rid"), {"rid": rid}
        )
    ).scalar_one()
    assert status == "failed"
    refresh = await client.post(
        f"/api/v1/bt/resources/{rid}/refresh-metadata", headers=auth_headers
    )
    assert refresh.status_code == 409

    # 解封后可重新入队
    await client.put(
        f"/api/v1/bt/resources/{rid}/block", json={"blocked": False}, headers=auth_headers
    )
    refresh2 = await client.post(
        f"/api/v1/bt/resources/{rid}/refresh-metadata", headers=auth_headers
    )
    assert refresh2.status_code == 200


async def test_task_retry_only_failed(client, auth_headers, pg_session):
    rid = (
        await client.post(
            "/api/v1/bt/resources", json={"magnet_uri": MAGNET_B}, headers=auth_headers
        )
    ).json()["resource_id"]
    tid = (
        await pg_session.execute(
            text("SELECT id FROM bt_metadata_task WHERE resource_id = :rid"), {"rid": rid}
        )
    ).scalar_one()
    # pending 任务不允许 retry
    resp = await client.post(f"/api/v1/bt/tasks/{tid}/retry", headers=auth_headers)
    assert resp.status_code == 409
    await pg_session.execute(
        text("UPDATE bt_metadata_task SET status = 'failed' WHERE id = :tid"), {"tid": tid}
    )
    await pg_session.commit()
    resp2 = await client.post(f"/api/v1/bt/tasks/{tid}/retry", headers=auth_headers)
    assert resp2.status_code == 200
    listing = await client.get(
        "/api/v1/bt/tasks", params={"resource_id": rid}, headers=auth_headers
    )
    assert listing.json()["items"][0]["status"] == "retry"


async def test_sources_crud_and_collect(client, auth_headers):
    listing = await client.get("/api/v1/bt/sources", headers=auth_headers)
    assert listing.status_code == 200
    codes = [s["source_code"] for s in listing.json()["items"]]
    assert "fedora_torrents" in codes  # 迁移 seed

    created = await client.post(
        "/api/v1/bt/sources",
        json={
            "source_code": "it_bt_src",
            "source_name": "it_bt 测试源",
            "adapter_type": "rss",
            # 环回地址：SSRF 拦截 -> 采集失败路径（不出网）
            "endpoint": "http://127.0.0.1:9/feed",
            "config": {"feed_url": "http://127.0.0.1:9/feed"},
            "enabled": True,
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    sid = created.json()["id"]

    dup = await client.post(
        "/api/v1/bt/sources",
        json={"source_code": "it_bt_src", "source_name": "dup"},
        headers=auth_headers,
    )
    assert dup.status_code == 409

    bad_adapter = await client.post(
        "/api/v1/bt/sources",
        json={"source_code": "it_bt_bad", "source_name": "bad", "adapter_type": "nope"},
        headers=auth_headers,
    )
    assert bad_adapter.status_code == 422

    updated = await client.put(
        f"/api/v1/bt/sources/{sid}", json={"enabled": False}, headers=auth_headers
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False

    # 禁用源单源采集：BackgroundTasks 同步执行完毕（ASGITransport），SSRF 失败落作业
    await client.put(f"/api/v1/bt/sources/{sid}", json={"enabled": True}, headers=auth_headers)
    collect = await client.post(f"/api/v1/bt/sources/{sid}/collect", headers=auth_headers)
    assert collect.status_code == 200
    jobs = await client.get("/api/v1/bt/jobs", headers=auth_headers)
    assert jobs.status_code == 200
    assert jobs.json()["total"] >= 1


async def test_category_single_and_bulk(client, auth_headers):
    rid_a = (
        await client.post(
            "/api/v1/bt/resources",
            json={"magnet_uri": MAGNET_A, "title_hint": "it_bt alpha"},
            headers=auth_headers,
        )
    ).json()["resource_id"]
    rid_b = (
        await client.post(
            "/api/v1/bt/resources",
            json={"magnet_uri": MAGNET_B, "title_hint": "it_bt beta"},
            headers=auth_headers,
        )
    ).json()["resource_id"]

    bad = await client.put(
        f"/api/v1/bt/resources/{rid_a}/category",
        json={"category": "不存在的分类"},
        headers=auth_headers,
    )
    assert bad.status_code == 422
    missing = await client.put(
        "/api/v1/bt/resources/99999999/category",
        json={"category": "软件"},
        headers=auth_headers,
    )
    assert missing.status_code == 404

    ok = await client.put(
        f"/api/v1/bt/resources/{rid_a}/category",
        json={"category": "软件"},
        headers=auth_headers,
    )
    assert ok.status_code == 200
    detail = await client.get(f"/api/v1/bt/resources/{rid_a}", headers=auth_headers)
    assert detail.json()["category"] == "软件"

    bulk = await client.post(
        "/api/v1/bt/resources/bulk-category",
        json={"ids": [rid_a, rid_b, 99999999], "category": "文档"},
        headers=auth_headers,
    )
    assert bulk.status_code == 200
    assert bulk.json()["updated"] == 2  # 不存在的 id 静默跳过
    listing = await client.get(
        "/api/v1/bt/resources",
        params={"q": "it_bt", "category": "文档"},
        headers=auth_headers,
    )
    assert listing.json()["total"] >= 2


async def test_config_and_stats(client, auth_headers):
    cfg = await client.get("/api/v1/bt/config", headers=auth_headers)
    assert cfg.status_code == 200
    assert cfg.json()["collect_enabled"] is False

    updated = await client.put(
        "/api/v1/bt/config",
        json={
            "collect_enabled": False,
            "collect_interval_hours": 24,
            "metadata_timeout_seconds": 60,
            "max_concurrent_tasks": 2,
        },
        headers=auth_headers,
    )
    assert updated.status_code == 200
    cfg2 = (await client.get("/api/v1/bt/config", headers=auth_headers)).json()
    assert cfg2["metadata_timeout_seconds"] == 60
    # 还原默认，避免影响其他测试
    await client.put(
        "/api/v1/bt/config",
        json={
            "collect_enabled": False,
            "collect_interval_hours": 12,
            "metadata_timeout_seconds": 90,
            "max_concurrent_tasks": 4,
        },
        headers=auth_headers,
    )

    stats = await client.get("/api/v1/bt/stats", headers=auth_headers)
    assert stats.status_code == 200
    assert "resources" in stats.json()
    assert "tasks" in stats.json()
    for cat in stats.json()["categories"]:
        assert "total_size" in cat  # 分类容量统计（归类管理页依赖）
