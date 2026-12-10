"""有声书平台首批业务表（ab_* 19 表）+ 50 数据源/分类 seed。

六大业务域：书籍与作者、音频专辑与章节、全球资源来源、版权合同与授权、
用户书架与播放记录（首批仅建表）、同步/审核支撑。
项目无 users 表：ab_user_library / ab_play_history 的 user_id 为逻辑引用不建外键。

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from crawler.audiobook.source_seed import CATEGORY_SEED, SOURCE_SEED
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- ab_category 分类 ----
    op.create_table(
        "ab_category",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("parent_id", sa.BigInteger(), sa.ForeignKey("ab_category.id"), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("name", name="uk_ab_category_name"),
    )

    # ---- ab_publisher 出版社及版权机构（兼版权合作 CRM 台账）----
    op.create_table(
        "ab_publisher",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("website", sa.Text(), nullable=True),
        sa.Column("country", sa.String(length=64), nullable=True),
        sa.Column("contact_email", sa.String(length=255), nullable=True),
        sa.Column("cooperation_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.UniqueConstraint("name", name="uk_ab_publisher_name"),
    )

    # ---- ab_author 作者/译者/朗读者 ----
    op.create_table(
        "ab_author",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("name_original", sa.String(length=255), nullable=True),
        sa.Column("biography", sa.Text(), nullable=True),
        sa.Column("author_type", sa.String(length=32), nullable=True),
        sa.Column(
            "metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.UniqueConstraint("name", name="uk_ab_author_name"),
    )

    # ---- ab_book 书籍作品 ----
    op.create_table(
        "ab_book",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("book_code", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("subtitle", sa.String(length=500), nullable=True),
        sa.Column("original_title", sa.String(length=500), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("category_id", sa.BigInteger(), sa.ForeignKey("ab_category.id"), nullable=True),
        sa.Column("cover_url", sa.Text(), nullable=True),
        sa.Column("publication_year", sa.Integer(), nullable=True),
        sa.Column(
            "metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("status", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("book_code", name="uk_ab_book_code"),
    )
    op.create_index("idx_ab_book_title", "ab_book", ["title"])
    op.create_index("idx_ab_book_category", "ab_book", ["category_id"])

    # ---- ab_book_edition 图书版本 ----
    op.create_table(
        "ab_book_edition",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "book_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_book.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("isbn", sa.String(length=32), nullable=True),
        sa.Column("publisher_id", sa.BigInteger(), sa.ForeignKey("ab_publisher.id"), nullable=True),
        sa.Column("edition_name", sa.String(length=255), nullable=True),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("publication_date", sa.Date(), nullable=True),
        sa.Column("format", sa.String(length=32), nullable=True),
        sa.Column(
            "metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_ab_edition_isbn", "ab_book_edition", ["isbn"])
    op.create_index("idx_ab_edition_book", "ab_book_edition", ["book_id"])

    # ---- ab_book_author 书籍-作者关系 ----
    op.create_table(
        "ab_book_author",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "book_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_book.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "author_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_author.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="author"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("book_id", "author_id", "role", name="uk_ab_book_author"),
    )
    op.create_index("idx_ab_book_author_author", "ab_book_author", ["author_id"])

    # ---- ab_resource_source 全球数据源注册表 ----
    op.create_table(
        "ab_resource_source",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("source_code", sa.String(length=64), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("source_domain", sa.String(length=255), nullable=False),
        sa.Column("source_type", sa.String(length=8), nullable=False, server_default="E"),
        sa.Column("adapter_type", sa.String(length=32), nullable=False, server_default="manual"),
        sa.Column("api_endpoint", sa.Text(), nullable=True),
        sa.Column("terms_url", sa.Text(), nullable=True),
        sa.Column(
            "collection_policy",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("crawl_interval", sa.Integer(), nullable=False, server_default="86400"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_crawl_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_code", name="uk_ab_source_code"),
    )
    op.create_index("idx_ab_source_type", "ab_resource_source", ["source_type", "enabled"])

    # ---- ab_resource_source_item 原始资源记录（元数据快照）----
    op.create_table(
        "ab_resource_source_item",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "source_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_resource_source.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("external_url", sa.Text(), nullable=False),
        sa.Column("raw_data", postgresql.JSONB(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("process_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "collected_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("source_id", "external_id", name="uk_ab_source_item"),
    )
    op.create_index("idx_ab_item_process", "ab_resource_source_item", ["process_status"])

    # ---- ab_audiobook 有声书版本 ----
    op.create_table(
        "ab_audiobook",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "book_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_book.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "edition_id", sa.BigInteger(), sa.ForeignKey("ab_book_edition.id"), nullable=True
        ),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("narrator_id", sa.BigInteger(), sa.ForeignKey("ab_author.id"), nullable=True),
        sa.Column("audio_type", sa.String(length=32), nullable=False, server_default="human"),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("duration_seconds", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("chapter_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cover_url", sa.Text(), nullable=True),
        sa.Column(
            "copyright_status", sa.String(length=32), nullable=False, server_default="UNKNOWN"
        ),
        sa.Column("publish_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "source_id", sa.BigInteger(), sa.ForeignKey("ab_resource_source.id"), nullable=True
        ),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column(
            "metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_id", "external_id", name="uk_ab_audiobook_source"),
    )
    op.create_index("idx_ab_audiobook_book", "ab_audiobook", ["book_id"])
    op.create_index("idx_ab_audiobook_publish", "ab_audiobook", ["publish_status"])
    op.create_index("idx_ab_audiobook_copyright", "ab_audiobook", ["copyright_status"])

    # ---- ab_audio_asset 音频文件（首批仅建表，音频交付走单独授权流程）----
    op.create_table(
        "ab_audio_asset",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("file_name", sa.String(length=255), nullable=True),
        sa.Column("storage_provider", sa.String(length=32), nullable=True),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("format", sa.String(length=32), nullable=True),
        sa.Column("codec", sa.String(length=32), nullable=True),
        sa.Column("bitrate", sa.Integer(), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
        sa.Column("checksum", sa.String(length=128), nullable=True),
        sa.Column("processing_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    # ---- ab_audio_chapter 音频章节 ----
    op.create_table(
        "ab_audio_chapter",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "audiobook_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_audiobook.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chapter_no", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("asset_id", sa.BigInteger(), sa.ForeignKey("ab_audio_asset.id"), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("audiobook_id", "chapter_no", name="uk_ab_chapter_no"),
    )

    # ---- ab_audio_transcript 音频转录文本 ----
    op.create_table(
        "ab_audio_transcript",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "chapter_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_audio_chapter.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="asr"),
        sa.Column(
            "metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("chapter_id", "source", name="uk_ab_transcript_chapter"),
    )

    # ---- ab_license_contract 版权合同 ----
    op.create_table(
        "ab_license_contract",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("contract_no", sa.String(length=128), nullable=False),
        sa.Column("licensor_id", sa.BigInteger(), sa.ForeignKey("ab_publisher.id"), nullable=False),
        sa.Column("contract_file_key", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "territory", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("contract_no", name="uk_ab_contract_no"),
    )
    op.create_index("idx_ab_contract_status", "ab_license_contract", ["status"])

    # ---- ab_license_scope 版权授权范围 ----
    op.create_table(
        "ab_license_scope",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "contract_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_license_contract.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("audiobook_id", sa.BigInteger(), sa.ForeignKey("ab_audiobook.id"), nullable=True),
        sa.Column("right_type", sa.String(length=64), nullable=False),
        sa.Column(
            "allowed_actions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "territory", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("commercial_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sublicensing_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_until", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
    )
    op.create_index("idx_ab_license_audiobook", "ab_license_scope", ["audiobook_id", "status"])
    op.create_index("idx_ab_license_contract", "ab_license_scope", ["contract_id"])

    # ---- ab_user_library 用户书架（user_id 逻辑引用，无 users 表不建外键）----
    op.create_table(
        "ab_user_library",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "audiobook_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_audiobook.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("user_id", "audiobook_id", name="uk_ab_user_library"),
    )

    # ---- ab_play_history 播放记录（首批仅建表）----
    op.create_table(
        "ab_play_history",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "audiobook_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_audiobook.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "chapter_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_audio_chapter.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("played_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "last_played_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_ab_play_history_user", "ab_play_history", ["user_id", sa.text("last_played_at DESC")]
    )

    # ---- ab_sync_job 采集同步作业 ----
    op.create_table(
        "ab_sync_job",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="running"),
        sa.Column("trigger", sa.String(length=20), nullable=False, server_default="manual"),
        sa.Column(
            "started_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "stats", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
    )
    op.create_index("idx_ab_sync_job_started", "ab_sync_job", ["started_at"])

    # ---- ab_sync_config 定期同步配置（单行表，固定 id=1）----
    op.create_table(
        "ab_sync_config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("interval_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("last_run_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_run_status", sa.String(length=20), nullable=True),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute("INSERT INTO ab_sync_config (id, enabled, interval_hours) VALUES (1, false, 24)")

    # ---- ab_review_log 审核与上下架审计 ----
    op.create_table(
        "ab_review_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "audiobook_id",
            sa.BigInteger(),
            sa.ForeignKey("ab_audiobook.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=True),
        sa.Column("operator", sa.String(length=100), nullable=False, server_default="system"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "context", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_ab_review_log_audiobook", "ab_review_log", ["audiobook_id", "id"])

    # ---- seed：50 数据源 + 首批分类（幂等 ON CONFLICT DO NOTHING）----
    source_table = sa.table(
        "ab_resource_source",
        sa.column("source_code", sa.String),
        sa.column("source_name", sa.String),
        sa.column("source_domain", sa.String),
        sa.column("source_type", sa.String),
        sa.column("adapter_type", sa.String),
        sa.column("api_endpoint", sa.Text),
        sa.column("terms_url", sa.Text),
        sa.column("collection_policy", postgresql.JSONB),
        sa.column("enabled", sa.Boolean),
    )
    op.get_bind().execute(
        postgresql.insert(source_table)
        .values(SOURCE_SEED)
        .on_conflict_do_nothing(index_elements=["source_code"])
    )
    category_table = sa.table(
        "ab_category",
        sa.column("name", sa.String),
        sa.column("sort_order", sa.Integer),
    )
    op.get_bind().execute(
        postgresql.insert(category_table)
        .values(CATEGORY_SEED)
        .on_conflict_do_nothing(index_elements=["name"])
    )


def downgrade() -> None:
    op.drop_table("ab_review_log")
    op.drop_table("ab_sync_config")
    op.drop_index("idx_ab_sync_job_started", table_name="ab_sync_job")
    op.drop_table("ab_sync_job")
    op.drop_index("idx_ab_play_history_user", table_name="ab_play_history")
    op.drop_table("ab_play_history")
    op.drop_table("ab_user_library")
    op.drop_index("idx_ab_license_contract", table_name="ab_license_scope")
    op.drop_index("idx_ab_license_audiobook", table_name="ab_license_scope")
    op.drop_table("ab_license_scope")
    op.drop_index("idx_ab_contract_status", table_name="ab_license_contract")
    op.drop_table("ab_license_contract")
    op.drop_table("ab_audio_transcript")
    op.drop_table("ab_audio_chapter")
    op.drop_table("ab_audio_asset")
    op.drop_index("idx_ab_audiobook_copyright", table_name="ab_audiobook")
    op.drop_index("idx_ab_audiobook_publish", table_name="ab_audiobook")
    op.drop_index("idx_ab_audiobook_book", table_name="ab_audiobook")
    op.drop_table("ab_audiobook")
    op.drop_index("idx_ab_item_process", table_name="ab_resource_source_item")
    op.drop_table("ab_resource_source_item")
    op.drop_index("idx_ab_source_type", table_name="ab_resource_source")
    op.drop_table("ab_resource_source")
    op.drop_index("idx_ab_book_author_author", table_name="ab_book_author")
    op.drop_table("ab_book_author")
    op.drop_index("idx_ab_edition_book", table_name="ab_book_edition")
    op.drop_index("idx_ab_edition_isbn", table_name="ab_book_edition")
    op.drop_table("ab_book_edition")
    op.drop_index("idx_ab_book_category", table_name="ab_book")
    op.drop_index("idx_ab_book_title", table_name="ab_book")
    op.drop_table("ab_book")
    op.drop_table("ab_author")
    op.drop_table("ab_publisher")
    op.drop_table("ab_category")
