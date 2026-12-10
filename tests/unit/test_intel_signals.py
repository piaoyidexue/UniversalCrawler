"""intel.signals 单元测试：分层/强度/负向/去重键/截止判定。"""

import datetime as dt
from decimal import Decimal

from crawler.intel.extraction import NoticeEvent, SiteFacts
from crawler.intel.signals import event_signals, risk_signal, site_signals

NOW = dt.datetime(2026, 12, 10, tzinfo=dt.UTC)
URL = "http://www.ccgp.gov.cn/cggg/dfgg/gkzb/202612/t1.htm"


def _event(**overrides) -> NoticeEvent:
    base = {
        "notice_type": "招标",
        "title": "某医院医疗设备采购公开招标公告",
        "project_name": "医疗设备采购项目",
        "purchaser": "某市人民医院",
        "budget_amount": Decimal("1500000"),
        "deadline": "2026年12月20日",
        "occurred_at": dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
    }
    base.update(overrides)
    return NoticeEvent(**base)


def test_purchaser_procurement_direct():
    drafts = event_signals(_event(), "purchaser", 11, URL, NOW)
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.signal_type == "PROCUREMENT"
    assert draft.signal_tier == "direct"
    # 80 基础 + 10 预算 + 5 截止
    assert draft.strength == Decimal(95)
    assert draft.evidence["source_record_id"] == 11
    assert draft.evidence["deadline_passed"] is False
    assert draft.evidence["rule_version"]


def test_supplier_award_indirect():
    event = _event(notice_type="中标", supplier="某医疗器械有限公司", bid_amount=Decimal("1400000"))
    drafts = event_signals(event, "supplier", 12, URL, NOW)
    assert len(drafts) == 1
    assert drafts[0].signal_type == "BIDDING"
    assert drafts[0].signal_tier == "indirect"
    assert drafts[0].strength == Decimal(70)


def test_subject_transaction_indirect():
    event = _event(notice_type="交易", subject_credit_code="91210100MA0YL664X1")
    drafts = event_signals(event, "subject", 13, URL, NOW)
    assert len(drafts) == 1
    assert drafts[0].signal_type == "BIDDING"
    assert drafts[0].signal_tier == "indirect"


def test_role_mismatch_no_signal():
    # 采购公告对供应商不构成直接需求信号
    assert event_signals(_event(), "supplier", 11, URL, NOW) == []
    # 中标公告对采购人不构成采购需求信号
    assert event_signals(_event(notice_type="中标"), "purchaser", 11, URL, NOW) == []


def test_deadline_passed_flag():
    event = _event(deadline="2026年11月01日")
    drafts = event_signals(event, "purchaser", 11, URL, NOW)
    assert drafts[0].evidence["deadline_passed"] is True


def test_dedup_key_stable_and_role_scoped():
    a = event_signals(_event(), "purchaser", 11, URL, NOW)[0]
    b = event_signals(_event(), "purchaser", 99, URL, NOW)[0]
    assert a.dedup_key == b.dedup_key  # 与 record_id 无关，同事件幂等
    assert a.dedup_key.startswith("PROCUREMENT:")


def test_site_recruitment_threshold():
    few = SiteFacts(page_category="jobs", job_titles=["岗位A", "岗位B"])
    assert site_signals(few, 21, "https://x.com/jobs", NOW) == []
    many = SiteFacts(page_category="jobs", job_titles=[f"岗位{i}" for i in range(10)])
    drafts = site_signals(many, 21, "https://x.com/jobs", NOW)
    recruitment = [d for d in drafts if d.signal_type == "RECRUITMENT_GROWTH"]
    assert len(recruitment) == 1
    assert recruitment[0].signal_tier == "indirect"
    assert recruitment[0].strength == Decimal(70)  # 40 + 10*3
    assert recruitment[0].evidence["job_count"] == 10


def test_site_news_keyword_signals():
    site = SiteFacts(
        page_category="news",
        description="公司新基地正式投产，并完成 A 轮融资",
        text="公司新基地正式投产，并完成 A 轮融资，发布新产品。",
    )
    drafts = site_signals(site, 22, "https://x.com/news/1", NOW)
    types = {d.signal_type for d in drafts}
    assert {"COMPANY_EXPANSION", "FINANCING", "NEW_PRODUCT"} <= types
    expansion = next(d for d in drafts if d.signal_type == "COMPANY_EXPANSION")
    assert "投产" in expansion.evidence["matched_keywords"]


def test_policy_opportunity_weak():
    site = SiteFacts(page_category="news", text="公司获评专精特新小巨人企业")
    drafts = site_signals(site, 23, "https://x.com/news/2", NOW)
    policy = [d for d in drafts if d.signal_type == "POLICY_OPPORTUNITY"]
    assert len(policy) == 1
    assert policy[0].signal_tier == "weak"


def test_risk_signal_status():
    draft = risk_signal("注销", None, 31, URL, NOW)
    assert draft is not None
    assert draft.signal_type == "BUSINESS_RISK"
    assert draft.signal_tier == "direct"
    assert draft.strength == Decimal(95)


def test_risk_signal_text():
    draft = risk_signal("存续", "该公司被列入失信被执行人名单", 32, URL, NOW)
    assert draft is not None
    assert draft.strength == Decimal(80)


def test_no_risk_for_healthy_company():
    assert risk_signal("存续", "正常经营", 33, URL, NOW) is None
