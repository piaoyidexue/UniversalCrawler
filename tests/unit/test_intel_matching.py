"""matching 评分单元测试：整数阈值边界 / 负向过滤 / tier 折算 / 权重覆盖。"""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from crawler.intel import matching

NOW = dt.datetime(2026, 12, 15, tzinfo=dt.UTC)


def make_company(**overrides):
    base = {
        "id": 1,
        "company_name": "测试机械制造有限公司",
        "business_scope": "通用设备、机械制造、数控设备生产",
        "industry_code": "C34",
        "industry_name": "通用设备制造业",
        "province": "江苏省",
        "city": "苏州市",
        "business_status": "存续",
        "registered_capital": Decimal("5000000"),
        "data_quality_score": Decimal("80"),
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def make_signal(
    id=1,
    signal_type="PROCUREMENT",
    tier="direct",
    strength=90,
    confidence=90,
    occurred_at=NOW,
    evidence=None,
):
    return SimpleNamespace(
        id=id,
        signal_type=signal_type,
        signal_tier=tier,
        signal_strength=Decimal(strength),
        confidence=Decimal(confidence),
        occurred_at=occurred_at,
        detected_at=NOW,
        evidence=evidence if evidence is not None else {"source_record_id": 10},
    )


def make_campaign(**overrides):
    base = {
        "id": 1,
        "campaign_name": "测试活动",
        "product_description": "销售机械制造与数控设备",
        "target_industries": [],
        "target_regions": [],
        "target_company_size": {},
        "customer_profile": {},
        "scoring_config": {},
    }
    base.update(overrides)
    return SimpleNamespace(**base)


class TestLevelBoundary:
    def test_integer_thresholds(self):
        assert matching.level_of(100) == "A"
        assert matching.level_of(85) == "A"
        assert matching.level_of(84) == "B"
        assert matching.level_of(70) == "B"
        assert matching.level_of(69) == "C"
        assert matching.level_of(50) == "C"
        assert matching.level_of(49) == "D"
        assert matching.level_of(0) == "D"


class TestNegativeFilter:
    def test_negative_status(self):
        for status in ("注销", "吊销", "清算", "停业", "吊销，未注销"):
            company = make_company(business_status=status)
            assert matching.filter_company(company, [make_signal()], make_campaign()) == (
                "negative_status"
            )

    def test_business_risk_signal(self):
        sig = make_signal(signal_type="BUSINESS_RISK")
        assert matching.filter_company(make_company(), [sig], make_campaign()) == "business_risk"

    def test_industry_mismatch(self):
        campaign = make_campaign(target_industries=["I65"])
        assert matching.filter_company(make_company(), [make_signal()], campaign) == (
            "industry_mismatch"
        )

    def test_unknown_industry_kept(self):
        campaign = make_campaign(target_industries=["C34"])
        company = make_company(industry_code=None)
        assert matching.filter_company(company, [make_signal()], campaign) is None

    def test_region_mismatch(self):
        campaign = make_campaign(target_regions=["广东省"])
        assert matching.filter_company(make_company(), [make_signal()], campaign) == (
            "region_mismatch"
        )

    def test_size_mismatch(self):
        campaign = make_campaign(target_company_size={"min_capital": 10_000_000})
        assert matching.filter_company(make_company(), [make_signal()], campaign) == (
            "size_mismatch"
        )

    def test_expired_procurement(self):
        sig = make_signal(evidence={"source_record_id": 10, "deadline_passed": True})
        assert matching.filter_company(make_company(), [sig], make_campaign()) == (
            "expired_procurement"
        )

    def test_expired_procurement_with_other_signal_kept(self):
        expired = make_signal(id=1, evidence={"deadline_passed": True})
        active = make_signal(id=2, signal_type="BIDDING", tier="indirect")
        assert matching.filter_company(make_company(), [expired, active], make_campaign()) is None

    def test_no_positive_signal(self):
        assert matching.filter_company(make_company(), [], make_campaign()) == "no_positive_signal"


class TestScoring:
    def test_full_match_score(self):
        campaign = make_campaign(target_industries=["C34"], target_regions=["江苏省"])
        sig = make_signal(strength=100, confidence=90)
        score = matching.score_company(make_company(), [sig], campaign, now=NOW)
        # F=40(行业)+20(地区)+20(2 关键词) I=100 R=100 Q=90+10
        assert score.fit == 80
        assert score.intent == 100
        assert score.freshness == 100
        assert score.quality == 100
        assert score.total == (35 * 80 + 35 * 100 + 15 * 100 + 15 * 100) // 100 == 93
        assert score.level == "A"
        assert "机械制造" in score.matched_keywords

    def test_tier_scaling(self):
        campaign = make_campaign()
        direct = matching.score_company(
            make_company(), [make_signal(strength=90)], campaign, now=NOW
        )
        indirect = matching.score_company(
            make_company(), [make_signal(tier="indirect", strength=80)], campaign, now=NOW
        )
        weak = matching.score_company(
            make_company(), [make_signal(tier="weak", strength=50)], campaign, now=NOW
        )
        assert direct.intent == 90
        assert indirect.intent == 60  # 80 * 3 // 4
        assert weak.intent == 20  # 50 * 2 // 5

    def test_freshness_buckets(self):
        campaign = make_campaign()
        cases = ((0, 100), (10, 80), (60, 60), (120, 40), (300, 20), (400, 5))
        for days, expected in cases:
            sig = make_signal(occurred_at=NOW - dt.timedelta(days=days))
            score = matching.score_company(make_company(), [sig], campaign, now=NOW)
            assert score.freshness == expected, f"days={days}"

    def test_freshness_unknown(self):
        sig = make_signal(occurred_at=None)
        sig.detected_at = None
        score = matching.score_company(make_company(), [sig], make_campaign(), now=NOW)
        assert score.freshness == 30

    def test_quality_traceable_bonus(self):
        traceable = make_signal(confidence=80, evidence={"source_record_id": 1})
        anonymous = make_signal(confidence=80, evidence={})
        campaign = make_campaign()
        assert matching.score_company(make_company(), [traceable], campaign, now=NOW).quality == 90
        assert matching.score_company(make_company(), [anonymous], campaign, now=NOW).quality == 80

    def test_weights_override(self):
        campaign = make_campaign(
            target_industries=["C34"],
            target_regions=["江苏省"],
            scoring_config={"weights": {"fit": 50, "intent": 50, "freshness": 0, "quality": 0}},
        )
        sig = make_signal(strength=100)
        score = matching.score_company(make_company(), [sig], campaign, now=NOW)
        assert score.total == (50 * 80 + 50 * 100) // 100 == 90

    def test_weights_invalid(self):
        with pytest.raises(ValueError):
            matching.resolve_weights(
                {"weights": {"fit": 50, "intent": 40, "freshness": 0, "quality": 0}}
            )
        with pytest.raises(ValueError):
            matching.resolve_weights({"weights": {"fit": 100}})
        with pytest.raises(ValueError):
            matching.resolve_weights(
                {"weights": {"fit": True, "intent": 50, "freshness": 25, "quality": 25}}
            )

    def test_explicit_keywords(self):
        campaign = make_campaign(customer_profile={"keywords": ["数控设备"]})
        score = matching.score_company(make_company(), [make_signal()], campaign, now=NOW)
        assert "数控设备" in score.matched_keywords
        assert score.fit >= 40  # 关键词命中至少 10 分 + 中性行业/地区分
