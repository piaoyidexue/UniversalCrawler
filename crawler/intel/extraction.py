"""情报抽取：crawl_page_content 结构化结果 -> 企业/事件/官网事实（Pydantic 校验）。

规则先行（RULE_VERSION 随规则演进递增）；所有输出保留原文片段与来源 URL，
供证据链追溯。LLM 启用后经 `llm_enrich_site` 以同一 Schema 增强官网抽取，
失败自动回退规则结果（调用点只依赖 LlmClient Protocol）。

输入为 parse_worker 落库的解析结果（page_type/title/description/content/
metadata/publish_time），本模块完全离线、不访问网络与 DB。
"""

import datetime as dt
import hashlib
import json
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlsplit

from pydantic import BaseModel, Field

from crawler.intel.constants import SOURCE_CCGP, SOURCE_GGZY
from crawler.intel.entity import is_valid_credit_code, looks_like_org

if TYPE_CHECKING:
    from crawler.intel.llm import LlmClient

logger = logging.getLogger(__name__)

RULE_VERSION = "intel-extract-v1"
# 官网来源注册码（crawl_source 可按域名细分登记，v1 统一归并）
SOURCE_WEBSITE = "company_site"

_SNIPPET_LEN = 500


class CompanyFacts(BaseModel):
    """企业主体事实（名称必填，其余字段提取失败置 None，不臆造）。"""

    company_name: str
    credit_code: str | None = None
    external_id: str | None = None
    company_type: str | None = None
    registered_address: str | None = None
    region_text: str | None = None
    registered_capital: Decimal | None = None  # 单位：元
    establish_date: dt.date | None = None
    business_status: str | None = None
    business_scope: str | None = None
    official_website: str | None = None
    snippet: str | None = None
    raw: dict = Field(default_factory=dict)


class NoticeEvent(BaseModel):
    """采购/招标/交易事件（金额统一换算为元）。"""

    notice_type: str  # 采购|招标|中标|合同|交易|其他
    title: str
    project_name: str | None = None
    purchaser: str | None = None
    supplier: str | None = None
    subject_credit_code: str | None = None  # ggzy bid_list 归属企业
    budget_amount: Decimal | None = None
    bid_amount: Decimal | None = None
    deadline: str | None = None
    region_text: str | None = None
    occurred_at: dt.datetime | None = None
    source_url: str | None = None
    external_id: str | None = None
    snippet: str | None = None
    raw: dict = Field(default_factory=dict)


class SiteFacts(BaseModel):
    """官网页面事实（分类/业务描述/产品/岗位/官方联系渠道）。"""

    page_category: str = "other"
    description: str | None = None
    products: list[str] = Field(default_factory=list)
    job_titles: list[str] = Field(default_factory=list)
    contact: dict = Field(default_factory=dict)
    text: str | None = None
    company_name_hint: str | None = None


class ExtractedPage(BaseModel):
    """单页抽取结果：企业主体 + 事件 + 官网事实。"""

    rule_version: str = RULE_VERSION
    source_code: str
    content_type: str
    companies: list[CompanyFacts] = Field(default_factory=list)
    events: list[NoticeEvent] = Field(default_factory=list)
    site: SiteFacts | None = None


# ---- 通用工具 ----


