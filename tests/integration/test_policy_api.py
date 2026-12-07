"""招生政策集成测试（真实 Docker PG，it_ 前缀数据自动清理）。

验证链路：四表就绪（seed 来源目录）→ document→rule→version 管道 →
policy API 端点（401/查询/单飞触发）→ 推荐选科屏蔽升级 → 投档模拟端点。
"""

import asyncio
import datetime as dt

import pytest
from crawler.advisor import recommend as recommend_mod
from crawler.advisor.plans import PlanService
from crawler.api.app import app
from crawler.core.config import settings
from crawler.gaokao.policy_syncers import PolicySyncService
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

PROVINCE_HEBEI = 13
TYPE_PHYSICS = 2073
TEST_PLAN_PREFIX = "it_"
TEST_SCHOOL_ID = 999998  # 测试专用院校（不存在于院校库，仅政策表挂靠）
TEST_PAGE_ID = 99123456  # 溯源页 id（无 FK，仅溯源字段）

# 两版章程文本：仅单科分数不同（110 -> 115），验证 modify 版本流水
CHARTER_V1 = (
    "<p>普通类专业录取实行分数优先。</p><p>英语成绩不低于110分。</p><p>首选物理，再选不限。</p>"
)
CHARTER_V2 = (
    "<p>普通类专业录取实行分数优先。</p><p>英语成绩不低于115分。</p><p>首选物理，再选不限。</p>"
)


def _rows(charter: str) -> list[tuple]:
    """构造 _process_batch 输入形态（对齐 crawl_page_content 行）。"""
    return [
        (
            TEST_PAGE_ID,
            "it_章程测试",
            charter,
            dt.datetime(2024, 5, 1, tzinfo=dt.UTC),
            {"news_type": "68002", "school_id": str(TEST_SCHOOL_ID), "year": 2024},
        )
    ]


@pytest.fixture
async def policy_service(nullpool_factory) -> PolicySyncService:
    return PolicySyncService(session_factory=nullpool_factory)


@pytest.fixture(autouse=True)
async def _cleanup_policy_data(nullpool_factory):
    """每个测试后清理测试政策数据（版本流水 -> 规则 -> 文档）与 it_ 方案。"""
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
        await session.execute(
            text("DELETE FROM gaokao_policy_rule WHERE rule_key = 'subject-it'"),
        )
        await session.execute(
            text("DELETE FROM gaokao_policy_document WHERE origin_page_id = :p"),
            {"p": TEST_PAGE_ID},
        )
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


class TestPolicyTables:
    async def test_tables_and_seed(self, pg_session):
        for table in (
            "gaokao_policy_source",
            "gaokao_policy_document",
            "gaokao_policy_rule",
            "gaokao_policy_rule_version",
        ):
            await pg_session.execute(text(f"SELECT COUNT(*) FROM {table}"))  # 不存在即抛
        # seed：国家级 + 31 省考试院（A/B 级）
        sources = (
            await pg_session.execute(
                text("SELECT COUNT(*) FROM gaokao_policy_source WHERE source_level IN ('A', 'B')")
            )
        ).scalar_one()
        assert sources >= 35


