"""志愿填报助手集成测试（真实 Docker PG，it_ 前缀方案数据自动清理）。

验证链路：河北物理类诊断 -> 推荐（含选科硬屏蔽）-> 方案 CRUD/理顺/体检/导出/分享。
"""

import io

import pytest
from crawler.advisor import diagnose as diagnose_mod
from crawler.advisor import recommend as recommend_mod
from crawler.advisor.plans import PlanNotFoundError, PlanService, PlanValidationError
from crawler.api.app import app
from crawler.core.config import settings
from crawler.gaokao import syncers
from crawler.gaokao.models import GaokaoScoreSection
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

PROVINCE_HEBEI = 13
TYPE_PHYSICS = 2073

# 广东：score_province 选科字段 100% 覆盖（选科屏蔽用例用）
PROVINCE_GUANGDONG = 44

TEST_PLAN_PREFIX = "it_"


@pytest.fixture(scope="session", autouse=True)
async def _ensure_advisor_data():
    """保证诊断/推荐依赖的关键业务数据存在（自愈）。

    tests/integration/test_gaokao_sync.py 的 end-to-end 用例为全量重建语义（DELETE +
    page=1 子集重建，其 docstring 声明测试后需全量同步恢复），会把 gaokao_score_section
    等表清空。本 fixture 在 session 开始时检查：
    - 河北物理类一分一段缺失 → 按河北 URL 子集（%/13/%）拉取 upsert（不动其它省份）；
    - 河北投档线缺失 → score_province 域全量重建（本地内容库，4000 行级）；
    - 院校库行数不足 → college 域全量重建（约 3000 行，add_items 校验院校存在依赖）。
    NullPool 连接避免绑定其它测试事件循环。
    """
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            section_ok = (
                await conn.execute(
                    text(
                        "SELECT 1 FROM gaokao_score_section WHERE province_id = :p "
                        "AND type_id = :t AND total IS NOT NULL "
                        "AND total <= 5000000 LIMIT 1"
                    ),
                    {"p": PROVINCE_HEBEI, "t": TYPE_PHYSICS},
                )
            ).fetchone()
            if section_ok is None:
                spec = syncers.DOMAIN_SPECS["score_section"]
                rows: list[dict] = []
                async for batch in syncers.fetch_contents(
                    conn, spec["patterns"], extra_like="%/13/%"
                ):
                    for _url, content in batch:
                        rows.extend(spec["transform"](content, _url))
                await syncers.upsert_rows(
                    conn,
                    GaokaoScoreSection,
                    rows,
                    ["province_id", "year", "type_id", "level_id", "batch_name", "score"],
                )
                await conn.commit()

            # 河北/广东投档线（诊断标杆 + 推荐候选 + 广东选科用例均依赖）
            province_ok = (
                await conn.execute(
                    text(
                        "SELECT COUNT(DISTINCT local_province_name) "
                        "FROM gaokao_score_province "
                        "WHERE local_province_name IN ('河北', '广东')"
                    )
                )
            ).scalar_one()
            if province_ok < 2:
                await syncers.rebuild_domain(conn, "score_province")
                await conn.commit()

            college_count = (
                await conn.execute(text("SELECT COUNT(*) FROM gaokao_college"))
            ).scalar_one()
            # 缺失院校：投档线表中出现的 school_id 不在院校库中（add_items 校验依赖）
            missing_colleges = (
                await conn.execute(
                    text(
                        "SELECT COUNT(DISTINCT p.school_id) "
                        "FROM gaokao_score_province p "
                        "LEFT JOIN gaokao_college c ON c.school_id = p.school_id "
                        "WHERE c.school_id IS NULL"
                    )
                )
            ).scalar_one()
            if college_count < 1000 or missing_colleges > 0:
                await syncers.rebuild_domain(conn, "college")
                await conn.commit()
    finally:
        await engine.dispose()
    yield


@pytest.fixture(autouse=True)
async def _cleanup_plans(nullpool_factory):
    """每个测试后清理 it_ 前缀方案（级联删除志愿项）。"""
    yield
    async with nullpool_factory() as session:
        await session.execute(
            text("DELETE FROM gaokao_volunteer_plan WHERE name LIKE :p"),
            {"p": TEST_PLAN_PREFIX + "%"},
        )
        await session.commit()


@pytest.fixture
def plan_service(nullpool_factory) -> PlanService:
    return PlanService(session_factory=nullpool_factory)


async def _hebei_meta(session) -> tuple[int, int, int, str | None]:
    """河北物理类最新年、人数最多的本科批 (year, type_id, level_id, batch_name)。"""
    row = (
        await session.execute(
            text(
                "SELECT year, type_id, level_id, batch_name FROM gaokao_score_section "
                "WHERE province_id = :p AND type_id = :t "
                "AND total IS NOT NULL AND total <= 5000000 "
                "GROUP BY year, type_id, level_id, batch_name "
                "ORDER BY (COALESCE(batch_name, '') LIKE '%本科%') DESC, MAX(total) DESC "
                "LIMIT 1"
            ),
            {"p": PROVINCE_HEBEI, "t": TYPE_PHYSICS},
        )
    ).fetchone()
    assert row is not None, "河北物理类一分一段数据缺失"
    return row.year, row.type_id, row.level_id, row.batch_name


