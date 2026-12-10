"""线索报告生成（模板化，事实/推断严格分区）。

ai_analysis JSONB 结构：
- facts：企业画像客观字段（只陈述采集到的事实，不含推断）；
- inference：评分结论/命中关键词/跟进建议（全部标注为推断）；
- evidence_chain：可追溯证据列表（signal_id + 来源 URL + 原文片段）；
- signal_summary：信号类型计数摘要；rule_version/generated_at 供离线重处理。

LLM 启用后仅替换 inference.summary 生成段（同一结构，事实区不受影响）。
"""

import datetime as dt

RULE_VERSION = "intel-report-v1"

# 跟进建议模板（按证据层级）
_SUGGESTION_DIRECT = (
    "存在直接采购/招标证据，建议 3 个工作日内联系采购负责人，"
    "核对公告截止时间与预算区间，准备对应产品资质材料。"
)
_SUGGESTION_INDIRECT = (
    "存在扩张/招聘/中标等间接需求证据，建议 1~2 周内以行业方案切入，"
    "先确认对方当前供应商与采购窗口。"
)
_SUGGESTION_WEAK = "仅有弱信号（政策/一般动态），建议纳入培育名单，持续订阅信号更新后再跟进。"


def _iso(value: dt.datetime | dt.date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _facts(company) -> dict:
    """事实区：仅客观画像字段（缺失置 None，不臆造）。"""
    return {
        "company_name": company.company_name,
        "credit_code": company.credit_code,
        "industry_code": company.industry_code,
        "industry_name": company.industry_name,
        "province": company.province,
        "city": company.city,
        "district": company.district,
        "registered_capital_yuan": (
            str(company.registered_capital) if company.registered_capital is not None else None
        ),
        "establish_date": _iso(company.establish_date),
        "business_status": company.business_status,
        "business_scope": (company.business_scope or "")[:1000] or None,
        "official_website": company.official_website,
        "data_quality_score": (
            str(company.data_quality_score) if company.data_quality_score is not None else None
        ),
    }


def _evidence_chain(signal_rows: list, limit: int = 10) -> list[dict]:
    """证据链：每条推荐必须可追溯（来源 URL + 原文片段 + 置信度）。"""
    chain = []
    for sig in signal_rows[:limit]:
        evidence = sig.evidence or {}
        chain.append(
            {
                "signal_id": sig.id,
                "signal_type": sig.signal_type,
                "signal_tier": sig.signal_tier,
                "title": sig.signal_title,
                "summary": sig.signal_summary,
                "source_url": evidence.get("source_url"),
                "source_record_id": evidence.get("source_record_id"),
                "snippet": evidence.get("snippet"),
                "published_at": _iso(sig.occurred_at),
                "confidence": str(sig.confidence) if sig.confidence is not None else None,
            }
        )
    return chain


def _suggestions(signal_rows: list) -> list[str]:
    tiers = {sig.signal_tier for sig in signal_rows}
    suggestions = []
    if "direct" in tiers:
        suggestions.append(_SUGGESTION_DIRECT)
    if "indirect" in tiers:
        suggestions.append(_SUGGESTION_INDIRECT)
    if "weak" in tiers:
        suggestions.append(_SUGGESTION_WEAK)
    return suggestions or ["暂无有效信号证据，建议先补充企业公开信息采集。"]


def build_report(
    company, score, signal_rows: list, campaign, now: dt.datetime | None = None
) -> dict:
    """生成线索报告（ai_analysis JSONB）：事实/推断分区 + 证据链。"""
    now = now or dt.datetime.now(dt.UTC)
    positives = [sig for sig in signal_rows if sig.signal_type != "BUSINESS_RISK"]
    summary_counts: dict[str, int] = {}
    for sig in positives:
        summary_counts[sig.signal_type] = summary_counts.get(sig.signal_type, 0) + 1

    summary = (
        f"{company.company_name} 综合评分 {score.total}（{score.level} 级）："
        f"画像匹配 {score.fit} / 意向强度 {score.intent} / "
        f"时效 {score.freshness} / 证据质量 {score.quality}。"
    )
    return {
        "rule_version": RULE_VERSION,
        "generated_at": now.isoformat(),
        "campaign": {"id": campaign.id, "name": campaign.campaign_name},
        "facts": _facts(company),
        "inference": {
            "summary": summary,
            "total_score": score.total,
            "lead_level": score.level,
            "scores": {
                "fit": score.fit,
                "intent": score.intent,
                "freshness": score.freshness,
                "quality": score.quality,
            },
            "matched_keywords": score.matched_keywords,
            "reasons": score.reasons,
            "suggestions": _suggestions(positives),
        },
        "evidence_chain": _evidence_chain(positives),
        "signal_summary": summary_counts,
    }


async def polish_report(llm, report: dict) -> dict:
    """LLM 启用后替换推断区摘要（失败/未启用保持规则模板，事实区不动）。"""
    if not getattr(llm, "enabled", False):
        return report
    inference = report.get("inference") or {}
    facts = report.get("facts") or {}
    text = await llm.generate_text(
        system=(
            "你是 B2B 销售线索分析师。基于给定的企业事实与评分写一段 120 字以内的中文跟进摘要。"
            "只依据给定事实，不得编造；区分事实与推断。"
        ),
        user=(
            f"企业事实：{facts}\n评分与命中：{inference.get('scores')} "
            f"{inference.get('matched_keywords')}\n信号摘要：{report.get('signal_summary')}"
        ),
    )
    if text:
        report["inference"]["summary"] = text.strip()[:1000]
        report["inference"]["generated_by"] = "llm"
    return report
