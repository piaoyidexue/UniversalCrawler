"""企业情报核心表 ORM（0012/0014 迁移对应）。

风格跟随 crawler/gaokao/models.py：主键 Integer autoincrement（迁移为
BigInteger Identity，历史约定，ORM 运行无碍）；外键列用 BigInteger 与 DDL 对齐。
biz_* 业务表由 Java JPA 映射，Python 侧不建 ORM。
"""

import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from crawler.models.tables import Base

# 商业信号类型（方案统一枚举）
SIGNAL_TYPES = (
    "COMPANY_EXPANSION",  # 企业扩张
    "NEW_PROJECT",  # 新项目
    "PROCUREMENT",  # 采购需求
    "BIDDING",  # 招标活动
    "RECRUITMENT_GROWTH",  # 招聘增长
    "FINANCING",  # 融资动态
    "NEW_PRODUCT",  # 新产品发布
    "TECHNOLOGY_UPGRADE",  # 技术升级
    "POLICY_OPPORTUNITY",  # 政策机会
    "BUSINESS_RISK",  # 经营风险
)

# 证据分层：直接需求 / 间接需求 / 弱信号
SIGNAL_TIERS = ("direct", "indirect", "weak")


class EnterpriseCompany(Base):
    """企业主表：统一身份标识（credit_code 优先，名称+地区候选匹配）。"""

    __tablename__ = "enterprise_company"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    credit_code: Mapped[str | None] = mapped_column(String(32))
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str | None] = mapped_column(String(255))
    company_type: Mapped[str | None] = mapped_column(String(100))
    industry_code: Mapped[str | None] = mapped_column(String(64))
    industry_name: Mapped[str | None] = mapped_column(String(255))
    province: Mapped[str | None] = mapped_column(String(64))
    city: Mapped[str | None] = mapped_column(String(64))
    district: Mapped[str | None] = mapped_column(String(64))
    registered_address: Mapped[str | None] = mapped_column(Text)
    registered_capital: Mapped[Decimal | None] = mapped_column(Numeric(20, 2))
    establish_date: Mapped[dt.date | None] = mapped_column(Date)
    business_status: Mapped[str | None] = mapped_column(String(64))
    business_scope: Mapped[str | None] = mapped_column(Text)
    official_website: Mapped[str | None] = mapped_column(String(512))
    data_quality_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    merge_candidates: Mapped[dict] = mapped_column(JSONB, nullable=False, default=list)
    first_discovered_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("credit_code", name="uk_company_credit_code"),
        Index("idx_company_industry", "industry_code"),
        Index("idx_company_region", "province", "city"),
        Index("idx_company_status", "business_status"),
        Index("idx_company_normalized_name", "normalized_name"),
    )


class CompanySourceRecord(Base):
    """企业原始数据与来源（保留原始结构化内容，支持离线重处理）。"""

    __tablename__ = "company_source_record"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    company_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("enterprise_company.id", ondelete="SET NULL")
    )
    source_code: Mapped[str] = mapped_column(String(100), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str | None] = mapped_column(String(50))
    raw_content: Mapped[dict | None] = mapped_column(JSONB)
    content_hash: Mapped[str | None] = mapped_column(String(128))
    crawl_page_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("crawl_page.id", ondelete="SET NULL")
    )
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    license_reference: Mapped[str | None] = mapped_column(String(255))
    processing_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_code", "external_id", name="uk_source_external"),
        Index("idx_source_company", "company_id"),
        Index("idx_source_page", "crawl_page_id"),
    )


class CompanyProduct(Base):
    """企业产品与业务（官网/公告结构化提取，AI 可重处理）。"""

    __tablename__ = "company_product"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("enterprise_company.id", ondelete="CASCADE"), nullable=False
    )
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    product_category: Mapped[str | None] = mapped_column(String(128))
    product_description: Mapped[str | None] = mapped_column(Text)
    target_industries: Mapped[dict] = mapped_column(JSONB, nullable=False, default=list)
    product_features: Mapped[dict] = mapped_column(JSONB, nullable=False, default=list)
    source_record_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("company_source_record.id", ondelete="SET NULL")
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("company_id", "product_name", name="uk_product_company_name"),
        Index("idx_product_company", "company_id"),
    )


