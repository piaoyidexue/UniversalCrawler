"""M4 集成测试：内部服务 API（X-Service-Token 鉴权 / match 入队幂等 / NLQ 解析）。

httpx ASGI 直驱（与测试同事件循环），it_ 前缀活动数据自动清理。
"""

import pytest
from crawler.api.app import app
from crawler.core.config import settings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

TOKEN = settings.intel_service_token
TENANT_ID = 999902


@pytest.fixture(autouse=True)
async def _cleanup_campaigns(nullpool_factory):
    yield
    async with nullpool_factory() as session:
        await session.execute(
            text(
                """
                DELETE FROM intel_process_task WHERE campaign_id IN (
                    SELECT id FROM lead_campaign WHERE campaign_name LIKE 'it_%'
                )
                """
            )
        )
        await session.execute(text("DELETE FROM lead_campaign WHERE campaign_name LIKE 'it_%'"))
        await session.commit()


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac


async def _seed_campaign(pg_session) -> int:
    campaign_id = (
        await pg_session.execute(
            text(
                "INSERT INTO lead_campaign (tenant_id, campaign_name) "
                "VALUES (:tid, 'it_internal_api') RETURNING id"
            ),
            {"tid": TENANT_ID},
        )
    ).scalar_one()
    await pg_session.commit()
    return campaign_id


class TestAuth:
    async def test_missing_token_401(self, client):
        resp = await client.post("/api/v1/internal/campaigns/1/match")
        assert resp.status_code == 401

    async def test_wrong_token_401(self, client):
        resp = await client.post(
            "/api/v1/internal/campaigns/1/match",
            headers={"X-Service-Token": "wrong-token"},
        )
        assert resp.status_code == 401

    async def test_nlq_missing_token_401(self, client):
        resp = await client.post("/api/v1/internal/nlq/parse", json={"text": "江苏机械制造"})
        assert resp.status_code == 401


class TestMatchEnqueue:
    async def test_campaign_not_found_404(self, client):
        resp = await client.post(
            "/api/v1/internal/campaigns/999999999/match",
            headers={"X-Service-Token": TOKEN},
        )
        assert resp.status_code == 404

    async def test_enqueue_and_idempotent(self, client, pg_session):
        campaign_id = await _seed_campaign(pg_session)
        headers = {"X-Service-Token": TOKEN}
        first = await client.post(
            f"/api/v1/internal/campaigns/{campaign_id}/match", headers=headers
        )
        assert first.status_code == 202
        body = first.json()
        assert body["status"] == "queued"
        assert body["campaign_id"] == campaign_id

        # 任务落库：job_type/tenant_id 正确，活动状态 queued
        task = (
            await pg_session.execute(
                text("SELECT * FROM intel_process_task WHERE id = :t"), {"t": body["task_id"]}
            )
        ).fetchone()
        assert task.job_type == "match"
        assert task.tenant_id == TENANT_ID
        assert task.status == "pending"
        status = (
            await pg_session.execute(
                text("SELECT match_status FROM lead_campaign WHERE id = :c"),
                {"c": campaign_id},
            )
        ).scalar()
        assert status == "queued"

        # 重复入队：幂等返回同一任务，不新增
        second = await client.post(
            f"/api/v1/internal/campaigns/{campaign_id}/match", headers=headers
        )
        assert second.status_code == 202
        assert second.json()["status"] == "already_queued"
        assert second.json()["task_id"] == body["task_id"]
        count = (
            await pg_session.execute(
                text(
                    "SELECT count(*) FROM intel_process_task "
                    "WHERE job_type = 'match' AND campaign_id = :c"
                ),
                {"c": campaign_id},
            )
        ).scalar()
        assert count == 1


class TestNlqParse:
    async def test_parse_structured_draft(self, client):
        resp = await client.post(
            "/api/v1/internal/nlq/parse",
            json={"text": "帮我找江苏的机械制造企业，最近有采购招标"},
            headers={"X-Service-Token": TOKEN},
        )
        assert resp.status_code == 200
        draft = resp.json()
        assert draft["target_regions"] == ["江苏省"]
        assert "C34" in draft["target_industries"]
        assert "PROCUREMENT" in draft["signal_types"]
        assert draft["unparsed"] is False

    async def test_empty_text_422(self, client):
        resp = await client.post(
            "/api/v1/internal/nlq/parse",
            json={"text": ""},
            headers={"X-Service-Token": TOKEN},
        )
        assert resp.status_code == 422
