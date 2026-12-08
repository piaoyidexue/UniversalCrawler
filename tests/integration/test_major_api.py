"""院校专业选择集成测试（真实 Docker PG，it_ 前缀数据自动清理）。

验证链路：majors 双源端点（score 分数线源 / catalog 目录兜底）→ items major_names
增改（清洗去重）→ health 专业级检查（选科 ERROR + 章程限制 WARNING）→
专业级规则落库（章程段含专业名 → rule_key 带冒号）。
"""

import datetime as dt

import pytest
from crawler.advisor.plans import PlanService, PlanValidationError
from crawler.api.app import app
from crawler.core.config import settings
from crawler.gaokao.models import GaokaoPolicyRule
from crawler.gaokao.policy_syncers import PolicySyncService
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

PROVINCE_HEBEI = 13
TYPE_PHYSICS = 2073
TEST_PLAN_PREFIX = "it_"
TEST_SCHOOL_ID = 999998  # 政策管道测试专用院校（不在院校库，仅政策表挂靠）
TEST_PAGE_ID = 99123457  # 溯源页 id（无 FK，仅溯源字段）
TEST_RULE_YEAR = 2030  # health 测试临时规则年份标记（清理用）

# 章程含专业名条款：分段后限制条款下沉为专业级规则
CHARTER_MAJOR = (
    "<p>第一条 录取规则</p><p>临床医学专业英语成绩不低于120分。</p>"
    "<p>第二条 体检要求</p><p>护理学专业色盲考生不予录取。</p>"
)


def _rows(charter: str) -> list[tuple]:
    """构造 _process_batch 输入形态（对齐 crawl_page_content 行）。"""
    return [
        (
            TEST_PAGE_ID,
            "it_专业章程测试",
            charter,
            dt.datetime(2024, 5, 1, tzinfo=dt.UTC),
            {"news_type": "68002", "school_id": str(TEST_SCHOOL_ID), "year": 2024},
        )
    ]


async def _pick_score_school(session) -> int | None:
    """河北物理类 score_special 最新年 >=5 行的院校（score 分数线源）。"""
    return (
        await session.execute(
            text(
                "SELECT ss.school_id FROM gaokao_score_special ss "
                "WHERE ss.local_province_name = '河北' AND ss.local_type_name = '物理类' "
                "AND ss.year = (SELECT MAX(year) FROM gaokao_score_special "
                "WHERE local_province_name = '河北' AND local_type_name = '物理类') "
                "AND ss.spname IS NOT NULL "
                "GROUP BY ss.school_id HAVING COUNT(*) >= 5 LIMIT 1"
            )
        )
    ).scalar_one_or_none()


async def _pick_catalog_school(session) -> int | None:
    """college_special >=5 行且无河北 score_special 的院校（catalog 目录兜底源）。

    生产库 gaokao_college_special 暂为空（目录同步未跑），test_catalog_fallback
    改为自插测试数据验证端点路径，本 helper 保留备用。
    """
    return (
        await session.execute(
            text(
                "SELECT cs.school_id FROM gaokao_college_special cs "
                "WHERE NOT EXISTS (SELECT 1 FROM gaokao_score_special ss "
                "WHERE ss.school_id = cs.school_id AND ss.local_province_name = '河北') "
                "GROUP BY cs.school_id HAVING COUNT(*) >= 5 LIMIT 1"
            )
        )
    ).scalar_one_or_none()


@pytest.fixture
def plan_service(nullpool_factory) -> PlanService:
    return PlanService(session_factory=nullpool_factory)


@pytest.fixture
async def policy_service(nullpool_factory) -> PolicySyncService:
    return PolicySyncService(session_factory=nullpool_factory)