class TestDiagnose:
    async def test_hebei_physics_600(self, pg_session):
        _year, type_id, level_id, batch_name = await _hebei_meta(pg_session)
        result = await diagnose_mod.diagnose(
            pg_session,
            province_id=PROVINCE_HEBEI,
            type_id=type_id,
            level_id=level_id,
            score=600,
            batch_name=batch_name,
        )
        assert result["province_name"] == "河北"
        assert result["type_name"] == "物理类"
        assert result["rank"] is not None and result["rank"] > 0
        assert result["max_total"] is not None and result["max_total"] > 0
        assert 0 < result["percentile"] <= 1
        assert result["beat_percent"] is not None and 0 <= result["beat_percent"] <= 100
        # 等位分：appositive_fraction[0] 存在
        assert result["equivalent"] is not None
        assert "year" in result["equivalent"] and "score" in result["equivalent"]
        # 标杆院校：985/211/其他 各至多一所，位次合法
        assert 0 < len(result["benchmarks"]) <= 3
        tags = [b["tag"] for b in result["benchmarks"]]
        assert len(tags) == len(set(tags))  # 无重复档位
        for b in result["benchmarks"]:
            assert b["min_section"] is not None and b["min_section"] > 0


class TestRecommend:
    async def test_hebei_physics_rank_30000(self, pg_session):
        result = await recommend_mod.recommend(
            pg_session,
            province_id=PROVINCE_HEBEI,
            type_id=TYPE_PHYSICS,
            rank=30000,
            page=1,
            page_size=20,
        )
        assert result["type_limited"] is False
        assert result["total"] > 0
        assert len(result["items"]) > 0
        for item in result["items"]:
            assert item["school_id"] > 0
            assert item["name"]
            if item["probability"] is not None:
                assert 0 <= item["probability"] <= 100
                expected_tag = recommend_mod.tag_of(item["probability"])
                assert item["tag"] == expected_tag
            else:
                assert item["tag"] is None
                assert item["flags"] == ["数据不足"]
            assert isinstance(item["evidence"], list)

    async def test_subject_hard_filter(self, pg_session):
        """选科硬屏蔽（广东物理类 sg_info 100% 覆盖）：
        历史组合用户的结果集应小于无档案用户（"首选物理"的校被剔除）。"""
        all_result = await recommend_mod.recommend(
            pg_session,
            province_id=PROVINCE_GUANGDONG,
            type_id=TYPE_PHYSICS,
            rank=30000,
            page=1,
            page_size=100,
        )
        filtered = await recommend_mod.recommend(
            pg_session,
            province_id=PROVINCE_GUANGDONG,
            type_id=TYPE_PHYSICS,
            rank=30000,
            user_subjects={"历史", "地理", "政治"},
            page=1,
            page_size=100,
        )
        assert all_result["total"] > 0
        assert filtered["total"] < all_result["total"], "选科不匹配校应被剔除"
        for item in filtered["items"]:
            assert item["subject_note"] in (None, "选科要求待确认")


