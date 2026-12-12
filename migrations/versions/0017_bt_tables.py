"""BT 资源发现模块首批业务表（bt_* 8 表）+ 4 公开合法渠道 seed。

资源身份（v1/v2 部分唯一索引）与来源/观测分离；bt_metadata_task 活跃任务
部分唯一索引保证同资源至多一个在途任务。pg_trgm 已在 0001 启用。

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op
from crawler.bt.source_seed import SOURCE_SEED
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- bt_resource 资源索引主表 ----
    op.create_table(
        "bt_resource",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("info_hash_v1", sa.String(length=40), nullable=True),
        sa.Column("info_hash_v2", sa.String(length=68), nullable=True),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("name_norm", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("total_size", sa.BigInteger(), nullable=True),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("piece_length", sa.BigInteger(), nullable=True),
        sa.Column(
            "metadata_status", sa.String(length=16), nullable=False, server_default="pending"
        ),
        sa.Column("alive_status", sa.String(length=16), nullable=False, server_default="unknown"),
        sa.Column("category", sa.String(length=16), nullable=False, server_default="其他"),
        sa.Column("last_seeders", sa.Integer(), nullable=True),
        sa.Column("last_leechers", sa.Integer(), nullable=True),
        sa.Column("last_observed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("source_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("blocked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "extra", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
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
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    # v1/v2 各自部分唯一索引：NULL 不参与唯一约束（v2-only 资源不误判冲突）
    op.create_index(
        "uk_bt_resource_v1",
        "bt_resource",
        ["info_hash_v1"],
        unique=True,
        postgresql_where=sa.text("info_hash_v1 IS NOT NULL"),
    )
    op.create_index(
        "uk_bt_resource_v2",
        "bt_resource",
        ["info_hash_v2"],
        unique=True,
        postgresql_where=sa.text("info_hash_v2 IS NOT NULL"),
    )
    op.create_index("idx_bt_resource_meta", "bt_resource", ["metadata_status", "alive_status"])
    op.create_index("idx_bt_resource_category", "bt_resource", ["category"])
    op.create_index("idx_bt_resource_seen", "bt_resource", ["last_seen_at"])
    op.create_index(
        "idx_bt_resource_name_trgm",
        "bt_resource",
        ["name_norm"],
        postgresql_using="gin",
        postgresql_ops={"name_norm": "gin_trgm_ops"},
    )

    # ---- bt_resource_file 文件清单 ----
    op.create_table(
        "bt_resource_file",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "resource_id",
            sa.BigInteger(),
            sa.ForeignKey("bt_resource.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("file_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("resource_id", "file_index", name="uk_bt_resource_file_idx"),
    )
    op.create_index("idx_bt_resource_file_resource", "bt_resource_file", ["resource_id"])

    # ---- bt_source 数据源台账 ----
    op.create_table(
        "bt_source",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("source_code", sa.String(length=64), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("channel_type", sa.String(length=32), nullable=False, server_default="rss"),
        sa.Column("adapter_type", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("endpoint", sa.Text(), nullable=True),
        sa.Column(
            "config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("collect_interval_minutes", sa.Integer(), nullable=False, server_default="1440"),
        sa.Column("last_collect_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("total_found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fail_streak", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("circuit_open_until", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("terms_note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_code", name="uk_bt_source_code"),
    )
    op.create_index("idx_bt_source_channel", "bt_source", ["channel_type", "enabled"])

    # ---- bt_resource_source 资源-来源溯源 ----
    op.create_table(
        "bt_resource_source",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "resource_id",
            sa.BigInteger(),
            sa.ForeignKey("bt_resource.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_id", sa.BigInteger(), sa.ForeignKey("bt_source.id", ondelete="SET NULL")),
        sa.Column("magnet_uri", sa.Text(), nullable=False),
        sa.Column("raw_ref", sa.String(length=500), nullable=False, server_default=""),
        sa.Column(
            "discovered_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("resource_id", "raw_ref", name="uk_bt_resource_source_ref"),
    )
    op.create_index("idx_bt_resource_source_source", "bt_resource_source", ["source_id"])

    # ---- bt_metadata_task 元数据获取队列 ----
    op.create_table(
        "bt_metadata_task",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "resource_id",
            sa.BigInteger(),
            sa.ForeignKey("bt_resource.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("magnet_uri", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_bt_metadata_task_status", "bt_metadata_task", ["status", "id"])
    op.create_index("idx_bt_metadata_task_resource", "bt_metadata_task", ["resource_id"])
    op.create_index(
        "uk_bt_metadata_task_active",
        "bt_metadata_task",
        ["resource_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running', 'retry')"),
    )

    # ---- bt_resource_observation 网络观测历史 ----
    op.create_table(
        "bt_resource_observation",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "resource_id",
            sa.BigInteger(),
            sa.ForeignKey("bt_resource.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seeders", sa.Integer(), nullable=True),
        sa.Column("leechers", sa.Integer(), nullable=True),
        sa.Column("peer_count", sa.Integer(), nullable=True),
        sa.Column("observer", sa.String(length=32), nullable=False, server_default="libtorrent"),
        sa.Column(
            "checked_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "idx_bt_observation_resource_time",
        "bt_resource_observation",
        ["resource_id", sa.text("checked_at DESC")],
    )

    # ---- bt_collect_job 采集作业历史 ----
    op.create_table(
        "bt_collect_job",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("trigger", sa.String(length=16), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("found_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("new_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("blocked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "stats", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "started_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("idx_bt_collect_job_started", "bt_collect_job", ["started_at"])

    # ---- bt_config 全局配置（单行表，固定 id=1）----
    op.create_table(
        "bt_config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("collect_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("collect_interval_hours", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("metadata_timeout_seconds", sa.Integer(), nullable=False, server_default="90"),
        sa.Column("max_concurrent_tasks", sa.Integer(), nullable=False, server_default="4"),
        sa.Column("last_run_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute(
        "INSERT INTO bt_config (id, collect_enabled, collect_interval_hours,"
        " metadata_timeout_seconds, max_concurrent_tasks) VALUES (1, false, 12, 90, 4)"
    )

    # ---- seed：4 公开合法渠道（幂等 ON CONFLICT DO NOTHING，默认禁用）----
    source_table = sa.table(
        "bt_source",
        sa.column("source_code", sa.String),
        sa.column("source_name", sa.String),
        sa.column("channel_type", sa.String),
        sa.column("adapter_type", sa.String),
        sa.column("endpoint", sa.Text),
        sa.column("config", postgresql.JSONB),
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
    op.drop_table("bt_config")
    op.drop_index("idx_bt_collect_job_started", table_name="bt_collect_job")
    op.drop_table("bt_collect_job")
    op.drop_index("idx_bt_observation_resource_time", table_name="bt_resource_observation")
    op.drop_table("bt_resource_observation")
    op.drop_index("uk_bt_metadata_task_active", table_name="bt_metadata_task")
    op.drop_index("idx_bt_metadata_task_resource", table_name="bt_metadata_task")
    op.drop_index("idx_bt_metadata_task_status", table_name="bt_metadata_task")
    op.drop_table("bt_metadata_task")
    op.drop_index("idx_bt_resource_source_source", table_name="bt_resource_source")
    op.drop_table("bt_resource_source")
    op.drop_index("idx_bt_source_channel", table_name="bt_source")
    op.drop_table("bt_source")
    op.drop_index("idx_bt_resource_file_resource", table_name="bt_resource_file")
    op.drop_table("bt_resource_file")
    op.drop_index("idx_bt_resource_name_trgm", table_name="bt_resource")
    op.drop_index("idx_bt_resource_seen", table_name="bt_resource")
    op.drop_index("idx_bt_resource_category", table_name="bt_resource")
    op.drop_index("idx_bt_resource_meta", table_name="bt_resource")
    op.drop_index("uk_bt_resource_v2", table_name="bt_resource")
    op.drop_index("uk_bt_resource_v1", table_name="bt_resource")
    op.drop_table("bt_resource")