@pytest.fixture(autouse=True)
async def _cleanup_major_data(nullpool_factory):
    """每个测试后清理测试政策数据、临时院校/专业级规则与 it_ 方案。"""
    yield
    async with nullpool_factory() as session:
        await session.execute(
            text(
                "DELETE FROM gaokao_policy_rule_version WHERE rule_id IN "
                "(SELECT id FROM gaokao_policy_rule WHERE school_id = :s)"
            ),
            {"s": TEST_SCHOOL_ID},
        )
        await session.execute(
            text("DELETE FROM gaokao_policy_rule WHERE school_id = :s"),
            {"s": TEST_SCHOOL_ID},
        )
        # 临时专业级规则（真实院校 + 年份标记，避免污染存量规则）
        await session.execute(
            text(
                "DELETE FROM gaokao_policy_rule_version WHERE rule_id IN "
                "(SELECT id FROM gaokao_policy_rule WHERE effective_year = :y)"
            ),
            {"y": TEST_RULE_YEAR},
        )
        await session.execute(
            text("DELETE FROM gaokao_policy_rule WHERE effective_year = :y"),
            {"y": TEST_RULE_YEAR},
        )
        await session.execute(
            text("DELETE FROM gaokao_policy_document WHERE origin_page_id = :p"),
            {"p": TEST_PAGE_ID},
        )
        # 临时测试院校行（add_items 院校校验依赖）
        await session.execute(
            text("DELETE FROM gaokao_college WHERE school_id = :s"),
            {"s": TEST_SCHOOL_ID},
        )
        # 临时测试目录行（catalog 兜底用例自插数据）
        await session.execute(
            text("DELETE FROM gaokao_college_special WHERE school_id = :s"),
            {"s": TEST_SCHOOL_ID},
        )
        # 临时测试专业行（河北真实数据 sg_info 缺失，选科检查用例自插数据）
        await session.execute(text("DELETE FROM gaokao_score_special WHERE source_id LIKE 'it_%'"))
        await session.execute(
            text("DELETE FROM gaokao_volunteer_plan WHERE name LIKE :p"),
            {"p": TEST_PLAN_PREFIX + "%"},
        )
        await session.commit()


async def _login_headers(client: AsyncClient) -> dict:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _restore_profile(session, original: dict) -> None:
    """恢复防雷档案全字段（health 用例污染防护）。"""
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


