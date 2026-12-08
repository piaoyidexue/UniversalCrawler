"""快速查找端点集成测试（真实 Docker PG，只读不落库）。

验证链路：GET /api/v1/gaokao/quick-search 按院校/专业关键词聚合返回
分数（投档线/专业分数线）、学科排名（目录评估）、相关政策（rule_content
含 quote 原文）。测试从生产表动态挑选关键词，对数据子集状态鲁棒。
"""

import pytest
from crawler.api.app import app
from crawler.core.config import settings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

POLICY_TYPES = {
    "subject_requirement",
    "batch_rule",
    "major_restriction",
    "admission_rule",
    "bonus_policy",
    "special_program",
}


async def _login_headers(client: AsyncClient) -> dict:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _search(client: AsyncClient, headers: dict, q: str) -> dict:
    resp = await client.get("/api/v1/gaokao/quick-search", params={"q": q}, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestQuickSearchCollege:
    async def test_college_aggregation(self, pg_session):
        """真实院校名搜索：命中院校且四块聚合字段齐全（可为空列表）。"""
        sid, name = (
            await pg_session.execute(
                text(
                    "SELECT school_id, name FROM gaokao_college "
                    "WHERE f985 IS TRUE AND name NOT LIKE '%大学（%' LIMIT 1"
                )
            )
        ).fetchone() or (None, None)
        if sid is None:
            sid, name = (
                await pg_session.execute(text("SELECT school_id, name FROM gaokao_college LIMIT 1"))
            ).fetchone()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            data = await _search(client, headers, name[:6])

        assert data["query"] == name[:6]
        assert data["colleges"], "应命中至少一所院校"
        hit = next((c for c in data["colleges"] if c["school_id"] == sid), None)
        assert hit is not None, f"目标院校 {name} 未命中"
        for key in ("admissions", "catalog_majors", "scores", "rules"):
            assert isinstance(hit[key], list), f"{key} 应为列表"
        # 四块至少有一块有真实数据（目录或分数线或投档线）
        assert any(hit[k] for k in ("admissions", "catalog_majors", "scores")), (
            "分数/排名聚合不应全部为空"
        )

    async def test_college_rule_fields(self, pg_session):
        """有政策规则的院校：rules 含 policy_type 六类之一与 quote 原文。"""
        row = (
            await pg_session.execute(
                text(
                    "SELECT c.school_id, c.name FROM gaokao_policy_rule r "
                    "JOIN gaokao_college c ON c.school_id = r.school_id "
                    "WHERE r.school_id IS NOT NULL AND r.rule_content->>'quote' IS NOT NULL "
                    "AND r.rule_content->>'quote' <> '' LIMIT 1"
                )
            )
        ).fetchone()
        if row is None:
            pytest.skip("无带 quote 的院校级政策规则")
        sid, name = row
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            data = await _search(client, headers, name[:6])

        hit = next((c for c in data["colleges"] if c["school_id"] == sid), None)
        assert hit is not None and hit["rules"], "应返回该校政策规则"
        for rule in hit["rules"]:
            assert rule["policy_type"] in POLICY_TYPES
            assert "major_name" in rule and "quote" in rule
        assert any(r["quote"] for r in hit["rules"]), "规则应携带章程原文 quote"


class TestQuickSearchMajor:
    async def test_major_aggregation(self, pg_session):
        """真实专业名搜索：命中专业且带开设院校列表。"""
        row = (
            await pg_session.execute(
                text(
                    "SELECT special_id, name FROM gaokao_special "
                    "WHERE length(name) BETWEEN 2 AND 6 LIMIT 1"
                )
            )
        ).fetchone()
        if row is None:
            pytest.skip("gaokao_special 无数据")
        special_id, name = row
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            data = await _search(client, headers, name)

        assert data["majors"], f"专业名 {name} 应命中"
        hit = next((m for m in data["majors"] if m["special_id"] == special_id), None)
        assert hit is not None, f"目标专业 {name} 未命中"
        assert isinstance(hit["schools"], list)
        if hit["schools"]:
            school = hit["schools"][0]
            assert school["school_name"]
            # 有分数线的开设院校应合并 latest_score
            for s in hit["schools"]:
                if s["latest_score"] is not None:
                    assert s["latest_score"]["school_id"] == s["school_id"]
                    break

    async def test_no_match(self, pg_session):
        """不存在关键词：两列表均为空。"""
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            data = await _search(client, headers, "不存在的院校名xyz")
        assert data["colleges"] == []
        assert data["majors"] == []
