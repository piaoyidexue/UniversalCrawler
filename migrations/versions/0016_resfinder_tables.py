"""资源发现模块首批业务表（res_* 8 表）+ 12 类渠道 54 源 seed。

混合架构：离线索引（res_resource + 溯源）+ 实时聚合缓存 + 通知-下架合规链路。
pg_trgm 扩展已在 0001 启用，此处为 title_norm 建 GIN trgm 索引。

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op
from crawler.resfinder.source_seed import SOURCE_SEED
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- res_source 数据源台账（12 类渠道）----
    op.create_table(
        "res_source",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("source_code", sa.String(length=64), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("channel_type", sa.String(length=32), nullable=False),
        sa.Column("adapter_type", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("endpoint", sa.Text(), nullable=True),
        sa.Column(
            "config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("credentials_ref", sa.String(length=255), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("collect_interval_minutes", sa.Integer(), nullable=False, server_default="1440"),
        sa.Column("last_collect_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("total_found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("success_rate", sa.Float(), nullable=False, server_default="0"),
        sa.Column("fail_streak", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("circuit_open_until", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("terms_note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_code", name="uk_res_source_code"),
    )
    op.create_index("idx_res_source_channel", "res_source", ["channel_type", "enabled"])

    # ---- res_resource 资源索引主表 ----
    op.create_table(
        "res_resource",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("title_norm", sa.String(length=500), nullable=False),
        sa.Column("platform", sa.String(length=16), nullable=False, server_default="other"),
        sa.Column("share_url", sa.Text(), nullable=False),
        sa.Column("access_code", sa.String(length=16), nullable=True),
        sa.Column("category", sa.String(length=16), nullable=False, server_default="其他"),
        sa.Column("quality_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("alive_status", sa.String(length=16), nullable=False, server_default="unknown"),
        sa.Column("last_checked_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("publish_time", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("source_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("blocked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "extra", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("fingerprint", name="uk_res_resource_fp"),
    )
    op.create_index("idx_res_resource_platform", "res_resource", ["platform", "alive_status"])
    op.create_index("idx_res_resource_category", "res_resource", ["category"])
    op.create_index("idx_res_resource_seen", "res_resource", ["last_seen_at"])
    op.create_index("idx_res_resource_check", "res_resource", ["alive_status", "last_checked_at"])
    op.create_index(
        "idx_res_resource_title_trgm",
        "res_resource",
        ["title_norm"],
        postgresql_using="gin",
        postgresql_ops={"title_norm": "gin_trgm_ops"},
    )

    # ---- res_resource_source 资源-来源溯源 ----
    op.create_table(
        "res_resource_source",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "resource_id",
            sa.BigInteger(),
            sa.ForeignKey("res_resource.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            sa.BigInteger(),
            sa.ForeignKey("res_source.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("raw_ref", sa.String(length=500), nullable=False, server_default=""),
        sa.Column(
            "found_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("resource_id", "source_id", "raw_ref", name="uk_res_resource_source"),
    )
    op.create_index("idx_res_resource_source_source", "res_resource_source", ["source_id"])

    # ---- res_collect_job 采集作业历史 ----
    op.create_table(
        "res_collect_job",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "source_id", sa.BigInteger(), sa.ForeignKey("res_source.id", ondelete="SET NULL")
        ),
        sa.Column("trigger", sa.String(length=16), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("found_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("new_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("blocked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "started_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("idx_res_collect_job_started", "res_collect_job", ["started_at"])

    # ---- res_takedown 通知-下架请求 ----
    op.create_table(
        "res_takedown",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column(
            "resource_id", sa.BigInteger(), sa.ForeignKey("res_resource.id", ondelete="SET NULL")
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("contact", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("handler_note", sa.Text(), nullable=True),
        sa.Column("handled_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_res_takedown_status", "res_takedown", ["status", "id"])

    # ---- res_blocklist 封锁名单（防下架资源复活）----
    op.create_table(
        "res_blocklist",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("title_pattern", sa.String(length=500), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("fingerprint", name="uk_res_blocklist_fp"),
    )

    # ---- res_search_cache 实时聚合搜索缓存 ----
    op.create_table(
        "res_search_cache",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("query_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "results", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.UniqueConstraint("query_hash", name="uk_res_search_cache_qh"),
    )

    # ---- res_config 全局配置（单行表，固定 id=1）----
    op.create_table(
        "res_config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("realtime_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("plugin_timeout_ms", sa.Integer(), nullable=False, server_default="4000"),
        sa.Column("alive_interval_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("public_daily_quota", sa.Integer(), nullable=False, server_default="200"),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute(
        "INSERT INTO res_config (id, realtime_enabled, plugin_timeout_ms, alive_interval_hours,"
        " public_daily_quota) VALUES (1, true, 4000, 24, 200)"
    )

    # ---- seed：54 数据源（幂等 ON CONFLICT DO NOTHING）----
    source_table = sa.table(
        "res_source",
        sa.column("source_code", sa.String),
        sa.column("source_name", sa.String),
        sa.column("channel_type", sa.String),
        sa.column("adapter_type", sa.String),
        sa.column("endpoint", sa.Text),
        sa.column("config", postgresql.JSONB),
        sa.column("credentials_ref", sa.String),
        sa.column("enabled", sa.Boolean),
        sa.column("priority", sa.Integer),
        sa.column("collect_interval_minutes", sa.Integer),
        sa.column("terms_note", sa.Text),
    )
    op.get_bind().execute(
        postgresql.insert(source_table)
        .values(SOURCE_SEED)
        .on_conflict_do_nothing(index_elements=["source_code"])
    )


def downgrade() -> None:
    op.drop_table("res_config")
    op.drop_table("res_search_cache")
    op.drop_table("res_blocklist")
    op.drop_index("idx_res_takedown_status", table_name="res_takedown")
    op.drop_table("res_takedown")
    op.drop_index("idx_res_collect_job_started", table_name="res_collect_job")
    op.drop_table("res_collect_job")
    op.drop_index("idx_res_resource_source_source", table_name="res_resource_source")
    op.drop_table("res_resource_source")
    op.drop_index("idx_res_resource_title_trgm", table_name="res_resource")
    op.drop_index("idx_res_resource_check", table_name="res_resource")
    op.drop_index("idx_res_resource_seen", table_name="res_resource")
    op.drop_index("idx_res_resource_category", table_name="res_resource")
    op.drop_index("idx_res_resource_platform", table_name="res_resource")
    op.drop_table("res_resource")
    op.drop_index("idx_res_source_channel", table_name="res_source")
    op.drop_table("res_source")