class TestPolicyPipeline:
    async def test_document_rule_version_flow(self, policy_service, nullpool_factory):
        """document→rule→version 管道：新增 -> 变更(modify) -> 幂等重跑零新增。"""
        async with nullpool_factory() as session:
            source_id = await policy_service._get_gkcx_source_id(session)
            assert source_id is not None, "掌上高考来源目录 seed 缺失"

            # 1. 第一版：文档入库 + 规则提取 + add 版本
            stats1 = await policy_service._process_batch(session, source_id, _rows(CHARTER_V1))
            await session.commit()
        assert stats1["documents"] == 1
        assert stats1["rules"] >= 3, f"规则数不足: {stats1}"  # admission + single_score + subject
        assert stats1["versions"] == stats1["rules"]

        async with nullpool_factory() as session:
            doc = (
                await session.execute(
                    text(
                        "SELECT id, school_id, origin_page_id FROM gaokao_policy_document "
                        "WHERE origin_page_id = :p"
                    ),
                    {"p": TEST_PAGE_ID},
                )
            ).fetchone()
            assert doc is not None
            assert doc.school_id == TEST_SCHOOL_ID
            rule = (
                await session.execute(
                    text(
                        "SELECT rule_content, confidence, source_document_id "
                        "FROM gaokao_policy_rule WHERE school_id = :s "
                        "AND rule_key = 'single_score-英语'"
                    ),
                    {"s": TEST_SCHOOL_ID},
                )
            ).fetchone()
            assert rule is not None
            assert rule.rule_content["min_score"] == 110
            assert rule.rule_content.get("quote"), "规则应携带原文引用"
            assert rule.confidence >= 0.3
            assert rule.source_document_id == doc.id

            # 2. 第二版（单科 110 -> 115）：新文档 + modify 版本流水
            stats2 = await policy_service._process_batch(session, source_id, _rows(CHARTER_V2))
            await session.commit()
        assert stats2["documents"] == 1
        assert stats2["versions"] >= 1

        async with nullpool_factory() as session:
            rule2 = (
                await session.execute(
                    text(
                        "SELECT rule_content FROM gaokao_policy_rule "
                        "WHERE school_id = :s AND rule_key = 'single_score-英语'"
                    ),
                    {"s": TEST_SCHOOL_ID},
                )
            ).fetchone()
            assert rule2.rule_content["min_score"] == 115
            versions = (
                await session.execute(
                    text(
                        "SELECT v.change_type, v.old_content, v.new_content "
                        "FROM gaokao_policy_rule_version v "
                        "JOIN gaokao_policy_rule r ON v.rule_id = r.id "
                        "WHERE r.school_id = :s AND r.rule_key = 'single_score-英语' "
                        "ORDER BY v.id"
                    ),
                    {"s": TEST_SCHOOL_ID},
                )
            ).fetchall()
            assert versions[0].change_type == "add"
            assert versions[-1].change_type == "modify"
            assert versions[-1].old_content["min_score"] == 110
            assert versions[-1].new_content["min_score"] == 115

            # 3. 相同文本重跑：file_hash 幂等去重，零新增
            stats3 = await policy_service._process_batch(session, source_id, _rows(CHARTER_V2))
            await session.commit()
        assert stats3 == {"documents": 0, "rules": 0, "versions": 0}


