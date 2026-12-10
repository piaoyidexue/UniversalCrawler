"""report 线索报告单元测试：事实/推断分区 + 证据链 + LLM 润色回退。"""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from crawler.intel import matching, report
from crawler.intel.llm import RuleFallback

NOW = dt.datetime(2026, 12, 15, tzinfo=dt.UTC)


def make_company():
    return SimpleNamespace(
        id=1,
        company_name="测试机械制造有限公司",
        credit_code="91320500MA1TEST00X",
        industry_code="C34",
        industry_name="通用设备制造业",
        province="江苏省",
        city="苏州市",
        district=None,
        registered_capital=Decimal("5000000"),
        establish_date=dt.date(2015, 6, 1),
        business_status="存续",
        business_scope="通用设备、机械制造",
        official_website="https://example.com",
        data_quality_score=Decimal("83.33"),
    )


def make_signal(id=1, signal_type="PROCUREMENT", tier="direct"):
    return SimpleNamespace(
        id=id,
        signal_type=signal_type,
        signal_tier=tier,
        signal_title="采购公告：数控设备",
        signal_summary="采购数控设备一批",
        signal_strength=Decimal(90),
        confidence=Decimal(90),
        occurred_at=NOW,
        detected_at=NOW,
        evidence={
            "source_record_id": 10,
            "source_url": "https://example.com/notice/1",
            "snippet": "采购数控设备一批，预算 150 万元",
        },
    )


def make_campaign():
    return SimpleNamespace(id=7, campaign_name="测试活动")


def make_score():
    return matching.LeadScore(
        fit=80,
        intent=90,
        freshness=100,
        quality=100,
        total=90,
        level="A",
        matched_keywords=["机械制造"],
        reasons=["意向强度 90"],
        signal_ids=[1],
    )


class TestBuildReport:
    def test_facts_inference_separation(self):
        result = report.build_report(
            make_company(), make_score(), [make_signal()], make_campaign(), now=NOW
        )
        assert result["rule_version"] == report.RULE_VERSION
        # 事实区只含客观画像字段，不含评分/建议
        facts = result["facts"]
        assert facts["company_name"] == "测试机械制造有限公司"
        assert facts["registered_capital_yuan"] == "5000000"
        assert not {"summary", "suggestions", "total_score"} & set(facts)
        # 推断区含评分结论与建议
        inference = result["inference"]
        assert inference["total_score"] == 90
        assert inference["lead_level"] == "A"
        assert inference["suggestions"]
        assert not {"credit_code", "business_scope"} & set(inference)

    def test_evidence_chain_traceable(self):
        result = report.build_report(
            make_company(), make_score(), [make_signal()], make_campaign(), now=NOW
        )
        chain = result["evidence_chain"]
        assert len(chain) == 1
        assert chain[0]["signal_id"] == 1
        assert chain[0]["source_url"] == "https://example.com/notice/1"
        assert chain[0]["source_record_id"] == 10
        assert "预算" in chain[0]["snippet"]

    def test_risk_excluded_from_chain_and_summary(self):
        sigs = [make_signal(), make_signal(id=2, signal_type="BUSINESS_RISK", tier="direct")]
        result = report.build_report(make_company(), make_score(), sigs, make_campaign(), now=NOW)
        assert all(e["signal_type"] != "BUSINESS_RISK" for e in result["evidence_chain"])
        assert "BUSINESS_RISK" not in result["signal_summary"]
        assert result["signal_summary"]["PROCUREMENT"] == 1

    def test_direct_suggestion(self):
        result = report.build_report(
            make_company(), make_score(), [make_signal()], make_campaign(), now=NOW
        )
        assert any("采购" in s for s in result["inference"]["suggestions"])

    def test_missing_fields_none(self):
        company = make_company()
        company.credit_code = None
        company.official_website = None
        result = report.build_report(
            company, make_score(), [make_signal()], make_campaign(), now=NOW
        )
        assert result["facts"]["credit_code"] is None
        assert result["facts"]["official_website"] is None


class TestPolish:
    async def test_disabled_llm_keeps_template(self):
        result = report.build_report(
            make_company(), make_score(), [make_signal()], make_campaign(), now=NOW
        )
        original = result["inference"]["summary"]
        polished = await report.polish_report(RuleFallback(), result)
        assert polished["inference"]["summary"] == original
        assert "generated_by" not in polished["inference"]

    async def test_enabled_llm_replaces_summary_only(self):
        class FakeLlm:
            enabled = True

            async def generate_text(self, system, user):
                return "LLM 生成的跟进摘要"

        result = report.build_report(
            make_company(), make_score(), [make_signal()], make_campaign(), now=NOW
        )
        facts_before = dict(result["facts"])
        polished = await report.polish_report(FakeLlm(), result)
        assert polished["inference"]["summary"] == "LLM 生成的跟进摘要"
        assert polished["inference"]["generated_by"] == "llm"
        assert polished["facts"] == facts_before

    async def test_llm_failure_keeps_template(self):
        class BrokenLlm:
            enabled = True

            async def generate_text(self, system, user):
                return None

        result = report.build_report(
            make_company(), make_score(), [make_signal()], make_campaign(), now=NOW
        )
        original = result["inference"]["summary"]
        polished = await report.polish_report(BrokenLlm(), result)
        assert polished["inference"]["summary"] == original
