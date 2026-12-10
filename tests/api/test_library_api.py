"""静态内容库 API 集成测试（真实 Docker PG，表空时自愈重播种子）。

覆盖：JWT 鉴权、专业百科列表/搜索/详情/开设院校、职业反推、生活标签匹配。
gaokao_college_special 可能被 e2e 全量重建削减，colleges 相关断言对空结果鲁棒。
"""

from urllib.parse import quote

import pytest
from crawler.advisor.library_seed import CAREER_SEED, MAJOR_WIKI_SEED, build_life_tag_seed
from crawler.core.config import settings
from crawler.gaokao.models import GaokaoCareer, GaokaoLifeTag, GaokaoMajorWiki
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

LIFE_TAG_SEED = build_life_tag_seed()


def _jsonb_rows(items: tuple[dict, ...], list_fields: tuple[str, ...]) -> list[dict]:
    """种子 tuple 字段转 list，保证 JSONB 序列化与 asyncpg 适配。"""
    return [{**item, **{f: list(item[f]) for f in list_fields}} for item in items]


@pytest.fixture(scope="session", autouse=True)
async def _ensure_library_data():
    """三张库表为空时重播种子并回填 special_id（与 0011 迁移语义一致）。"""
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            count = (
                await conn.execute(text("SELECT COUNT(*) FROM gaokao_major_wiki"))
            ).scalar_one()
            if count == 0:
                rows = [
                    (
                        GaokaoMajorWiki,
                        _jsonb_rows(MAJOR_WIKI_SEED, ("courses", "jobs", "postgrad", "traits")),
                    ),
                    (GaokaoCareer, _jsonb_rows(CAREER_SEED, ("majors",))),
                    (GaokaoLifeTag, _jsonb_rows(LIFE_TAG_SEED, ("majors",))),
                ]
                for model, data in rows:
                    await conn.execute(model.__table__.insert(), data)
                await conn.execute(
                    text(
                        "UPDATE gaokao_major_wiki mw SET special_id = s.special_id "
                        "FROM gaokao_special s WHERE s.name = mw.name AND mw.special_id IS NULL"
                    )
                )
    finally:
        await engine.dispose()
    yield


class TestLibraryAuth:
    async def test_get_endpoints_require_auth(self, client):
        for path in (
            "/api/v1/library/majors",
            f"/api/v1/library/majors/{quote('临床医学')}",
            f"/api/v1/library/majors/{quote('临床医学')}/colleges",
            "/api/v1/library/careers",
            f"/api/v1/library/careers/{quote('软件工程师')}",
            "/api/v1/library/life-tags",
        ):
            resp = await client.get(path)
            assert resp.status_code == 401, path

    async def test_match_requires_auth(self, client):
        resp = await client.post("/api/v1/library/life-tags/match", json={"keys": ["coding"]})
        assert resp.status_code == 401