class TestPlanFlow:
    async def test_plan_lifecycle(self, pg_session, plan_service):
        # 1. 诊断取位次，推荐取真实候选
        _year, type_id, level_id, batch_name = await _hebei_meta(pg_session)
        diag = await diagnose_mod.diagnose(
            pg_session,
            province_id=PROVINCE_HEBEI,
            type_id=type_id,
            level_id=level_id,
            score=600,
            batch_name=batch_name,
        )
        rank = diag["rank"]
        rec = await recommend_mod.recommend(
            pg_session,
            province_id=PROVINCE_HEBEI,
            type_id=TYPE_PHYSICS,
            rank=rank,
            page=1,
            page_size=30,
        )
        assert len(rec["items"]) >= 2, "河北候选不足，无法完成方案链路测试"

        # 2. 建方案 + 加入志愿项（携带推荐快照）
        plan = await plan_service.create_plan(
            {
                "name": TEST_PLAN_PREFIX + "河北物理类",
                "province_id": PROVINCE_HEBEI,
                "province_name": "河北",
                "type_id": TYPE_PHYSICS,
                "score": 600,
                "rank": rank,
            }
        )
        plan_id = plan["id"]
        added = await plan_service.add_items(
            plan_id,
            [
                {
                    "school_id": it["school_id"],
                    "probability": it["probability"],
                    "tag": it["tag"],
                    "min_section": it["min_section"],
                }
                for it in rec["items"][:3]
            ],
        )
        assert len(added) == 3

        # 同校重复加入应去重（结果不新增）
        duplicate = await plan_service.add_items(
            plan_id, [{"school_id": rec["items"][0]["school_id"]}]
        )
        assert duplicate == []

        # 3. 一键理顺：min_section 升序（缺失排尾）
        sorted_plan = await plan_service.sort_plan(plan_id)
        sections = [
            it["min_section"] for it in sorted_plan["items"] if it["min_section"] is not None
        ]
        assert sections == sorted(sections)
        assert [it["sort_order"] for it in sorted_plan["items"]] == list(
            range(1, len(sorted_plan["items"]) + 1)
        )

        # 4. 体检：河北=院校专业组模式
        health = await plan_service.health(plan_id)
        assert health["mode"] == "院校专业组"
        assert health["volunteer_max"] == 96
        assert "score" in health and "checks" in health

        # 5. 导出：xlsx 读回断言列头（院校专业组 6 列）
        content, filename = await plan_service.export_plan(plan_id)
        assert filename.endswith(".xlsx")
        wb = load_workbook(io.BytesIO(content))
        ws = wb.active
        headers = [c.value for c in ws[2]]
        assert headers == [
            "志愿序号",
            "院校代码",
            "院校名称",
            "专业组代码",
            "是否服从调剂",
            "专业代码",
        ]

        # 6. 分享：token 生成 + 公开 GET 200（不鉴权，含体检结论）
        token = await plan_service.create_share(plan_id)
        assert token
        # httpx ASGI 直驱（与测试同事件循环，避免 TestClient 跨循环连接池污染）
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get(f"/api/v1/advisor/share/plan/{token}")
        assert response.status_code == 200
        shared = response.json()
        assert shared["id"] == plan_id
        assert "share_token" not in shared
        assert len(shared["items"]) == len(sorted_plan["items"])
        # 河北方案已配置投档模式 → 分享含体检结论
        assert shared["health"]["mode"] == "院校专业组"
        assert "score" in shared["health"]
        # 无效 token → 404
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            missing = await client.get("/api/v1/advisor/share/plan/not-exist-token")
        assert missing.status_code == 404

        # 7. 删除方案 -> 再查抛 PlanNotFoundError
        await plan_service.delete_plan(plan_id)
        with pytest.raises(PlanNotFoundError):
            await plan_service.get_plan(plan_id)

    async def test_item_move_and_delete(self, pg_session, plan_service):
        """志愿项上移下移（UNIQUE 约束下的原子交换）与删除。"""
        rec = await recommend_mod.recommend(
            pg_session,
            province_id=PROVINCE_HEBEI,
            type_id=TYPE_PHYSICS,
            rank=30000,
            page=1,
            page_size=5,
        )
        assert len(rec["items"]) >= 2
        plan = await plan_service.create_plan({"name": TEST_PLAN_PREFIX + "移动测试"})
        added = await plan_service.add_items(
            plan["id"], [{"school_id": it["school_id"]} for it in rec["items"][:2]]
        )
        first, second = added[0], added[1]
        # 首项上移应报边界错误
        with pytest.raises(PlanValidationError):
            await plan_service.update_item(plan["id"], first["id"], {"move": "up"})
        # 次项上移 -> 顺序互换
        moved = await plan_service.update_item(plan["id"], second["id"], {"move": "up"})
        assert moved["sort_order"] == first["sort_order"]
        plan_after = await plan_service.get_plan(plan["id"])
        orders = [it["sort_order"] for it in plan_after["items"]]
        assert orders == sorted(orders)
        # 更新 adjust
        updated = await plan_service.update_item(plan["id"], second["id"], {"adjust": False})
        assert updated["adjust"] is False
        # 删除首项
        await plan_service.delete_item(plan["id"], first["id"])
        remaining = await plan_service.get_plan(plan["id"])
        assert len(remaining["items"]) == 1


class TestProfile:
    async def test_profile_roundtrip(self, pg_session, nullpool_factory, plan_service):
        original = await plan_service.get_profile()
        await plan_service.update_profile(
            {
                "subject1": "物理",
                "subject2": "化学",
                "subject3": "生物",
                "tuition_limit": 60000,
                "color_vision": "正常",
            }
        )
        updated = await plan_service.get_profile()
        assert updated["subject1"] == "物理"
        assert updated["subject2"] == "化学"
        assert updated["subject3"] == "生物"
        assert updated["tuition_limit"] == 60000
        assert updated["color_vision"] == "正常"
        # 恢复原值（SQL 全字段写，None 也恢复），避免污染其他用例
        async with nullpool_factory() as session:
            await session.execute(
                text(
                    "UPDATE gaokao_user_profile SET color_vision = :cv, height = :h, "
                    "foreign_language = :fl, english_score = :es, math_score = :ms, "
                    "tuition_limit = :tl, subject1 = :s1, subject2 = :s2, "
                    "subject3 = :s3, updated_at = now() WHERE id = 1"
                ),
                {
                    "cv": original["color_vision"],
                    "h": original["height"],
                    "fl": original["foreign_language"],
                    "es": original["english_score"],
                    "ms": original["math_score"],
                    "tl": original["tuition_limit"],
                    "s1": original["subject1"],
                    "s2": original["subject2"],
                    "s3": original["subject3"],
                },
            )
            await session.commit()
        restored = await plan_service.get_profile()
        for key in ("subject1", "subject2", "subject3", "tuition_limit", "color_vision"):
            assert restored[key] == original[key]
