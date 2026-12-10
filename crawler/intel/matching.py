"""获客活动匹配评分（规则先行，整数运算避免浮点边界误判）。

总分 S = 0.35F + 0.35I + 0.15R + 0.15Q（各分量 0~100 整数）：
- F 画像匹配：行业/地区/产品关键词命中；
- I 意向强度：正向社会信号按 tier 分层折算（direct 全量 / indirect 3/4 / weak 2/5）；
- R 时间衰减：最新信号距今天数分桶；
- Q 证据质量：信号置信度均值 + 来源记录完备加成。

等级 A>=85 / B>=70 / C>=50 / D（整数阈值比较）。权重可经
campaign.scoring_config["weights"] 覆盖（四项之和必须为 100）。
负向过滤：注销/吊销等异常状态、BUSINESS_RISK 信号、行业/地区/规模不符、
采购已截止且无其它正向证据的企业不产线索。
"""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from crawler.intel.profile import INDUSTRY_RULES

RULE_VERSION = "intel-match-v1"

# 默认权重（整数百分比，和为 100）
DEFAULT_WEIGHTS = {"fit": 35, "intent": 35, "freshness": 15, "quality": 15}

# 负向经营状态（命中即过滤）
NEGATIVE_STATUSES = ("注销", "吊销", "清算", "停业")

# 等级阈值（降序，整数比较）
_LEVEL_THRESHOLDS = (("A", 85), ("B", 70), ("C", 50))

# 时间衰减分桶：(天数上限, 分值)，超出最后一桶取 5
_FRESHNESS_BUCKETS = ((7, 100), (30, 80), (90, 60), (180, 40), (365, 20))
_FRESHNESS_FLOOR = 5
_FRESHNESS_UNKNOWN = 30

# tier 折算（整数分子/分母）：direct 全量、indirect 3/4、weak 2/5
_TIER_FACTOR = {"direct": (1, 1), "indirect": (3, 4), "weak": (2, 5)}


@dataclass
class LeadScore:
    """单企业评分结果（分量与总分均为 0~100 整数）。"""

    fit: int
    intent: int
    freshness: int
    quality: int
    total: int
    level: str
    matched_keywords: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    signal_ids: list[int] = field(default_factory=list)


def level_of(total: int) -> str:
    """总分 -> 等级（整数阈值，边界值归入更高等级）。"""
    for level, threshold in _LEVEL_THRESHOLDS:
        if total >= threshold:
            return level
    return "D"


def resolve_weights(scoring_config: dict | None) -> dict[str, int]:
    """解析权重覆盖配置：缺省用默认；非法配置抛 ValueError（活动侧应修正）。"""
    raw = (scoring_config or {}).get("weights")
    if not raw:
        return dict(DEFAULT_WEIGHTS)
    if set(raw) != set(DEFAULT_WEIGHTS):
        raise ValueError("scoring_config.weights must contain fit/intent/freshness/quality")
    weights: dict[str, int] = {}
    for key, value in raw.items():
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100:
            raise ValueError(f"invalid weight for {key}: {value!r}")
        weights[key] = value
    if sum(weights.values()) != 100:
        raise ValueError("scoring_config.weights must sum to 100")
    return weights


def campaign_keywords(campaign) -> list[str]:
    """活动关键词：显式 customer_profile.keywords + 产品描述命中的行业词典词。"""
    profile = campaign.customer_profile or {}
    explicit = [str(k).strip() for k in profile.get("keywords") or [] if str(k).strip()]
    corpus = " ".join(filter(None, [campaign.product_description, profile.get("description")]))
    hits = [kw for _code, _name, kws in INDUSTRY_RULES for kw in kws if kw in corpus]
    seen: set[str] = set()
    keywords: list[str] = []
    for kw in [*explicit, *hits]:
        if kw not in seen:
            seen.add(kw)
            keywords.append(kw)
    return keywords


def positive_signals(signal_rows: list) -> list:
    """正向信号：剔除 BUSINESS_RISK 与采购已截止（deadline_passed=True）的信号。"""
    result = []
    for sig in signal_rows:
        if sig.signal_type == "BUSINESS_RISK":
            continue
        evidence = sig.evidence or {}
        if evidence.get("deadline_passed") is True:
            continue
        result.append(sig)
    return result