class TestPolicyApi:
    async def test_policy_endpoints(self, policy_service, nullpool_factory):
        async with nullpool_factory() as session:
            source_id = await policy_service._get_gkcx_source_id(session)
            await policy_service._process_batch(session, source_id, _rows(CHARTER_V1))
            await session.commit()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)

            # 未鉴权 401
            resp = await client.get("/api/v1/advisor/policy/rules")
            assert resp.status_code == 401

            # 规则浏览（school_id 过滤 + quote 可追溯）
            resp = await client.get(
                "/api/v1/advisor/policy/rules",
                headers=headers,
                params={"school_id": TEST_SCHOOL_ID},
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["total"] >= 3
            assert all(it["rule_content"].get("quote") for it in data["items"])
            types = {it["policy_type"] for it in data["items"]}
            assert "major_restriction" in types

            # 规则浏览（policy_type 过滤）
            resp = await client.get(
                "/api/v1/advisor/policy/rules",
                headers=headers,
                params={"school_id": TEST_SCHOOL_ID, "policy_type": "subject_requirement"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["total"] >= 1
            assert {it["policy_type"] for it in data["items"]} == {"subject_requirement"}

            # 文档浏览（标题关键词）
            resp = await client.get(
                "/api/v1/advisor/policy/documents",
                headers=headers,
                params={"keyword": "it_章程"},
            )
            assert resp.status_code == 200
            assert resp.json()["total"] >= 1

            # 来源目录
            resp = await client.get("/api/v1/advisor/policy/sources", headers=headers)
            assert resp.status_code == 200
            assert len(resp.json()) >= 35

    async def test_policy_sync_single_flight(self, monkeypatch):
        """触发存量解析：202 启动 -> 运行中 409 -> 完成后可再次触发。"""
        from crawler.gaokao.policy_syncers import policy_service

        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_run_sync(trigger):
            policy_service._job_id = -99001
            started.set()
            try:
                await release.wait()
            finally:
                policy_service._job_id = None

        monkeypatch.setattr(policy_service, "run_sync", fake_run_sync)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = await _login_headers(client)
            resp = await client.post("/api/v1/advisor/policy/sync", headers=headers)
            assert resp.status_code == 202
            assert resp.json()["message"] == "policy sync started"
            # 等后台任务真正开始（事件循环让出后 fake 才被调度）
            await started.wait()
            # 运行中重复触发 -> 409 单飞
            resp = await client.post("/api/v1/advisor/policy/sync", headers=headers)
            assert resp.status_code == 409
            # 放行任务结束后可再次触发 -> 202
            release.set()
            await asyncio.sleep(0.1)
            resp = await client.post("/api/v1/advisor/policy/sync", headers=headers)
            assert resp.status_code == 202
            await started.wait()
        assert policy_service.is_running is False


class TestPolicyEngineDb:
    async def test_load_rules_year_window(self, nullpool_factory):
        """load_rules 年份窗口在真实 SQL 下生效：year=2025 只取 effective_year<=2025。"""
        from crawler.advisor.policy_engine import load_rules
        from crawler.gaokao.models import GaokaoPolicyRule

        def it_rule(year: int, subjects: list[str]) -> GaokaoPolicyRule:
            return GaokaoPolicyRule(
                policy_type="subject_requirement",
                policy_name="集成测试",
                rule_key="subject-it",
                rule_content={"mode": "all", "subjects": subjects},
                effective_year=year,
                school_id=None,
                province_id=None,
                source_document_id=None,
                confidence=0.9,
                review_status=0,
            )

        async with nullpool_factory() as session:
            session.add(it_rule(2023, ["物理"]))
            session.add(it_rule(2026, ["化学"]))
            await session.commit()

            grouped = await load_rules(session, None, None, year=2025)
            rules = [
                r for r in grouped.get("subject_requirement", []) if r["rule_key"] == "subject-it"
            ]
            assert len(rules) == 1
            assert rules[0]["effective_year"] == 2023

            # 不限年份：同层取最新
            grouped_all = await load_rules(session, None, None, None)
            rules_all = [
                r
                for r in grouped_all.get("subject_requirement", [])
                if r["rule_key"] == "subject-it"
            ]
            assert len(rules_all) == 1
            assert rules_all[0]["effective_year"] == 2026


class TestRecommendPolicyUpgrade:
    async def test_hebei_recommend_nonempty_with_excluded(self, pg_session):
        """选科屏蔽升级后：河北物理类推荐非空，响应携带 excluded/excluded_total。"""
        result = await recommend_mod.recommend(
            pg_session,
            province_id=PROVINCE_HEBEI,
            type_id=TYPE_PHYSICS,
            rank=30000,
            user_subjects={"历史", "地理", "政治"},
            page=1,
            page_size=50,
        )
        assert result["total"] > 0, "河北物理类推荐不应为空"
        assert "excluded" in result and isinstance(result["excluded"], list)
        assert "excluded_total" in result and isinstance(result["excluded_total"], int)
        for item in result["items"]:
            assert item["subject_note"] in (None, "选科要求待确认")
        for ex in result["excluded"]:
            assert ex["school_id"] > 0
            assert ex["reasons"], "被筛院校必须携带原因"


class TestSimulatePlan:
    async def test_simulate_plan_reference(self, pg_session, nullpool_factory):
        """投档模拟（参考口径）：结构合法 + reference/rank/data_year 标注。"""
        plan_service = PlanService(session_factory=nullpool_factory)
        rec = await recommend_mod.recommend(
            pg_session,
            province_id=PROVINCE_HEBEI,
            type_id=TYPE_PHYSICS,
            rank=30000,
            page=1,
            page_size=50,
        )
        # 只取院校库中存在的候选（gaokao_score_province 与 gaokao_college 可能不齐）
        college_ids = {
            r[0]
            for r in (
                await pg_session.execute(
                    text("SELECT school_id FROM gaokao_college WHERE school_id = ANY(:ids)"),
                    {"ids": [it["school_id"] for it in rec["items"]]},
                )
            ).fetchall()
        }
        valid = [it for it in rec["items"] if it["school_id"] in college_ids]
        assert len(valid) >= 2, "河北候选不足，无法模拟出档"
        plan = await plan_service.create_plan(
            {
                "name": TEST_PLAN_PREFIX + "模拟出档",
                "province_id": PROVINCE_HEBEI,
                "province_name": "河北",
                "type_id": TYPE_PHYSICS,
                "rank": 30000,
            }
        )
        await plan_service.add_items(
            plan["id"],
            [
                {"school_id": it["school_id"], "min_section": it["min_section"]}
                for it in valid[:3]
            ],
        )
        result = await plan_service.simulate_plan(plan["id"])
        assert result["reference"] is True, "参考口径必须显式标注"
        assert result["rank"] == 30000
        assert isinstance(result["unmatched"], bool)
        assert "data_year" in result
        if result["unmatched"] is False:
            assert isinstance(result["matched_index"], int)
            assert result["matched_index"] >= 0
            assert result["school"]
            assert result["matched_min_section"] and result["matched_min_section"] > 0
        else:
            assert result["matched_index"] is None