class TestMajorWiki:
    async def test_list_majors(self, client, auth_headers):
        resp = await client.get("/api/v1/library/majors", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == len(MAJOR_WIKI_SEED)
        assert data["page"] == 1
        assert data["page_size"] == 20
        assert len(data["items"]) == min(20, data["total"])
        assert len(data["categories"]) == 12
        for item in data["items"]:
            assert set(item) >= {"name", "special_id", "category", "subcategory", "intro"}

    async def test_list_majors_keyword(self, client, auth_headers):
        resp = await client.get(
            "/api/v1/library/majors", params={"keyword": "计算机"}, headers=auth_headers
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1
        assert all("计算机" in item["name"] for item in data["items"])

    async def test_list_majors_category(self, client, auth_headers):
        resp = await client.get(
            "/api/v1/library/majors", params={"category": "工学"}, headers=auth_headers
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1
        assert all(item["category"] == "工学" for item in data["items"])

    async def test_list_majors_pagination(self, client, auth_headers):
        resp = await client.get(
            "/api/v1/library/majors", params={"page_size": 10, "page": 1}, headers=auth_headers
        )
        assert resp.status_code == 200
        page1 = resp.json()
        assert len(page1["items"]) == 10
        resp = await client.get(
            "/api/v1/library/majors", params={"page_size": 10, "page": 2}, headers=auth_headers
        )
        page2 = resp.json()
        assert len(page2["items"]) == 10
        names1 = {item["name"] for item in page1["items"]}
        names2 = {item["name"] for item in page2["items"]}
        assert names1.isdisjoint(names2)

    async def test_major_detail(self, client, auth_headers):
        resp = await client.get(f"/api/v1/library/majors/{quote('临床医学')}", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "临床医学"
        assert data["category"] == "医学"
        assert data["intro"]
        assert isinstance(data["courses"], list) and len(data["courses"]) > 0
        assert isinstance(data["jobs"], list) and len(data["jobs"]) > 0
        assert isinstance(data["postgrad"], list) and len(data["postgrad"]) > 0
        assert isinstance(data["traits"], list) and len(data["traits"]) > 0
        # college_special 可能被 e2e 削减，college_count 允许为 0
        assert isinstance(data["college_count"], int) and data["college_count"] >= 0
        for career in data["related_careers"]:
            assert set(career) >= {"name", "category"}
        # traits 全部映射为生活标签（build_life_tag_seed 反推保证）
        assert len(data["related_tags"]) == len(data["traits"])
        for tag in data["related_tags"]:
            assert set(tag) >= {"key", "name"}

    async def test_major_detail_404(self, client, auth_headers):
        resp = await client.get(
            f"/api/v1/library/majors/{quote('不存在的专业xyz')}", headers=auth_headers
        )
        assert resp.status_code == 404

    async def test_major_colleges(self, client, auth_headers):
        resp = await client.get(
            f"/api/v1/library/majors/{quote('临床医学')}/colleges", headers=auth_headers
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "临床医学"
        assert isinstance(data["items"], list)
        assert data["total"] == len(data["items"])
        # college_special 被削减时 items 为空也合法；有数据时校验字段
        for college in data["items"]:
            assert set(college) >= {"school_id", "school_name"}

    async def test_major_colleges_404(self, client, auth_headers):
        resp = await client.get(
            f"/api/v1/library/majors/{quote('不存在的专业xyz')}/colleges", headers=auth_headers
        )
        assert resp.status_code == 404


class TestCareer:
    async def test_list_careers(self, client, auth_headers):
        resp = await client.get("/api/v1/library/careers", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["items"]) == len(CAREER_SEED)
        assert len(data["categories"]) == 9
        for item in data["items"]:
            assert set(item) >= {"name", "category", "description", "majors", "major_count"}
            assert item["major_count"] == len(item["majors"])

    async def test_list_careers_category(self, client, auth_headers):
        resp = await client.get(
            "/api/v1/library/careers", params={"category": "信息技术"}, headers=auth_headers
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"]
        assert all(item["category"] == "信息技术" for item in data["items"])

    async def test_career_detail(self, client, auth_headers):
        resp = await client.get(
            f"/api/v1/library/careers/{quote('软件工程师')}", headers=auth_headers
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "软件工程师"
        assert data["category"] == "信息技术"
        assert data["description"]
        seed = next(c for c in CAREER_SEED if c["name"] == "软件工程师")
        # 推荐专业存在且按种子定义顺序排列
        assert [m["name"] for m in data["major_details"]] == list(seed["majors"])
        for major in data["major_details"]:
            assert set(major) >= {"name", "category", "subcategory", "intro"}

    async def test_career_detail_404(self, client, auth_headers):
        resp = await client.get(
            f"/api/v1/library/careers/{quote('不存在的职业xyz')}", headers=auth_headers
        )
        assert resp.status_code == 404


class TestLifeTag:
    async def test_list_life_tags(self, client, auth_headers):
        resp = await client.get("/api/v1/library/life-tags", headers=auth_headers)
        assert resp.status_code == 200
        tags = resp.json()
        assert len(tags) == len(LIFE_TAG_SEED)
        for tag in tags:
            assert set(tag) >= {"key", "name", "icon", "description", "major_count"}
            assert tag["major_count"] == len(
                next(t for t in LIFE_TAG_SEED if t["key"] == tag["key"])["majors"]
            )

    async def test_match_life_tags(self, client, auth_headers):
        resp = await client.post(
            "/api/v1/library/life-tags/match",
            json={"keys": ["coding", "math", "explore"]},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["tags"]) == 3
        assert data["items"]
        hits = [item["hits"] for item in data["items"]]
        assert hits == sorted(hits, reverse=True)
        assert data["total"] == len(data["items"])
        for item in data["items"]:
            assert set(item) >= {"name", "category", "intro", "hits"}
            assert 1 <= item["hits"] <= 3

    async def test_match_single_tag(self, client, auth_headers):
        seed = next(t for t in LIFE_TAG_SEED if t["key"] == "coding")
        resp = await client.post(
            "/api/v1/library/life-tags/match",
            json={"keys": ["coding"]},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == len(seed["majors"])
        assert all(item["hits"] == 1 for item in data["items"])

    async def test_match_unknown_key(self, client, auth_headers):
        resp = await client.post(
            "/api/v1/library/life-tags/match",
            json={"keys": ["nonexistent_key"]},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["tags"] == []
        assert data["items"] == []
        assert data["total"] == 0

    async def test_match_empty_keys_rejected(self, client, auth_headers):
        resp = await client.post(
            "/api/v1/library/life-tags/match", json={"keys": []}, headers=auth_headers
        )
        assert resp.status_code == 422
