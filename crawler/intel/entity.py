"""企业实体关联：名称规范化 + credit_code 优先匹配 + 候选标记（不自动合并）。

匹配策略（方案约定）：
1. 统一社会信用代码（18 位 USCC）精确匹配优先；
2. 无信用代码时按 normalized_name（+province 优先）匹配；
3. 相似名称 / 同名不同省 / 信用代码冲突：**不自动合并**，双方互写
   merge_candidates 候选标记，待人工确认。

字段富集遵循"补空不覆盖"：已有非空字段不被新来源覆盖（避免低质来源污染），
每次成功关联刷新 last_verified_at。
"""

import datetime as dt
import hashlib
import json
import logging
import re
import unicodedata
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from crawler.intel.models import CompanySourceRecord, EnterpriseCompany
from crawler.intel.profile import parse_region

if TYPE_CHECKING:
    from crawler.intel.extraction import CompanyFacts

logger = logging.getLogger(__name__)

# USCC 字符集（GB 32100-2015：数字 + 大写字母，排除 I/O/Z/S/V）
_CREDIT_CODE_PATTERN = re.compile(r"^[0-9A-HJ-NPQRTUWXY]{18}$")

# 组织机构名称后缀（企业 + 事业单位 + 机关，采购主体均可能是线索目标）
_ORG_SUFFIXES = (
    "公司",
    "厂",
    "集团",
    "中心",
    "研究院",
    "研究所",
    "合作社",
    "事务所",
    "医院",
    "学校",
    "大学",
    "学院",
    "局",
    "委员会",
    "办公室",
    "院",
)
# 明显非实体名称的噪声词（公告占位文本；不用单字避免误伤"无锡/战略"等正常名称）
_NAME_NOISE = ("详见", "如下", "附件", "名称", "公告", "占位")

MAX_MERGE_CANDIDATES = 20


def normalize_name(name: str) -> str:
    """名称规范化：全半角统一（NFKC）、括号统一、去空白、ASCII 小写。"""
    text = unicodedata.normalize("NFKC", name or "")
    text = text.replace("（", "(").replace("）", ")")
    text = re.sub(r"\s+", "", text)
    return text.strip().lower()


def is_valid_credit_code(code: str | None) -> bool:
    """18 位统一社会信用代码格式校验（不含校验位验算，仅结构过滤）。"""
    return bool(code and _CREDIT_CODE_PATTERN.match(code.strip().upper()))


def looks_like_org(name: str | None) -> bool:
    """启发式判断字符串是否为组织机构名（防止把占位文本建成企业）。"""
    if not name:
        return False
    name = name.strip()
    if not 4 <= len(name) <= 80:
        return False
    if any(noise in name for noise in _NAME_NOISE):
        return False
    return any(name.endswith(suffix) or suffix in name for suffix in _ORG_SUFFIXES)


def _fill_blank(company: EnterpriseCompany, values: dict) -> None:
    """补空不覆盖：仅填充当前为 None 的字段。"""
    for field, value in values.items():
        if value is not None and getattr(company, field, None) is None:
            setattr(company, field, value)


def _mark_candidate(
    company: EnterpriseCompany, other: EnterpriseCompany, reason: str, now: dt.datetime
) -> None:
    """互写合并候选标记（按 company_id 去重，限量）。"""
    for target, peer in ((company, other), (other, company)):
        candidates = list(target.merge_candidates or [])
        if any(c.get("company_id") == peer.id for c in candidates):
            continue
        candidates.append(
            {
                "company_id": peer.id,
                "company_name": peer.company_name,
                "reason": reason,
                "detected_at": now.isoformat(),
            }
        )
        target.merge_candidates = candidates[:MAX_MERGE_CANDIDATES]


