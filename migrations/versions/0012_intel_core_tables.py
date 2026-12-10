"""企业商业情报核心表（企业情报与销售线索平台 M1）。

8 张核心表：企业主数据 / 原始来源 / 产品 / 商业信号 / 获客活动 / 销售线索 /
线索证据 / 数据源注册。DDL 单一所有权归 Alembic（Java JPA 仅 validate）。
tenant_id 为逻辑租户标识（无跨服务外键），租户隔离由 Java API 层强制。

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- enterprise_company 企业主表 ----
    op.create_table(
        "enterprise_company",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("credit_code", sa.String(length=32), nullable=True),
        sa.Column("company_name", sa.String(length=255), nullable=False),
        sa.Column("normalized_name", sa.String(length=255), nullable=True),
        sa.Column("company_type", sa.String(length=100), nullable=True),
        sa.Column("industry_code", sa.String(length=64), nullable=True),
        sa.Column("industry_name", sa.String(length=255), nullable=True),
        sa.Column("province", sa.String(length=64), nullable=True),
        sa.Column("city", sa.String(length=64), nullable=True),
        sa.Column("district", sa.String(length=64), nullable=True),
        sa.Column("registered_address", sa.Text(), nullable=True),
        sa.Column("registered_capital", sa.Numeric(precision=20, scale=2), nullable=True),
        sa.Column("establish_date", sa.Date(), nullable=True),
        sa.Column("business_status", sa.String(length=64), nullable=True),
        sa.Column("business_scope", sa.Text(), nullable=True),
        sa.Column("official_website", sa.String(length=512), nullable=True),
        sa.Column("data_quality_score", sa.Numeric(precision=5, scale=2), nullable=True),
        # 实体候选标记：相似名称不自动合并，待人工确认（JSONB 数组）
        sa.Column(
            "merge_candidates",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("first_discovered_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("credit_code", name="uk_company_credit_code"),
    )
    op.create_index(
        "idx_company_name",
        "enterprise_company",
        ["company_name"],
        postgresql_using="gin",
        postgresql_ops={"company_name": "gin_trgm_ops"},
    )
    op.create_index("idx_company_industry", "enterprise_company", ["industry_code"])
    op.create_index("idx_company_region", "enterprise_company", ["province", "city"])
    op.create_index("idx_company_status", "enterprise_company", ["business_status"])
    op.create_index("idx_company_normalized_name", "enterprise_company", ["normalized_name"])

    # ---- company_source_record 企业原始数据与来源 ----
    op.create_table(
        "company_source_record",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "company_id",
            sa.BigInteger(),
            sa.ForeignKey("enterprise_company.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_code", sa.String(length=100), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("content_type", sa.String(length=50), nullable=True),
        sa.Column("raw_content", postgresql.JSONB(), nullable=True),
        sa.Column("content_hash", sa.String(length=128), nullable=True),
        # 追溯原始网页（MinIO CAS 对象经 crawl_page 定位）
        sa.Column(
            "crawl_page_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_page.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("published_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "fetched_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("license_reference", sa.String(length=255), nullable=True),
        sa.Column("processing_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_code", "external_id", name="uk_source_external"),
    )
    op.create_index("idx_source_company", "company_source_record", ["company_id"])
    op.create_index("idx_source_fetched", "company_source_record", [sa.text("fetched_at DESC")])
    op.create_index(
        "idx_source_content", "company_source_record", ["raw_content"], postgresql_using="gin"
    )
    op.create_index("idx_source_page", "company_source_record", ["crawl_page_id"])

    # ---- company_product 企业产品与业务 ----
    op.create_table(
        "company_product",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "company_id",
            sa.BigInteger(),
            sa.ForeignKey("enterprise_company.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("product_name", sa.String(length=255), nullable=False),
        sa.Column("product_category", sa.String(length=128), nullable=True),
        sa.Column("product_description", sa.Text(), nullable=True),
        sa.Column(
            "target_industries",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "product_features",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "source_record_id",
            sa.BigInteger(),
            sa.ForeignKey("company_source_record.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confidence", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("company_id", "product_name", name="uk_product_company_name"),
    )
    op.create_index("idx_product_company", "company_product", ["company_id"])

    # ---- company_signal 企业商业信号 ----
    op.create_table(
        "company_signal",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "company_id",
            sa.BigInteger(),
            sa.ForeignKey("enterprise_company.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("signal_type", sa.String(length=64), nullable=False),
        # 证据分层：direct 直接需求 / indirect 间接需求 / weak 弱信号
        sa.Column("signal_tier", sa.String(length=16), nullable=False, server_default="weak"),
        sa.Column("signal_title", sa.String(length=512), nullable=True),
        sa.Column("signal_summary", sa.Text(), nullable=True),
        sa.Column("signal_strength", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("occurred_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "detected_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "source_record_id",
            sa.BigInteger(),
            sa.ForeignKey("company_source_record.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confidence", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column(
            "evidence", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        # 幂等去重键：同一来源记录同类型同标题信号不重复入库
        sa.Column("dedup_key", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("company_id", "dedup_key", name="uk_signal_company_dedup"),
    )
    op.create_index("idx_signal_company", "company_signal", ["company_id"])
    op.create_index(
        "idx_signal_type_time", "company_signal", ["signal_type", sa.text("occurred_at DESC")]
    )
    op.create_index("idx_signal_detected", "company_signal", [sa.text("detected_at DESC")])

    # ---- lead_campaign 销售获客活动 ----
    op.create_table(
        "lead_campaign",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("campaign_name", sa.String(length=255), nullable=False),
        sa.Column("product_description", sa.Text(), nullable=True),
        sa.Column(
            "target_industries",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "target_regions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "target_company_size",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "customer_profile",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "scoring_config",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("campaign_status", sa.SmallInteger(), nullable=False, server_default="1"),
        # 匹配作业状态（Python intel_worker 回写）：idle|queued|running|completed|failed
        sa.Column("match_status", sa.String(length=16), nullable=False, server_default="idle"),
        sa.Column("match_error", sa.Text(), nullable=True),
        sa.Column("last_matched_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_campaign_tenant", "lead_campaign", ["tenant_id"])

    # ---- sales_lead 销售线索 ----
    op.create_table(
        "sales_lead",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "campaign_id",
            sa.BigInteger(),
            sa.ForeignKey("lead_campaign.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "company_id",
            sa.BigInteger(),
            sa.ForeignKey("enterprise_company.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("fit_score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("intent_score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("freshness_score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("total_score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("lead_level", sa.String(length=16), nullable=True),
        sa.Column("lead_status", sa.String(length=32), nullable=False, server_default="NEW"),
        sa.Column(
            "ai_analysis", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("assigned_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("followed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "tenant_id", "campaign_id", "company_id", name="uk_lead_tenant_campaign_company"
        ),
    )
    op.create_index(
        "idx_lead_tenant_score", "sales_lead", ["tenant_id", sa.text("total_score DESC")]
    )
    op.create_index("idx_lead_campaign", "sales_lead", ["campaign_id", "lead_status"])
    op.create_index("idx_lead_company", "sales_lead", ["company_id"])

    # ---- lead_evidence 线索证据链 ----
    op.create_table(
        "lead_evidence",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "lead_id",
            sa.BigInteger(),
            sa.ForeignKey("sales_lead.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "signal_id",
            sa.BigInteger(),
            sa.ForeignKey("company_signal.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("evidence_type", sa.String(length=64), nullable=True),
        sa.Column("evidence_title", sa.String(length=512), nullable=True),
        sa.Column("evidence_content", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("published_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("confidence", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_evidence_lead", "lead_evidence", ["lead_id"])

    # ---- crawl_source 数据源注册中心（含授权台账） ----
    op.create_table(
        "crawl_source",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("source_code", sa.String(length=100), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        # enterprise|procurement|recruitment|news|policy|patent
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=True),
        # ccgp|ggzy|website|json_api
        sa.Column("adapter_type", sa.String(length=32), nullable=False),
        sa.Column(
            "config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("license_reference", sa.String(length=255), nullable=True),
        sa.Column("terms_url", sa.String(length=512), nullable=True),
        sa.Column("rate_limit_hint", sa.String(length=255), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_crawled_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_code", name="uk_crawl_source_code"),
    )
    op.create_index("idx_crawl_source_category", "crawl_source", ["category"])


def downgrade() -> None:
    op.drop_table("crawl_source")
    op.drop_table("lead_evidence")
    op.drop_table("sales_lead")
    op.drop_table("lead_campaign")
    op.drop_table("company_signal")
    op.drop_table("company_product")
    op.drop_table("company_source_record")
    op.drop_table("enterprise_company")