def filter_company(company, signal_rows: list, campaign) -> str | None:
    """负向过滤：返回过滤原因（None 表示可参评）。"""
    status = company.business_status or ""
    if any(s in status for s in NEGATIVE_STATUSES):
        return "negative_status"
    if any(sig.signal_type == "BUSINESS_RISK" for sig in signal_rows):
        return "business_risk"

    industries = campaign.target_industries or []
    if industries and company.industry_code and company.industry_code not in industries:
        return "industry_mismatch"
    regions = campaign.target_regions or []
    if regions and company.province and company.province not in regions:
        return "region_mismatch"

    size = campaign.target_company_size or {}
    capital = company.registered_capital
    if capital is not None:
        min_capital = size.get("min_capital")
        max_capital = size.get("max_capital")
        if min_capital is not None and capital < Decimal(str(min_capital)):
            return "size_mismatch"
        if max_capital is not None and capital > Decimal(str(max_capital)):
            return "size_mismatch"

    if not positive_signals(signal_rows):
        expired = any((sig.evidence or {}).get("deadline_passed") is True for sig in signal_rows)
        return "expired_procurement" if expired else "no_positive_signal"
    return None


def _fit_score(
    company, campaign, keywords: list[str], product_names: list[str]
) -> tuple[int, list[str]]:
    """F 画像匹配（0~100）：行业 40 + 地区 20 + 关键词 40（未设维度取中性分）。"""
    reasons: list[str] = []
    industries = campaign.target_industries or []
    if not industries:
        industry_part = 20
    elif company.industry_code in industries:
        industry_part = 40
        reasons.append(f"行业命中 {company.industry_code}")
    elif company.industry_code is None:
        industry_part = 10
    else:
        industry_part = 0

    regions = campaign.target_regions or []
    if not regions:
        region_part = 10
    elif company.province in regions or company.city in regions:
        region_part = 20
        reasons.append(f"地区命中 {company.province or company.city}")
    elif company.province is None:
        region_part = 5
    else:
        region_part = 0

    corpus = " ".join(
        filter(
            None,
            [company.business_scope, company.industry_name, company.company_name, *product_names],
        )
    )
    matched = [kw for kw in keywords if kw in corpus]
    if not keywords:
        keyword_part = 20
    else:
        keyword_part = min(40, 10 * len(matched))
        if matched:
            reasons.append("关键词命中 " + "、".join(matched[:5]))
    return industry_part + region_part + keyword_part, matched


def _intent_score(positives: list) -> int:
    """I 意向强度：正向信号 tier 折算后的最大强度（整数）。"""
    best = 0
    for sig in positives:
        strength = int(sig.signal_strength or 0)
        num, den = _TIER_FACTOR.get(sig.signal_tier, (2, 5))
        best = max(best, strength * num // den)
    return min(best, 100)


def _freshness_score(positives: list, now: dt.datetime) -> int:
    """R 时间衰减：最新正向信号距今天数分桶（无时间取中性 30）。"""
    newest: dt.datetime | None = None
    for sig in positives:
        ts = sig.occurred_at or sig.detected_at
        if ts is not None and (newest is None or ts > newest):
            newest = ts
    if newest is None:
        return _FRESHNESS_UNKNOWN
    days = max(0, (now - newest).days)
    for limit, score in _FRESHNESS_BUCKETS:
        if days <= limit:
            return score
    return _FRESHNESS_FLOOR


def _quality_score(positives: list) -> int:
    """Q 证据质量：置信度均值 + 全部信号可溯源（source_record_id）加成 10。"""
    if not positives:
        return 0
    confidences = [int(sig.confidence or 0) for sig in positives]
    base = sum(confidences) // len(confidences)
    traceable = all((sig.evidence or {}).get("source_record_id") for sig in positives)
    return min(100, base + (10 if traceable else 0))


def score_company(
    company,
    signal_rows: list,
    campaign,
    product_names: list[str] | None = None,
    now: dt.datetime | None = None,
) -> LeadScore:
    """对已通过负向过滤的企业评分（调用方先执行 filter_company）。"""
    now = now or dt.datetime.now(dt.UTC)
    weights = resolve_weights(campaign.scoring_config)
    keywords = campaign_keywords(campaign)
    positives = positive_signals(signal_rows)

    fit, matched = _fit_score(company, campaign, keywords, product_names or [])
    intent = _intent_score(positives)
    freshness = _freshness_score(positives, now)
    quality = _quality_score(positives)

    parts = {"fit": fit, "intent": intent, "freshness": freshness, "quality": quality}
    total = sum(weights[key] * parts[key] for key in weights) // 100
    reasons = [f"意向强度 {intent}（{len(positives)} 条正向信号）"]
    if freshness >= 80:
        reasons.append("信号新鲜（30 天内）")
    return LeadScore(
        fit=fit,
        intent=intent,
        freshness=freshness,
        quality=quality,
        total=min(total, 100),
        level=level_of(min(total, 100)),
        matched_keywords=matched,
        reasons=reasons,
        signal_ids=[sig.id for sig in positives],
    )