class CompanySignal(Base):
    """企业商业信号（规则识别，tier 区分直接/间接/弱证据）。"""

    __tablename__ = "company_signal"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("enterprise_company.id", ondelete="CASCADE"), nullable=False
    )
    signal_type: Mapped[str] = mapped_column(String(64), nullable=False)
    signal_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="weak")
    signal_title: Mapped[str | None] = mapped_column(String(512))
    signal_summary: Mapped[str | None] = mapped_column(Text)
    signal_strength: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    occurred_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    detected_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    source_record_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("company_source_record.id", ondelete="SET NULL")
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    dedup_key: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("company_id", "dedup_key", name="uk_signal_company_dedup"),
        Index("idx_signal_company", "company_id"),
    )


class LeadCampaign(Base):
    """销售获客活动（用户目标客户画像；tenant_id 逻辑租户，无跨服务 FK）。"""

    __tablename__ = "lead_campaign"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    campaign_name: Mapped[str] = mapped_column(String(255), nullable=False)
    product_description: Mapped[str | None] = mapped_column(Text)
    target_industries: Mapped[dict] = mapped_column(JSONB, nullable=False, default=list)
    target_regions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=list)
    target_company_size: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    customer_profile: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    scoring_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    campaign_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    match_status: Mapped[str] = mapped_column(String(16), nullable=False, default="idle")
    match_error: Mapped[str | None] = mapped_column(Text)
    last_matched_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (Index("idx_campaign_tenant", "tenant_id"),)


class SalesLead(Base):
    """销售线索（匹配评分结果；ai_analysis 存规则版本/命中/摘要）。"""

    __tablename__ = "sales_lead"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    campaign_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("lead_campaign.id", ondelete="CASCADE"), nullable=False
    )
    company_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("enterprise_company.id", ondelete="CASCADE"), nullable=False
    )
    fit_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    intent_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    freshness_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    total_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    lead_level: Mapped[str | None] = mapped_column(String(16))
    lead_status: Mapped[str] = mapped_column(String(32), nullable=False, default="NEW")
    ai_analysis: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    assigned_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    followed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "campaign_id", "company_id", name="uk_lead_tenant_campaign_company"
        ),
        Index("idx_lead_campaign", "campaign_id", "lead_status"),
        Index("idx_lead_company", "company_id"),
    )


class LeadEvidence(Base):
    """线索证据链（每条推荐必须有可追溯证据）。"""

    __tablename__ = "lead_evidence"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    lead_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("sales_lead.id", ondelete="CASCADE"), nullable=False
    )
    signal_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("company_signal.id", ondelete="SET NULL")
    )
    evidence_type: Mapped[str | None] = mapped_column(String(64))
    evidence_title: Mapped[str | None] = mapped_column(String(512))
    evidence_content: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (Index("idx_evidence_lead", "lead_id"),)


class CrawlSource(Base):
    """数据源注册中心（含授权台账：license_reference / terms_url）。"""

    __tablename__ = "crawl_source"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_code: Mapped[str] = mapped_column(String(100), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(512))
    adapter_type: Mapped[str] = mapped_column(String(32), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    license_reference: Mapped[str | None] = mapped_column(String(255))
    terms_url: Mapped[str | None] = mapped_column(String(512))
    rate_limit_hint: Mapped[str | None] = mapped_column(String(255))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_crawled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_code", name="uk_crawl_source_code"),
        Index("idx_crawl_source_category", "category"),
    )


class IntelProcessTask(Base):
    """情报处理队列（extract 页面抽取 / match 活动匹配，SKIP LOCKED 消费）。"""

    __tablename__ = "intel_process_task"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(16), nullable=False)
    page_id: Mapped[int | None] = mapped_column(BigInteger)
    campaign_id: Mapped[int | None] = mapped_column(BigInteger)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("job_type", "page_id", name="uk_intel_job_page"),
        Index("idx_intel_job_status", "status", "job_type"),
        Index("idx_intel_job_campaign", "campaign_id"),
    )
