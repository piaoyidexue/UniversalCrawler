"""商业信号识别（规则先行）：事件/官网事实/经营状态 -> company_signal 草稿。

分层（方案约定）：
- direct：采购/招标公告（直接采购需求）、注销/处罚（负向直接证据）；
- indirect：招聘聚集、扩产/新项目、融资、新产品、中标/交易活动；
- weak：政策机会、一般动态。

每条信号带 strength/confidence（0~100）与 evidence（含 source_record_id、
来源 URL、原文片段、命中关键词、规则版本），dedup_key 保证同企业幂等。
"""

import datetime as dt
import hashlib
import re
from decimal import Decimal

from pydantic import BaseModel, Field

from crawler.intel.extraction import NoticeEvent, SiteFacts

RULE_VERSION = "intel-signals-v1"

# 官网新闻/动态关键词 -> (signal_type, tier, 基础强度)
_SITE_SIGNAL_RULES: tuple[tuple[str, str, int, tuple[str, ...]], ...] = (
    (
        "COMPANY_EXPANSION",
        "indirect",
        65,
        ("扩产", "扩建", "新基地", "新工厂", "投产", "新园区", "二期项目"),
    ),
    ("NEW_PROJECT", "indirect", 60, ("新项目", "签约", "立项", "开工建设")),
    ("FINANCING", "indirect", 70, ("融资", "轮融资", "获投", "战略投资")),
    ("NEW_PRODUCT", "indirect", 55, ("新产品", "新品发布", "正式发布", "新品上市")),
    (
        "TECHNOLOGY_UPGRADE",
        "indirect",
        55,
        ("技改", "智能化改造", "数字化转型", "技术改造", "智能工厂"),
    ),
    ("POLICY_OPPORTUNITY", "weak", 35, ("专精特新", "高新技术", "补贴", "政策扶持")),
)

# 招聘聚集阈值：岗位数达到该值才认定为增长信号（避免单岗位噪声）
RECRUITMENT_THRESHOLD = 5

_RISK_STATUS = ("注销", "吊销", "清算", "停业")
_RISK_TEXT_KEYWORDS = ("行政处罚", "失信被执行", "经营异常", "严重违法")

_DATE_PATTERN = re.compile(r"(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})")


class SignalDraft(BaseModel):
    """信号草稿（worker 落库为 company_signal；role 标识归属主体）。"""

    signal_type: str
    signal_tier: str
    signal_title: str
    signal_summary: str | None = None
    strength: Decimal
    confidence: Decimal
    occurred_at: dt.datetime | None = None
    dedup_key: str
    role: str = "subject"
    evidence: dict = Field(default_factory=dict)


def _dedup(signal_type: str, source_url: str | None, title: str, role: str) -> str:
    digest = hashlib.sha1(f"{source_url or ''}|{role}|{title}".encode()).hexdigest()[:24]
    return f"{signal_type}:{digest}"


def _deadline_passed(deadline: str | None, now: dt.datetime) -> bool | None:
    """截止时间是否已过（解析失败返回 None，匹配阶段据此过滤）。"""
    if not deadline:
        return None
    match = _DATE_PATTERN.search(deadline)
    if not match:
        return None
    try:
        date = dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None
    return date < now.date()


def _base_evidence(
    source_record_id: int | None, source_url: str | None, snippet: str | None, **extra
) -> dict:
    evidence = {
        "rule_version": RULE_VERSION,
        "source_record_id": source_record_id,
        "source_url": source_url,
        "snippet": (snippet or "")[:500] or None,
    }
    evidence.update({k: v for k, v in extra.items() if v is not None})
    return evidence


