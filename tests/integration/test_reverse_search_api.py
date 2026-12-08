"""分数/位次反查端点集成测试（真实 Docker PG，只读不落库）。

验证链路：GET /api/v1/gaokao/reverse-search 按省份+科类+分数/位次
返回冲稳保三档院校专业（专业分数线粒度）。测试从生产表动态挑选
省份与真实分数/位次，对数据子集状态鲁棒。
"""

import pytest
from crawler.api.app import app
from crawler.core.config import settings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

TAGS = {"冲", "稳", "保"}


async def _login_headers(client: AsyncClient) -> dict:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _search(client: AsyncClient, headers: dict, **params) -> dict:
    resp = await client.get(
        "/api/v1/gaokao/reverse-search", params=params, headers=headers
    )
    return resp


async def _pick_province(pg_session) -> tuple[int, int | None]:
    """挑选有最新年本科批专业分数线的省份（及其任一科类 id，可能为 None）。"""
    row = (
        await pg_session.execute(
            text(
                "SELECT p.province_id FROM gaokao_province_mode p "
                "WHERE EXISTS (SELECT 1 FROM gaokao_score_special s "
                "  WHERE s.local_province_name = p.province_name "
                "  AND s.local_batch_name LIKE '%本科%' AND s.min IS NOT NULL "
                "  AND s.min_section IS NOT NULL AND s.min_section > 0 "
                "  AND (s.local_type_name IS NULL "
                "       OR s.local_type_name NOT IN ('体育类', '艺术类'))) LIMIT 1"
            )
        )
    ).fetchone()
    if row is None:
        pytest.skip("无带本科批专业分数线的省份")
    province_id = row[0]
    type_row = (
        await pg_session.execute(
            text(
                "SELECT DISTINCT type_id FROM gaokao_score_section "
                "WHERE province_id = :p LIMIT 1"
            ),
            {"p": province_id},
        )
    ).fetchone()
    return province_id, (type_row[0] if type_row else None)


async def _pick_value(pg_session, mode: str, province_id: int) -> float:
    """挑一个真实值：score 模式取某专业最新年 min，rank 模式取某专业 min_section。"""
    col = "min" if mode == "score" else "min_section"
    row = (
        await pg_session.execute(
            text(
                "SELECT s.min, s.min_section FROM gaokao_province_mode p "
                "JOIN gaokao_score_special s ON s.local_province_name = p.province_name "
                "WHERE p.province_id = :p AND s.local_batch_name LIKE '%本科%' "
                "AND s.min IS NOT NULL AND s.min_section IS NOT NULL AND s.min_section > 0 "
                "AND (s.local_type_name IS NULL "
                "     OR s.local_type_name NOT IN ('体育类', '艺术类')) "
                f"AND s.{col} IS NOT NULL LIMIT 1"
            ),
            {"p": province_id},
        )
    ).fetchone()
    if row is None:
        pytest.skip("该省无可用分数线")
    return float(row[0] if mode == "score" else row[1])


class TestReverseSearch:
    async def test_score_mode(self, pg_session):
        """按分数反查：返回冲稳保三档条目且字段齐全。"""
        province_id, _type_id = await _pick_province(pg_session)
        value = await _pick_value(pg_session, "score", province_id)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await _search(
                client, headers, mode="score", value=value, province_id=province_id
            )

        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["province_name"], "应解析出省份名"
        assert data["year"], "应取到最新年"
        assert data["total"] > 0, "应有反查结果"
        assert sum(data["counts"].values()) == data["total"]
        assert data["items"], "items 不应为空"
        for item in data["items"][:5]:
            assert item["tag"] in TAGS
            assert item["school_name"] and item["spname"]
            assert "diff" in item and "min" in item
        # 分档一致性：冲的 min 高于考生分 10+，保的 min 低于考生分 10+
        for item in data["items"]:
            if item["tag"] == "冲":
                assert item["diff"] >= 10
            elif item["tag"] == "保":
                assert item["diff"] <= -10

    async def test_rank_mode(self, pg_session):
        """按位次反查：返回条目带 ratio 且分档与 ratio 一致。"""
        province_id, _type_id = await _pick_province(pg_session)
        value = await _pick_value(pg_session, "rank", province_id)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await _search(
                client, headers, mode="rank", value=value, province_id=province_id
            )

        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total"] > 0 and data["items"]
        for item in data["items"][:5]:
            assert item["tag"] in TAGS
            assert "ratio" in item and item["min_section"] is not None
        for item in data["items"]:
            if item["tag"] == "冲":
                assert item["ratio"] < 0.9
            elif item["tag"] == "保":
                assert item["ratio"] >= 1.1

    async def test_type_filter_and_year(self, pg_session):
        """科类与年份参数透传（type_id 存在时 type_limited 或过滤生效）。"""
        province_id, type_id = await _pick_province(pg_session)
        if type_id is None:
            pytest.skip("该省无科类数据")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await _search(
                client,
                headers,
                mode="rank",
                value=100000,
                province_id=province_id,
                type_id=type_id,
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["type_id"] == type_id
        # type_limited 老高考降级提示或正常科类过滤，二者其一
        assert isinstance(data["type_limited"], bool)

    async def test_param_validation(self, pg_session):
        """参数校验：非法 mode / 非正数值返回 422。"""
        province_id, _ = await _pick_province(pg_session)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await _search(
                client, headers, mode="bogus", value=600, province_id=province_id
            )
        assert resp.status_code == 422
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await _search(
                client, headers, mode="score", value=0, province_id=province_id
            )
        assert resp.status_code == 422

    async def test_unknown_province(self, pg_session):
        """未配置省份：空结果 + 提示 notes。"""
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await _search(
                client, headers, mode="score", value=600, province_id=999999
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["total"] == 0 and data["items"] == []
        assert data["notes"], "应携带原因提示"
