"""自然语言找客户（NLQ）-> 结构化获客活动草稿（规则先行，LLM 可插拔）。

规则版解析维度：
- 地区：省份别名词典（含直辖市/自治区）；
- 行业：profile.INDUSTRY_RULES 关键词命中 -> 国标门类代码；
- 规模：大中小微注册资本分档 + "注册资本 N 万以上/以下" 正则；
- 信号：采购/招标/中标/招聘/扩产/融资等关键词 -> signal_type；
- 产品描述："销售/提供/推广/生产 X" 句式捕获，缺省取全文。

输出 campaign 草稿（与 lead_campaign 字段对齐），confidence 按命中维度数估算。
LLM 启用后经同一 Protocol 切换（extract_json 同 Schema），失败回退规则。
"""

import re

from crawler.intel.profile import INDUSTRY_RULES

RULE_VERSION = "intel-nlq-v1"

# 省份别名（长词优先，避免"黑龙江"被"江"类短词误截）
_PROVINCE_ALIASES: dict[str, str] = {
    "黑龙江": "黑龙江省",
    "内蒙古": "内蒙古自治区",
    "广西": "广西壮族自治区",
    "西藏": "西藏自治区",
    "宁夏": "宁夏回族自治区",
    "新疆": "新疆维吾尔自治区",
    "北京": "北京市",
    "天津": "天津市",
    "上海": "上海市",
    "重庆": "重庆市",
    "河北": "河北省",
    "山西": "山西省",
    "辽宁": "辽宁省",
    "吉林": "吉林省",
    "江苏": "江苏省",
    "浙江": "浙江省",
    "安徽": "安徽省",
    "福建": "福建省",
    "江西": "江西省",
    "山东": "山东省",
    "河南": "河南省",
    "湖北": "湖北省",
    "湖南": "湖南省",
    "广东": "广东省",
    "海南": "海南省",
    "四川": "四川省",
    "贵州": "贵州省",
    "云南": "云南省",
    "陕西": "陕西省",
    "甘肃": "甘肃省",
    "青海": "青海省",
}

# 信号关键词 -> signal_type（长词优先匹配）
_SIGNAL_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("数字化转型", "TECHNOLOGY_UPGRADE"),
    ("智能化改造", "TECHNOLOGY_UPGRADE"),
    ("新产品", "NEW_PRODUCT"),
    ("新品发布", "NEW_PRODUCT"),
    ("新项目", "NEW_PROJECT"),
    ("新工厂", "COMPANY_EXPANSION"),
    ("新基地", "COMPANY_EXPANSION"),
    ("采购", "PROCUREMENT"),
    ("招标", "PROCUREMENT"),
    ("中标", "BIDDING"),
    ("招聘", "RECRUITMENT_GROWTH"),
    ("扩产", "COMPANY_EXPANSION"),
    ("扩建", "COMPANY_EXPANSION"),
    ("融资", "FINANCING"),
    ("技改", "TECHNOLOGY_UPGRADE"),
)

# 规模分档（注册资本，单位元）
_SIZE_TIERS: tuple[tuple[str, int | None, int | None], ...] = (
    ("微型", None, 1_000_000),
    ("小型", None, 10_000_000),
    ("中型", None, 50_000_000),
    ("大型", 50_000_000, None),
)

_CAPITAL_PATTERN = re.compile(r"注册资本\s*(\d+(?:\.\d+)?)\s*万\s*(以上|以下|起)?")
_PRODUCT_PATTERN = re.compile(r"(?:销售|售卖|卖|提供|推广|生产|主营)([^，。；,;！!？?\s]{2,40})")  # noqa: RUF001


def _parse_regions(text: str) -> list[str]:
    regions: list[str] = []
    for alias, full in _PROVINCE_ALIASES.items():
        if alias in text and full not in regions:
            regions.append(full)
    return regions


def _parse_industries(text: str) -> tuple[list[str], list[str]]:
    """行业代码 + 命中的行业关键词（去重保序）。"""
    codes: list[str] = []
    keywords: list[str] = []
    for code, _name, kws in INDUSTRY_RULES:
        hit = [kw for kw in kws if kw in text]
        if hit:
            if code not in codes:
                codes.append(code)
            for kw in hit:
                if kw not in keywords:
                    keywords.append(kw)
    return codes, keywords


def _parse_size(text: str) -> dict:
    size: dict = {}
    match = _CAPITAL_PATTERN.search(text)
    if match:
        capital = int(float(match.group(1)) * 10_000)
        direction = match.group(2)
        if direction == "以下":
            size["max_capital"] = capital
        else:
            size["min_capital"] = capital
        return size
    for tier, min_capital, max_capital in _SIZE_TIERS:
        if tier + "企业" in text or tier + "公司" in text or tier + "规模" in text:
            if min_capital is not None:
                size["min_capital"] = min_capital
            if max_capital is not None:
                size["max_capital"] = max_capital
            break
    return size


def _parse_signals(text: str) -> list[str]:
    types: list[str] = []
    for kw, signal_type in _SIGNAL_KEYWORDS:
        if kw in text and signal_type not in types:
            types.append(signal_type)
    return types


def parse_nlq(text: str) -> dict:
    """规则解析 NLQ 文本 -> campaign 草稿（未命中任何维度时 unparsed=True）。"""
    text = (text or "").strip()
    regions = _parse_regions(text)
    industries, keywords = _parse_industries(text)
    size = _parse_size(text)
    signal_types = _parse_signals(text)

    product_match = _PRODUCT_PATTERN.search(text)
    product_description = product_match.group(1) if product_match else text[:200]

    dimensions = sum(1 for part in (regions, industries, size, signal_types, product_match) if part)
    confidence = min(100, dimensions * 20)
    return {
        "campaign_name": f"AI 找客户：{product_description[:30]}",
        "product_description": product_description,
        "target_industries": industries,
        "target_regions": regions,
        "target_company_size": size,
        "customer_profile": {"keywords": keywords},
        "signal_types": signal_types,
        "parsed_by": RULE_VERSION,
        "confidence": confidence,
        "unparsed": dimensions == 0,
    }


async def parse_nlq_with_llm(llm, text: str) -> dict:
    """LLM 启用后走结构化抽取（同一输出 Schema），失败/未启用回退规则解析。"""
    fallback = parse_nlq(text)
    if not getattr(llm, "enabled", False):
        return fallback
    data = await llm.extract_json(
        system=(
            "你是 B2B 获客需求解析器。把用户的自然语言找客户诉求解析为 JSON："
            "product_description(字符串)、target_industries(行业代码数组)、"
            "target_regions(省份全名数组)、"
            "target_company_size(对象,可含 min_capital/max_capital,单位元)、"
            "signal_types(数组,取值 PROCUREMENT/BIDDING/RECRUITMENT_GROWTH/COMPANY_EXPANSION/"
            "FINANCING/NEW_PRODUCT/NEW_PROJECT/TECHNOLOGY_UPGRADE)、confidence(0~100 整数)。"
            "无法确定的字段给空值，不得编造。"
        ),
        user=text,
        schema_hint="campaign_draft",
    )
    if not isinstance(data, dict) or not data.get("product_description"):
        return fallback
    draft = {**fallback, **data}
    draft["parsed_by"] = "llm"
    draft["unparsed"] = False
    return draft