def event_signals(
    event: NoticeEvent,
    role: str,
    source_record_id: int | None,
    source_url: str | None,
    now: dt.datetime | None = None,
) -> list[SignalDraft]:
    """事件信号：按主体角色分层。

    - purchaser + 采购/招标 -> PROCUREMENT（direct，直接采购需求）；
    - supplier + 中标/合同 -> BIDDING（indirect，活跃经营证据）；
    - subject（ggzy 交易归属企业）-> BIDDING（indirect）。
    """
    now = now or dt.datetime.now(dt.UTC)
    drafts: list[SignalDraft] = []
    passed = _deadline_passed(event.deadline, now)
    evidence_extra = {
        "project_name": event.project_name,
        "budget_amount_yuan": str(event.budget_amount) if event.budget_amount else None,
        "bid_amount_yuan": str(event.bid_amount) if event.bid_amount else None,
        "deadline": event.deadline,
        "deadline_passed": passed,
        "region_text": event.region_text,
    }

    if role == "purchaser" and event.notice_type in ("采购", "招标"):
        strength = 80 + (10 if event.budget_amount else 0) + (5 if event.deadline else 0)
        drafts.append(
            SignalDraft(
                signal_type="PROCUREMENT",
                signal_tier="direct",
                signal_title=event.title[:512],
                signal_summary=f"采购/招标公告：{event.project_name or event.title}"[:1000],
                strength=Decimal(min(strength, 100)),
                confidence=Decimal(90),
                occurred_at=event.occurred_at,
                dedup_key=_dedup("PROCUREMENT", source_url, event.title, role),
                role=role,
                evidence=_base_evidence(
                    source_record_id, source_url, event.snippet, **evidence_extra
                ),
            )
        )
    elif role == "supplier" and event.notice_type in ("中标", "合同"):
        strength = 60 + (10 if event.bid_amount else 0)
        drafts.append(
            SignalDraft(
                signal_type="BIDDING",
                signal_tier="indirect",
                signal_title=event.title[:512],
                signal_summary=f"中标/合同公告：{event.project_name or event.title}"[:1000],
                strength=Decimal(min(strength, 100)),
                confidence=Decimal(85),
                occurred_at=event.occurred_at,
                dedup_key=_dedup("BIDDING", source_url, event.title, role),
                role=role,
                evidence=_base_evidence(
                    source_record_id, source_url, event.snippet, **evidence_extra
                ),
            )
        )
    elif role == "subject":
        strength = 55 + (10 if event.bid_amount else 0)
        drafts.append(
            SignalDraft(
                signal_type="BIDDING",
                signal_tier="indirect",
                signal_title=event.title[:512],
                signal_summary=f"公共资源交易活动：{event.project_name or event.title}"[:1000],
                strength=Decimal(min(strength, 100)),
                confidence=Decimal(80),
                occurred_at=event.occurred_at,
                dedup_key=_dedup("BIDDING", source_url, event.title, role),
                role=role,
                evidence=_base_evidence(
                    source_record_id, source_url, event.snippet, **evidence_extra
                ),
            )
        )
    return drafts


def site_signals(
    site: SiteFacts,
    source_record_id: int | None,
    source_url: str | None,
    now: dt.datetime | None = None,
) -> list[SignalDraft]:
    """官网信号：招聘聚集（indirect）+ 新闻关键词扫描（indirect/weak）。"""
    now = now or dt.datetime.now(dt.UTC)
    drafts: list[SignalDraft] = []

    job_count = len(site.job_titles)
    if site.page_category == "jobs" and job_count >= RECRUITMENT_THRESHOLD:
        strength = min(40 + job_count * 3, 85)
        drafts.append(
            SignalDraft(
                signal_type="RECRUITMENT_GROWTH",
                signal_tier="indirect",
                signal_title=f"官网招聘页岗位聚集（{job_count} 个岗位）",
                signal_summary="、".join(site.job_titles[:10])[:1000],
                strength=Decimal(strength),
                confidence=Decimal(75),
                occurred_at=now,
                dedup_key=_dedup("RECRUITMENT_GROWTH", source_url, "jobs", "site"),
                role="site",
                evidence=_base_evidence(
                    source_record_id,
                    source_url,
                    None,
                    job_count=job_count,
                    job_titles=site.job_titles[:20],
                ),
            )
        )

    corpus = " ".join(filter(None, [site.description, (site.text or "")[:5000]]))
    for signal_type, tier, base_strength, keywords in _SITE_SIGNAL_RULES:
        matched = [kw for kw in keywords if kw in corpus]
        if not matched:
            continue
        strength = min(base_strength + 5 * (len(matched) - 1), 90)
        drafts.append(
            SignalDraft(
                signal_type=signal_type,
                signal_tier=tier,
                signal_title=f"官网动态：{matched[0]}"[:512],
                signal_summary=(site.description or "")[:1000] or None,
                strength=Decimal(strength),
                confidence=Decimal(70),
                occurred_at=now,
                dedup_key=_dedup(signal_type, source_url, matched[0], "site"),
                role="site",
                evidence=_base_evidence(
                    source_record_id,
                    source_url,
                    corpus[:500],
                    matched_keywords=matched,
                    page_category=site.page_category,
                ),
            )
        )
    return drafts


def risk_signal(
    business_status: str | None,
    text: str | None,
    source_record_id: int | None,
    source_url: str | None,
    now: dt.datetime | None = None,
) -> SignalDraft | None:
    """负向信号：注销/吊销/清算（direct）或处罚/失信文本（direct）。"""
    now = now or dt.datetime.now(dt.UTC)
    status_hit = next((s for s in _RISK_STATUS if s in (business_status or "")), None)
    text_hits = [kw for kw in _RISK_TEXT_KEYWORDS if kw in (text or "")[:5000]]
    if not status_hit and not text_hits:
        return None
    if status_hit:
        title, strength, confidence = f"经营状态异常：{status_hit}", 95, 95
    else:
        title, strength, confidence = f"经营风险：{text_hits[0]}", 80, 75
    return SignalDraft(
        signal_type="BUSINESS_RISK",
        signal_tier="direct",
        signal_title=title[:512],
        signal_summary=business_status,
        strength=Decimal(strength),
        confidence=Decimal(confidence),
        occurred_at=now,
        dedup_key=_dedup("BUSINESS_RISK", source_url, title, "risk"),
        role="risk",
        evidence=_base_evidence(
            source_record_id,
            source_url,
            (text or "")[:500] or business_status,
            business_status=business_status,
            matched_keywords=text_hits or None,
        ),
    )