class TestMajorsEndpoint:
    async def test_score_source(self, pg_session):
        """河北物理类院校：score 分数线源（含位次/选科要求）。"""
        sid = await _pick_score_school(pg_session)
        if sid is None:
            pytest.skip("河北物理类 score_special 数据缺失")
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await client.get(
                f"/api/v1/advisor/colleges/{sid}/majors",
                params={"province_id": PROVINCE_HEBEI, "type_id": TYPE_PHYSICS},
                headers=headers,
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["school_id"] == sid
        assert data["source"] == "score"
        assert data["year"]
        assert data["total"] == len(data["items"]) > 0
        item = data["items"][0]
        assert item["spname"]
        assert item["source"] == "score"
        assert "min_section" in item and "sg_info" in item

    async def test_catalog_fallback(self, nullpool_factory):
        """无河北分数线院校：catalog 目录兜底（无位次/选科，note 标注）。

        生产库 gaokao_college_special 暂为空，本用例插入测试目录行验证端点路径；
        同 special_id 两年数据验证 DISTINCT ON 取最新年。
        """
        async with nullpool_factory() as session:
            await session.execute(
                text(
                    "INSERT INTO gaokao_college (school_id, name, code_enroll) VALUES (:s, :n, :c)"
                ),
                {"s": TEST_SCHOOL_ID, "n": "it_测试院校", "c": "IT01"},
            )
            await session.execute(
                text(
                    "INSERT INTO gaokao_college_special "
                    "(school_id, special_id, special_name, limit_year, year, "
                    "nation_feature, nation_first_class, xueke_rank_score, code) "
                    "VALUES "
                    "(:s, 1, '临床医学', '五年', :y, '1', '1', 'A+', '100201K'), "
                    "(:s, 1, '临床医学', '五年', :y2, '1', '1', 'A+', '100201K'), "
                    "(:s, 2, '口腔医学', '五年', :y, '0', '0', 'B+', '100301K')"
                ),
                {"s": TEST_SCHOOL_ID, "y": 2023, "y2": 2024},
            )
            await session.commit()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await client.get(
                f"/api/v1/advisor/colleges/{TEST_SCHOOL_ID}/majors",
                params={"province_id": PROVINCE_HEBEI, "type_id": TYPE_PHYSICS},
                headers=headers,
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["source"] == "catalog"
        assert data["note"]
        assert data["total"] == len(data["items"]) == 2
        item = data["items"][0]
        assert item["special_name"]
        assert item["source"] == "catalog"
        assert "min_section" not in item
        # DISTINCT ON (special_id) 取最新年：临床医学行 year 为 2024
        by_name = {it["special_name"]: it for it in data["items"]}
        assert by_name["临床医学"]["year"] == 2024
        assert by_name["临床医学"]["nation_feature"] == "1"
        assert by_name["临床医学"]["xueke_rank_score"] == "A+"

    async def test_year_param(self, pg_session):
        """指定年份查询：响应 year 与请求一致。"""
        sid = await _pick_score_school(pg_session)
        if sid is None:
            pytest.skip("河北物理类 score_special 数据缺失")
        max_year = (
            await pg_session.execute(
                text(
                    "SELECT MAX(year) FROM gaokao_score_special "
                    "WHERE school_id = :s AND local_province_name = '河北' "
                    "AND local_type_name = '物理类'"
                ),
                {"s": sid},
            )
        ).scalar_one()
        assert max_year is not None
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await client.get(
                f"/api/v1/advisor/colleges/{sid}/majors",
                params={
                    "province_id": PROVINCE_HEBEI,
                    "type_id": TYPE_PHYSICS,
                    "year": max_year,
                },
                headers=headers,
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["source"] == "score"
        assert data["year"] == max_year
        assert all(it["year"] == max_year for it in data["items"])


class TestItemsMajorNames:
    async def test_add_and_update_major_names(self, pg_session, plan_service):
        """志愿项 major_names 增改：清洗去重落库 + 更新生效 + 非法类型报错。"""
        sid = await _pick_score_school(pg_session)
        if sid is None:
            pytest.skip("河北物理类 score_special 数据缺失")
        plan = await plan_service.create_plan(
            {
                "name": TEST_PLAN_PREFIX + "专业增改",
                "province_id": PROVINCE_HEBEI,
                "province_name": "河北",
                "type_id": TYPE_PHYSICS,
            }
        )
        added = await plan_service.add_items(
            plan["id"], [{"school_id": sid, "major_names": ["临床医学", " 临床医学 ", "口腔医学"]}]
        )
        assert len(added) == 1
        assert added[0]["major_names"] == ["临床医学", "口腔医学"]  # 去重 + strip

        fetched = await plan_service.get_plan(plan["id"])
        assert fetched["items"][0]["major_names"] == ["临床医学", "口腔医学"]

        updated = await plan_service.update_item(
            plan["id"], added[0]["id"], {"major_names": ["计算机科学与技术"]}
        )
        assert updated["major_names"] == ["计算机科学与技术"]

        # 清空
        cleared = await plan_service.update_item(plan["id"], added[0]["id"], {"major_names": []})
        assert cleared["major_names"] == []

        # 非法类型 → PlanValidationError
        with pytest.raises(PlanValidationError):
            await plan_service.update_item(plan["id"], added[0]["id"], {"major_names": "临床医学"})


class TestHealthMajorChecks:
    async def test_major_subject_error(self, nullpool_factory, plan_service):
        """意向专业选科不匹配 → health ERROR major_subject（原文可追溯）。

        河北真实数据最新年 sg_info 全为空，本用例插入测试专业行验证代码路径。
        """
        async with nullpool_factory() as session:
            await session.execute(
                text(
                    "INSERT INTO gaokao_college (school_id, name, code_enroll) VALUES (:s, :n, :c)"
                ),
                {"s": TEST_SCHOOL_ID, "n": "it_测试院校", "c": "IT01"},
            )
            await session.execute(
                text(
                    "INSERT INTO gaokao_score_special "
                    "(source_id, school_id, spname, local_province_name, "
                    "local_type_name, year, sg_info) "
                    "VALUES (:src, :s, :sp, '河北', '物理类', :y, :sg)"
                ),
                {
                    "src": "it_测试专业行",
                    "s": TEST_SCHOOL_ID,
                    "sp": "临床医学",
                    "y": TEST_RULE_YEAR,
                    "sg": "首选物理，再选化学/生物(2选1)",
                },
            )
            await session.commit()

        original = await plan_service.get_profile()
        # 文科组合与物理类专业必不匹配
        await plan_service.update_profile(
            {"subject1": "历史", "subject2": "地理", "subject3": "政治"}
        )
        plan = await plan_service.create_plan(
            {
                "name": TEST_PLAN_PREFIX + "体检选科",
                "province_id": PROVINCE_HEBEI,
                "province_name": "河北",
                "type_id": TYPE_PHYSICS,
            }
        )
        await plan_service.add_items(
            plan["id"], [{"school_id": TEST_SCHOOL_ID, "major_names": ["临床医学"]}]
        )
        health = await plan_service.health(plan["id"])
        checks = [c for c in health["checks"] if c["code"] == "major_subject"]
        assert checks, f"未检出专业选科不匹配: {health}"
        assert checks[0]["level"] == "error"
        assert "临床医学" in checks[0]["message"]
        assert "要求原文" in checks[0]["message"]

        # 选科匹配（物化生）→ 不报
        await plan_service.update_profile(
            {"subject1": "物理", "subject2": "化学", "subject3": "生物"}
        )
        health2 = await plan_service.health(plan["id"])
        assert not any(c["code"] == "major_subject" for c in health2["checks"])

        async with nullpool_factory() as session:
            await _restore_profile(session, original)

    async def test_major_restriction_warning(self, nullpool_factory, plan_service):
        """专业级章程限制命中意向专业 → health WARNING major_restriction（rule_ref 可追溯）。

        用测试专用院校（临时插入 college 行 + 政策规则），隔离真实院校存量规则干扰。
        """
        async with nullpool_factory() as session:
            session.add(
                GaokaoPolicyRule(
                    school_id=TEST_SCHOOL_ID,
                    province_id=None,
                    policy_type="major_restriction",
                    policy_name="专业限制",
                    rule_key="single_score-英语:临床医学",
                    rule_content={
                        "subject": "英语",
                        "min_score": 140,
                        "major_name": "临床医学",
                        "quote": "临床医学专业英语成绩不低于140分",
                    },
                    effective_year=TEST_RULE_YEAR,
                    confidence=0.9,
                    review_status=0,
                )
            )
            await session.execute(
                text(
                    "INSERT INTO gaokao_college (school_id, name, code_enroll) VALUES (:s, :n, :c)"
                ),
                {"s": TEST_SCHOOL_ID, "n": "it_测试院校", "c": "IT01"},
            )
            await session.commit()

        original = await plan_service.get_profile()
        await plan_service.update_profile({"english_score": 100})
        plan = await plan_service.create_plan(
            {
                "name": TEST_PLAN_PREFIX + "体检限制",
                "province_id": PROVINCE_HEBEI,
                "province_name": "河北",
                "type_id": TYPE_PHYSICS,
            }
        )
        await plan_service.add_items(
            plan["id"], [{"school_id": TEST_SCHOOL_ID, "major_names": ["临床医学"]}]
        )
        health = await plan_service.health(plan["id"])
        # 精确匹配本次临时规则（省级存量规则可能存在，不干扰断言）
        hit = [
            c
            for c in health["checks"]
            if c["code"] == "major_restriction" and "140" in c["message"]
        ]
        assert hit, f"未检出专业级章程限制: {health}"
        assert hit[0]["level"] == "warning"
        assert hit[0]["rule_ref"]["quote"] == "临床医学专业英语成绩不低于140分"

        # 未命中意向专业 → 不误杀（临时规则不出现）
        plan2 = await plan_service.create_plan(
            {
                "name": TEST_PLAN_PREFIX + "体检限制2",
                "province_id": PROVINCE_HEBEI,
                "province_name": "河北",
                "type_id": TYPE_PHYSICS,
            }
        )
        await plan_service.add_items(
            plan2["id"], [{"school_id": TEST_SCHOOL_ID, "major_names": ["口腔医学"]}]
        )
        health2 = await plan_service.health(plan2["id"])
        assert not any(
            c["code"] == "major_restriction" and "140" in c["message"] for c in health2["checks"]
        )

        async with nullpool_factory() as session:
            await _restore_profile(session, original)


class TestMajorRulePipeline:
    async def test_major_rule_landing(self, policy_service, nullpool_factory):
        """章程段含专业名 → 专业级规则落库（rule_key 带冒号 + major_name）。"""
        async with nullpool_factory() as session:
            source_id = await policy_service._get_gkcx_source_id(session)
            assert source_id is not None, "掌上高考来源目录 seed 缺失"
            stats = await policy_service._process_batch(session, source_id, _rows(CHARTER_MAJOR))
            await session.commit()
        assert stats["documents"] == 1
        assert stats["rules"] >= 2, f"专业级规则数不足: {stats}"
        assert stats["versions"] == stats["rules"]

        async with nullpool_factory() as session:
            score_rule = (
                await session.execute(
                    text(
                        "SELECT rule_key, rule_content, confidence FROM gaokao_policy_rule "
                        "WHERE school_id = :s AND rule_key = :k"
                    ),
                    {"s": TEST_SCHOOL_ID, "k": "single_score-英语:临床医学"},
                )
            ).fetchone()
            assert score_rule is not None, "单科专业级规则未落库"
            assert score_rule.rule_content["major_name"] == "临床医学"
            assert score_rule.rule_content["min_score"] == 120
            assert score_rule.rule_content.get("quote")
            assert score_rule.confidence >= 0.3

            health_rule = (
                await session.execute(
                    text(
                        "SELECT rule_content FROM gaokao_policy_rule "
                        "WHERE school_id = :s AND rule_key = :k"
                    ),
                    {"s": TEST_SCHOOL_ID, "k": "health:护理学"},
                )
            ).fetchone()
            assert health_rule is not None, "体检专业级规则未落库"
            assert health_rule.rule_content["major_name"] == "护理学"

            # 无专业名条款应维持院校级（不产生带冒号的院校级噪声）
            school_level = (
                await session.execute(
                    text(
                        "SELECT COUNT(*) FROM gaokao_policy_rule "
                        "WHERE school_id = :s AND rule_key = 'single_score-英语'"
                    ),
                    {"s": TEST_SCHOOL_ID},
                )
            ).scalar_one()
            assert school_level == 0
