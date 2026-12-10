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


async def _search_province(client: AsyncClient, headers: dict, q: str, province_id: int) -> dict:
    resp = await client.get(
        "/api/v1/gaokao/quick-search",
        params={"q": q, "province_id": province_id},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestQuickSearchProvinceFilter:
    async def test_college_scores_filtered_by_province(self, pg_session):
        """指定招生省份：投档线与专业分数线仅返回该省数据，响应携带省份信息。"""
        row = (
            await pg_session.execute(
                text(
                    "SELECT pm.province_id, pm.province_name, c.school_id, c.name "
                    "FROM gaokao_province_mode pm "
                    "JOIN gaokao_score_province gsp ON gsp.local_province_name = pm.province_name "
                    "JOIN gaokao_college c ON c.school_id = gsp.school_id "
                    "WHERE EXISTS (SELECT 1 FROM gaokao_score_special gss "
                    "  WHERE gss.school_id = gsp.school_id "
                    "  AND gss.local_province_name = pm.province_name) LIMIT 1"
                )
            )
        ).fetchone()
        if row is None:
            pytest.skip("无同时存在投档线与专业分数线数据的省份院校")
        province_id, province_name, sid, name = row

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            data = await _search_province(client, headers, name[:6], province_id)

        assert data["province_id"] == province_id
        assert data["province_name"] == province_name
        hit = next((c for c in data["colleges"] if c["school_id"] == sid), None)
        assert hit is not None, f"目标院校 {name} 未命中"
        # 返回的所有分数行均须属于指定省份
        for adm in hit["admissions"]:
            assert adm["local_province_name"] == province_name, f"投档线混入他省数据: {adm}"
        for score in hit["scores"]:
            assert score["local_province_name"] == province_name, f"专业分数线混入他省数据: {score}"
        # 未选省份时同一院校存在多省数据时响应不携带省份信息（对照）
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            no_prov = await _search(client, headers, name[:6])
        assert no_prov["province_name"] is None

    async def test_major_school_scores_filtered_by_province(self, pg_session):
        """指定招生省份：专业开设院校的 latest_score 仅取该省分数线。"""
        # 挑选 (省份, 专业, 院校) 在分数线表与目录表同时存在的组合，确保
        # latest_score 能合并进开设院校行（两表数据源独立，需交集约束）。
        row = (
            await pg_session.execute(
                text(
                    "SELECT pm.province_id, pm.province_name, s.special_id, s.name "
                    "FROM gaokao_province_mode pm "
                    "JOIN gaokao_score_special gss ON gss.local_province_name = pm.province_name "
                    "JOIN gaokao_special s ON s.special_id = gss.special_id "
                    "JOIN gaokao_college_special gcs "
                    "  ON gcs.special_id = gss.special_id AND gcs.school_id = gss.school_id "
                    "WHERE s.name IS NOT NULL AND length(s.name) BETWEEN 2 AND 10 LIMIT 1"
                )
            )
        ).fetchone()
        if row is None:
            pytest.skip("无同时存在专业维度与分数线的省份数据")
        province_id, province_name, special_id, name = row

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            data = await _search_province(client, headers, name, province_id)

        hit = next((m for m in data["majors"] if m["special_id"] == special_id), None)
        assert hit is not None, f"目标专业 {name} 未命中"
        scored = [s for s in hit["schools"] if s["latest_score"] is not None]
        assert scored, "应至少一所开设院校携带该省分数线"
        for school in scored:
            assert school["latest_score"]["local_province_name"] == province_name, (
                f"开设院校分数混入他省数据: {school}"
            )

    async def test_invalid_province_returns_mixed(self, pg_session):
        """未配置的省份 id：不加省份过滤（与缺省行为一致），province_name 为空。"""
        data = None
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            data = await _search_province(client, headers, "大学", 99999999)
        assert data["province_id"] == 99999999
        assert data["province_name"] is None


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
