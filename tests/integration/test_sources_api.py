"""M4 集成测试：数据源注册中心 API（admin JWT / CRUD / 采集任务 / 调度关联）。

httpx ASGI 直驱；it_ 前缀数据源与 source:it_ 调度计划自动清理，
采集任务名以 source_code 开头（it_ 前缀）由全局夹具级联清理。
"""

import pytest
from crawler.api.app import app
from crawler.core.config import settings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

SOURCE_CODE = "it_src_api"
WEBSITE_URL = "https://www.example.com/"


@pytest.fixture(autouse=True)
async def _cleanup_sources(nullpool_factory):
    yield
    async with nullpool_factory() as session:
        await session.execute(
            text(
                "DELETE FROM crawl_schedule_run WHERE schedule_id IN "
                "(SELECT id FROM crawl_schedule WHERE name LIKE 'source:it_%')"
            )
        )
        await session.execute(text("DELETE FROM crawl_schedule WHERE name LIKE 'source:it_%'"))
        await session.execute(text("DELETE FROM crawl_source WHERE source_code LIKE 'it_%'"))
        await session.commit()


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac


@pytest.fixture
async def auth_headers(client):
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _source_body(**overrides) -> dict:
    body = {
        "source_code": SOURCE_CODE,
        "source_name": "it_测试官网数据源",
        "category": "enterprise",
        "base_url": WEBSITE_URL,
        "adapter_type": "website",
        "config": {"seed_urls": [WEBSITE_URL], "max_pages": 10},
        "license_reference": "企业官网公开信息",
        "terms_url": WEBSITE_URL,
        "rate_limit_hint": "<=1 req/s",
        "enabled": True,
    }
    body.update(overrides)
    return body


class TestCrud:
    async def test_unauthorized_401(self, client):
        resp = await client.get("/api/v1/sources")
        assert resp.status_code == 401

    async def test_create_get_update_delete(self, client, auth_headers):
        created = await client.post("/api/v1/sources", json=_source_body(), headers=auth_headers)
        assert created.status_code == 201
        item = created.json()
        assert item["source_code"] == SOURCE_CODE
        assert item["license_reference"] == "企业官网公开信息"
        assert item["schedule_id"] is None
        source_id = item["id"]

        # 重复 source_code -> 409
        dup = await client.post("/api/v1/sources", json=_source_body(), headers=auth_headers)
        assert dup.status_code == 409

        # 列表关键词过滤
        listed = await client.get(
            "/api/v1/sources", params={"keyword": SOURCE_CODE}, headers=auth_headers
        )
        assert listed.status_code == 200
        assert listed.json()["total"] == 1

        # 部分更新
        updated = await client.put(
            f"/api/v1/sources/{source_id}",
            json={"source_name": "it_改名数据源", "enabled": False},
            headers=auth_headers,
        )
        assert updated.status_code == 200
        assert updated.json()["source_name"] == "it_改名数据源"
        assert updated.json()["enabled"] is False
        assert updated.json()["config"]["seed_urls"] == [WEBSITE_URL]  # 未传字段保留

        # 启用/禁用
        enabled = await client.post(f"/api/v1/sources/{source_id}/enable", headers=auth_headers)
        assert enabled.status_code == 200
        detail = await client.get(f"/api/v1/sources/{source_id}", headers=auth_headers)
        assert detail.json()["enabled"] is True

        # 删除 -> 404
        deleted = await client.delete(f"/api/v1/sources/{source_id}", headers=auth_headers)
        assert deleted.status_code == 204
        missing = await client.get(f"/api/v1/sources/{source_id}", headers=auth_headers)
        assert missing.status_code == 404

    async def test_invalid_adapter_422(self, client, auth_headers):
        resp = await client.post(
            "/api/v1/sources",
            json=_source_body(adapter_type="unknown"),
            headers=auth_headers,
        )
        assert resp.status_code == 422


class TestCollect:
    async def test_collect_creates_task(self, client, auth_headers, pg_session):
        created = await client.post("/api/v1/sources", json=_source_body(), headers=auth_headers)
        source_id = created.json()["id"]
        resp = await client.post(f"/api/v1/sources/{source_id}/collect", headers=auth_headers)
        assert resp.status_code == 200
        task_ids = resp.json()["task_ids"]
        assert len(task_ids) == 1
        task = (
            await pg_session.execute(
                text("SELECT task_name, task_status FROM crawl_task WHERE id = :t"),
                {"t": task_ids[0]},
            )
        ).fetchone()
        assert task.task_name.startswith(SOURCE_CODE)
        assert task.task_status == "pending"

    async def test_collect_disabled_409(self, client, auth_headers):
        created = await client.post(
            "/api/v1/sources", json=_source_body(enabled=False), headers=auth_headers
        )
        source_id = created.json()["id"]
        resp = await client.post(f"/api/v1/sources/{source_id}/collect", headers=auth_headers)
        assert resp.status_code == 409

    async def test_collect_website_without_seeds_422(self, client, auth_headers):
        created = await client.post(
            "/api/v1/sources",
            json=_source_body(base_url=None, config={}),
            headers=auth_headers,
        )
        source_id = created.json()["id"]
        resp = await client.post(f"/api/v1/sources/{source_id}/collect", headers=auth_headers)
        assert resp.status_code == 422


class TestScheduleLink:
    async def test_link_replace_unlink(self, client, auth_headers, pg_session):
        created = await client.post("/api/v1/sources", json=_source_body(), headers=auth_headers)
        source_id = created.json()["id"]

        linked = await client.post(
            f"/api/v1/sources/{source_id}/schedule",
            json={"schedule_type": "interval", "interval_seconds": 3600},
            headers=auth_headers,
        )
        assert linked.status_code == 200
        schedule_id = linked.json()["schedule_id"]
        assert linked.json()["name"] == f"source:{SOURCE_CODE}"

        # 关联键写入 config；GET 返回计划详情
        detail = await client.get(f"/api/v1/sources/{source_id}", headers=auth_headers)
        assert detail.json()["schedule_id"] == schedule_id
        schedule = await client.get(f"/api/v1/sources/{source_id}/schedule", headers=auth_headers)
        assert schedule.status_code == 200
        assert schedule.json()["task_config"]["parse_hint"] == "company_site"

        # 重复关联：替换旧计划（软删除）
        replaced = await client.post(
            f"/api/v1/sources/{source_id}/schedule",
            json={"schedule_type": "interval", "interval_seconds": 7200},
            headers=auth_headers,
        )
        assert replaced.status_code == 200
        new_id = replaced.json()["schedule_id"]
        assert new_id != schedule_id
        old_deleted = (
            await pg_session.execute(
                text("SELECT deleted_at FROM crawl_schedule WHERE id = :s"), {"s": schedule_id}
            )
        ).scalar()
        assert old_deleted is not None

        # 解除关联
        unlinked = await client.delete(
            f"/api/v1/sources/{source_id}/schedule", headers=auth_headers
        )
        assert unlinked.status_code == 200
        gone = await client.get(f"/api/v1/sources/{source_id}/schedule", headers=auth_headers)
        assert gone.status_code == 404
        detail = await client.get(f"/api/v1/sources/{source_id}", headers=auth_headers)
        assert detail.json()["schedule_id"] is None

    async def test_invalid_interval_422(self, client, auth_headers):
        created = await client.post("/api/v1/sources", json=_source_body(), headers=auth_headers)
        source_id = created.json()["id"]
        resp = await client.post(
            f"/api/v1/sources/{source_id}/schedule",
            json={"schedule_type": "interval"},
            headers=auth_headers,
        )
        assert resp.status_code == 422