def _to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value).replace(",", "").replace("，", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _amount_yuan(value, unit: str | None, default_wan: bool = False) -> Decimal | None:
    """金额换算为元：单位含"万"乘 10000；ggzy 缺省单位按万元惯例。"""
    amount = _to_decimal(value)
    if amount is None:
        return None
    if (unit and "万" in unit) or (not unit and default_wan):
        amount *= 10000
    return amount


def _parse_date(value) -> dt.date | None:
    if not value:
        return None
    match = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", str(value))
    if not match:
        return None
    try:
        return dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _parse_datetime(value) -> dt.datetime | None:
    """日期/日期时间字符串 -> aware UTC datetime（timestamptz 列要求）。"""
    date = _parse_date(value)
    if date is None:
        return None
    return dt.datetime(date.year, date.month, date.day, tzinfo=dt.UTC)


def _strip_tags(text: str) -> str:
    text = re.sub(r"</(p|div|li|tr|td|h[1-6])>", " ", text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _loads(content: str | None):
    if not content:
        return None
    try:
        return json.loads(content)
    except (ValueError, TypeError):
        return None


def _hash_id(*parts: str) -> str:
    return hashlib.sha256("|".join(p or "" for p in parts).encode()).hexdigest()[:32]


def _clean_org(value) -> str | None:
    """机构名清洗：去空白/系动词前缀（"受让人为XX公司"）；非机构名置 None。"""
    if not value:
        return None
    name = re.sub(r"\s+", "", str(value)).strip("：:，,。;；")
    name = re.sub(r"^[为是系]+", "", name)
    return name[:80] if looks_like_org(name) else None


# ---- ggzy 数据服务 ----

_GGZY_NOTICE_RULES = (
    ("中标", ("中标", "成交", "结果公示", "结果公告")),
    ("合同", ("合同",)),
    ("招标", ("招标", "采购", "询价", "竞争性")),
)
# bid_show 公告全文中的交易主体标签
_GGZY_PURCHASER_PATTERN = re.compile(
    r"(?:采购人|招标人|出让人|转让方)[：:\s]*([^\s，,。;；：:]{4,80})"
)
_GGZY_SUPPLIER_PATTERN = re.compile(
    r"(?:中标人|中标供应商|受让人|竞得人|供应商|成交供应商)[：:\s]*([^\s，,。;；：:]{4,80})"
)


def _ggzy_notice_type(title: str) -> str:
    for notice_type, keywords in _GGZY_NOTICE_RULES:
        if any(kw in title for kw in keywords):
            return notice_type
    return "交易"


def _ggzy_company(record: dict) -> CompanyFacts | None:
    entname = str(record.get("entname") or "").strip()
    if not entname:
        return None
    uniscid = str(record.get("uniscid") or "").strip().upper() or None
    dom = record.get("dom") or None
    # ggzy regcap 单位为万元（regcapcurcn 仅标识币种），换算为元
    capital = _amount_yuan(record.get("regcap"), "万元")
    return CompanyFacts(
        company_name=entname[:255],
        credit_code=uniscid if is_valid_credit_code(uniscid) else None,
        external_id=uniscid or _hash_id(entname),
        company_type=record.get("enttypecn") or None,
        registered_address=dom,
        region_text=dom,
        registered_capital=capital,
        establish_date=_parse_date(record.get("estdate")),
        business_status=record.get("regstatecn") or None,
        business_scope=record.get("opscope") or None,
        snippet=json.dumps(record, ensure_ascii=False)[:_SNIPPET_LEN],
        raw=record,
    )


def _ggzy_bid_event(record: dict, url: str, subject_code: str | None) -> NoticeEvent | None:
    title = _strip_tags(str(record.get("title") or record.get("projectName") or ""))
    if not title:
        return None
    rid = str(record.get("id") or "").strip()
    content_text = _strip_tags(str(record.get("content") or ""))
    purchaser = _clean_org(record.get("tenderOrgName"))
    supplier = _clean_org(record.get("bidOrgName"))
    if content_text:
        if purchaser is None:
            match = _GGZY_PURCHASER_PATTERN.search(content_text)
            purchaser = _clean_org(match.group(1)) if match else None
        if supplier is None:
            match = _GGZY_SUPPLIER_PATTERN.search(content_text)
            supplier = _clean_org(match.group(1)) if match else None
    query_id = dict(parse_qsl(urlsplit(url).query)).get("id", "")
    return NoticeEvent(
        notice_type=_ggzy_notice_type(title),
        title=title[:500],
        project_name=_strip_tags(str(record.get("projectName") or ""))[:500] or None,
        purchaser=purchaser,
        supplier=supplier,
        subject_credit_code=subject_code if is_valid_credit_code(subject_code) else None,
        budget_amount=_amount_yuan(record.get("budgetPrice"), record.get("budgetPriceUnit"), True),
        bid_amount=_amount_yuan(record.get("bidPrice"), record.get("bidPriceUnit"), True),
        region_text=record.get("areaCode") or None,
        occurred_at=_parse_datetime(record.get("addTime") or record.get("createTime")),
        source_url=url,
        external_id=f"bid:{rid or query_id or _hash_id(url, title)}",
        snippet=(content_text or title)[:_SNIPPET_LEN],
        raw={k: v for k, v in record.items() if k != "content"},
    )


def _extract_ggzy(endpoint: str, data, metadata: dict, url: str) -> ExtractedPage | None:
    if endpoint == "search":
        # 解析器 content 为记录数组；兼容完整 result 信封（records 键）
        records = data if isinstance(data, list) else None
        if records is None and isinstance(data, dict):
            records = data.get("records")
        if not isinstance(records, list):
            return None
        companies = [facts for r in records if isinstance(r, dict) and (facts := _ggzy_company(r))]
        return ExtractedPage(
            source_code=SOURCE_GGZY, content_type="ggzy_search", companies=companies
        )
    if endpoint == "show" and isinstance(data, dict):
        facts = _ggzy_company(data)
        if facts is None:
            return None
        return ExtractedPage(source_code=SOURCE_GGZY, content_type="ggzy_show", companies=[facts])
    if endpoint == "bid_list":
        records = data if isinstance(data, list) else None
        if records is None and isinstance(data, dict):
            inner = data.get("data")
            records = inner.get("records") if isinstance(inner, dict) else None
        if not isinstance(records, list):
            return None
        subject = str(metadata.get("uniscid") or "").strip().upper() or None
        events = [
            event
            for r in records
            if isinstance(r, dict) and (event := _ggzy_bid_event(r, url, subject))
        ]
        return ExtractedPage(source_code=SOURCE_GGZY, content_type="ggzy_bid", events=events)
    if endpoint == "bid_show" and isinstance(data, dict):
        event = _ggzy_bid_event(data, url, None)
        if event is None:
            return None
        return ExtractedPage(source_code=SOURCE_GGZY, content_type="ggzy_bid", events=[event])
    # searchDateTypeCount / no_data / 未知端点：无实体可抽取
    return None


# ---- ccgp 公告 ----


def _extract_ccgp_notice(
    title: str | None, metadata: dict, url: str, publish_time: str | None
) -> ExtractedPage:
    meta = metadata or {}
    companies: list[CompanyFacts] = []
    for role in ("purchaser", "supplier"):
        name = _clean_org(meta.get(role))
        if name:
            companies.append(
                CompanyFacts(
                    company_name=name,
                    region_text=meta.get("region"),
                    external_id=_hash_id(url, role, name),
                    snippet=f"{role}: {name}",
                    raw={"role": role, "name": name, "notice_url": url},
                )
            )
    event = NoticeEvent(
        notice_type=str(meta.get("notice_type") or "其他"),
        title=(title or "政府采购公告")[:500],
        project_name=meta.get("project_name"),
        purchaser=_clean_org(meta.get("purchaser")),
        supplier=_clean_org(meta.get("supplier")),
        budget_amount=_amount_yuan(meta.get("budget_amount"), meta.get("budget_unit")),
        bid_amount=_amount_yuan(meta.get("bid_amount"), meta.get("bid_unit")),
        deadline=meta.get("deadline"),
        region_text=meta.get("region"),
        occurred_at=_parse_datetime(publish_time),
        source_url=url,
        external_id=f"ccgp:{_hash_id(url)}",
        snippet=(title or "")[:_SNIPPET_LEN],
        raw={k: v for k, v in meta.items() if v is not None},
    )
    return ExtractedPage(
        source_code=SOURCE_CCGP,
        content_type="ccgp_notice",
        companies=companies,
        events=[event],
    )


# ---- 企业官网 ----

_SITE_NAME_PATTERN = re.compile(
    r"[\u4e00-\u9fa5()（）]{4,40}(?:有限公司|股份有限公司|有限责任公司|集团公司)"
)


def _site_name_hint(title: str | None, text: str | None) -> str | None:
    """官网企业名启发式：标题分段优先（需含公司/厂/集团后缀，避免"产品中心"误判），
    正文首个公司全称兜底。"""
    for segment in re.split(r"[-_|–—·\s]+", title or ""):
        segment = segment.strip()
        if (
            looks_like_org(segment)
            and len(segment) <= 60
            and ("公司" in segment or segment.endswith(("厂", "集团")))
        ):
            return segment
    match = _SITE_NAME_PATTERN.search(text or "")
    return match.group(0) if match else None


def _extract_company_site(
    title: str | None, description: str | None, content: str | None, metadata: dict, url: str
) -> ExtractedPage:
    meta = metadata or {}
    payload = _loads(content) or {}
    text = payload.get("text") if isinstance(payload, dict) else None
    site = SiteFacts(
        page_category=str(meta.get("page_category") or "other"),
        description=description,
        products=[str(p) for p in (meta.get("products") or [])][:30],
        job_titles=[str(j) for j in (meta.get("job_titles") or [])][:50],
        contact=meta.get("contact") or {},
        text=(text or "")[:20000] or None,
        company_name_hint=_site_name_hint(title, text),
    )
    return ExtractedPage(source_code=SOURCE_WEBSITE, content_type="company_site", site=site)


# ---- 入口 ----


def extract_page(
    page_type: str,
    title: str | None,
    description: str | None,
    content: str | None,
    metadata: dict | None,
    url: str | None,
    publish_time: str | None = None,
) -> ExtractedPage | None:
    """规则抽取入口：无实体可抽取的页面（列表/统计/无数据）返回 None。"""
    meta = metadata or {}
    url = url or ""
    if page_type == "ggzy_json" or (page_type == "json_api" and "data.ggzy.gov.cn" in url):
        if meta.get("no_data"):
            return None
        data = _loads(content)
        # 兼容历史 json_api 任务：content 可能为完整响应信封
        if isinstance(data, dict) and "result" in data and "code" in data:
            data = data.get("result")
        endpoint = str(meta.get("endpoint") or "")
        if not endpoint:
            endpoint = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        return _extract_ggzy(endpoint, data, meta, url)
    if page_type == "ccgp_notice":
        return _extract_ccgp_notice(title, meta, url, publish_time)
    if page_type == "company_site":
        return _extract_company_site(title, description, content, meta, url)
    # ccgp_list 等链接清单页：无实体
    return None


async def llm_enrich_site(llm: "LlmClient", site: SiteFacts) -> SiteFacts:
    """LLM 增强官网抽取（同一 Schema）：仅补空，失败/未启用回退规则结果。"""
    if not llm.enabled or not site.text:
        return site
    schema_hint = '{"description": "企业业务一句话描述", "products": ["产品或业务名称"]}'
    result = await llm.extract_json(
        "你是企业情报分析助手。从企业官网页面文本中抽取业务描述与产品清单。"
        "只输出 JSON，不要编造文本中不存在的信息。",
        site.text,
        schema_hint,
    )
    if not result:
        return site
    if not site.description and isinstance(result.get("description"), str):
        site.description = result["description"][:1000]
    if not site.products and isinstance(result.get("products"), list):
        site.products = [str(p)[:255] for p in result["products"] if p][:30]
    return site