async def resolve_company(session, facts: "CompanyFacts") -> EnterpriseCompany:
    """实体解析：credit_code 优先 -> normalized_name(+province) -> 新建 + 候选标记。"""
    now = dt.datetime.now(dt.UTC)
    name = (facts.company_name or "").strip()[:255]
    normalized = normalize_name(name)
    credit_code = (facts.credit_code or "").strip().upper() or None
    if credit_code and not is_valid_credit_code(credit_code):
        credit_code = None
    province, city, district = parse_region(facts.registered_address or facts.region_text or "")

    company: EnterpriseCompany | None = None
    if credit_code:
        company = (
            await session.execute(
                select(EnterpriseCompany).where(EnterpriseCompany.credit_code == credit_code)
            )
        ).scalar_one_or_none()

    same_name_rows: list[EnterpriseCompany] = []
    if company is None and normalized:
        same_name_rows = list(
            (
                await session.execute(
                    select(EnterpriseCompany)
                    .where(EnterpriseCompany.normalized_name == normalized)
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )
        if credit_code:
            # 有信用代码但未命中：同名企业信用代码不同 -> 不合并，仅标记候选
            company = None
        else:
            same_province = [r for r in same_name_rows if province and r.province == province]
            neutral = [r for r in same_name_rows if not r.province or not province]
            picked = same_province or neutral
            company = picked[0] if picked else None

    field_values = {
        "company_type": facts.company_type,
        "registered_address": facts.registered_address,
        "registered_capital": facts.registered_capital,
        "establish_date": facts.establish_date,
        "business_status": facts.business_status,
        "business_scope": facts.business_scope,
        "official_website": facts.official_website,
        "province": province,
        "city": city,
        "district": district,
    }

    if company is None:
        company = EnterpriseCompany(
            company_name=name,
            normalized_name=normalized,
            credit_code=credit_code,
            first_discovered_at=now,
            last_verified_at=now,
            merge_candidates=[],
            **field_values,
        )
        session.add(company)
        await session.flush()
    else:
        _fill_blank(company, field_values)
        if credit_code and company.credit_code is None:
            company.credit_code = credit_code
        company.last_verified_at = now
        company.updated_at = now

    # 候选标记：同名但不同实体（不同信用代码 / 不同省份），不自动合并
    for peer in same_name_rows:
        if peer.id == company.id:
            continue
        conflict_code = bool(credit_code and peer.credit_code and peer.credit_code != credit_code)
        conflict_region = bool(province and peer.province and peer.province != province)
        if conflict_code or conflict_region:
            reason = "credit_code_conflict" if conflict_code else "region_conflict"
            _mark_candidate(company, peer, reason, now)
    return company


def _content_hash(raw_content: dict | None) -> str:
    payload = json.dumps(raw_content or {}, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def upsert_source_record(
    session,
    *,
    company_id: int | None,
    source_code: str,
    external_id: str | None,
    source_url: str | None,
    content_type: str,
    raw_content: dict | None,
    crawl_page_id: int | None = None,
    published_at: dt.datetime | None = None,
) -> int:
    """来源记录幂等 upsert（UNIQUE(source_code, external_id)），返回记录 id。

    external_id 缺省时以 source_url + content_hash 派生，保证唯一约束可用。
    冲突时更新原始内容与追溯字段；company_id 补空不覆盖。
    """
    content_hash = _content_hash(raw_content)
    if not external_id:
        external_id = hashlib.sha256(f"{source_url or ''}|{content_hash}".encode()).hexdigest()[:64]
    stmt = pg_insert(CompanySourceRecord).values(
        company_id=company_id,
        source_code=source_code,
        external_id=external_id[:255],
        source_url=source_url,
        content_type=content_type,
        raw_content=raw_content,
        content_hash=content_hash,
        crawl_page_id=crawl_page_id,
        published_at=published_at,
        processing_status=1,
    )
    stmt = stmt.on_conflict_do_update(
        constraint="uk_source_external",
        set_={
            "raw_content": raw_content,
            "content_hash": content_hash,
            "source_url": source_url,
            "crawl_page_id": crawl_page_id,
            "published_at": published_at,
            "processing_status": 1,
            "company_id": func.coalesce(CompanySourceRecord.company_id, stmt.excluded.company_id),
        },
    ).returning(CompanySourceRecord.id)
    return (await session.execute(stmt)).scalar_one()
