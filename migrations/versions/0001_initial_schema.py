"""initial schema: crawl_task/crawl_url/crawl_page/crawl_page_link/crawl_parse_task/
crawl_page_content

Revision ID: 0001
Revises:
Create Date: 2026-11-25

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 启用 pg_trgm 扩展（中文标题模糊检索）
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # ---- crawl_task ----
    op.create_table(
        "crawl_task",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("task_name", sa.String(length=200), nullable=False),
        sa.Column("task_status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("scope", sa.String(length=30), nullable=False, server_default="domain"),
        sa.Column("max_depth", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("max_pages", sa.Integer(), nullable=False, server_default="1000"),
        sa.Column("render_mode", sa.String(length=30), nullable=False, server_default="auto"),
        sa.Column("save_raw", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("config", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("total_urls", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("crawled_urls", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("failed_urls", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_crawl_task_status",
        "crawl_task",
        ["task_status"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # ---- crawl_url ----
    op.create_table(
        "crawl_url",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "task_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_task.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("normalized_url", sa.Text(), nullable=False),
        sa.Column("url_hash", sa.String(length=64), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("scheduled_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.UniqueConstraint("task_id", "url_hash", name="uk_crawl_url_task_hash"),
    )
    op.create_index(
        "idx_crawl_url_task_status", "crawl_url", ["task_id", "status", "priority", "id"]
    )
    op.create_index("idx_crawl_url_domain", "crawl_url", ["domain"])

    # ---- crawl_page ----
    op.create_table(
        "crawl_page",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "task_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_task.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "url_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_url.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("final_url", sa.Text(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        sa.Column("encoding", sa.String(length=30), nullable=True),
        sa.Column("content_length", sa.BigInteger(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("compression", sa.String(length=16), nullable=False, server_default="gzip"),
        sa.Column("raw_storage_key", sa.Text(), nullable=True),
        sa.Column("is_truncated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("response_headers", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("fetch_method", sa.String(length=30), nullable=True),
        sa.Column("fetch_duration", sa.Integer(), nullable=True),
        sa.Column(
            "fetched_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("idx_crawl_page_url", "crawl_page", ["url_id", "fetched_at"])
    op.create_index("idx_crawl_page_hash", "crawl_page", ["content_hash"])
    op.create_index("idx_crawl_page_task", "crawl_page", ["task_id", "fetched_at"])

    # ---- crawl_page_link ----
    op.create_table(
        "crawl_page_link",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "source_page_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_page.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_url_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_url.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("anchor_text", sa.Text(), nullable=True),
        sa.Column("link_type", sa.String(length=30), nullable=True, server_default="normal"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_page_id", "target_url_id", name="uk_page_link"),
    )
    op.create_index("idx_page_link_target", "crawl_page_link", ["target_url_id"])

    # ---- crawl_parse_task ----
    op.create_table(
        "crawl_parse_task",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "page_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_page.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("parser_type", sa.String(length=50), nullable=False, server_default="auto"),
        sa.Column("parser_version", sa.String(length=50), nullable=False, server_default="v1"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "page_id", "parser_type", "parser_version", name="uk_parse_task_page_ver"
        ),
    )
    # 部分索引：仅覆盖待消费任务
    op.create_index(
        "idx_parse_task_pending",
        "crawl_parse_task",
        ["status", "id"],
        postgresql_where=sa.text("status IN ('pending', 'retry')"),
    )

    # ---- crawl_page_content ----
    op.create_table(
        "crawl_page_content",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "page_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_page.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_type", sa.String(length=50), nullable=False, server_default="unknown"),
        sa.Column("confidence", sa.REAL(), nullable=False, server_default="1.0"),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("author", sa.String(length=255), nullable=True),
        sa.Column("publish_time", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("language", sa.String(length=30), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("parser_version", sa.String(length=50), nullable=False),
        sa.Column(
            "parsed_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("page_id", "parser_version", name="uk_page_parser_version"),
    )
    op.create_index("idx_page_content_type", "crawl_page_content", ["page_type"])
    op.create_index(
        "idx_page_content_title_trgm",
        "crawl_page_content",
        ["title"],
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("idx_page_content_title_trgm", table_name="crawl_page_content")
    op.drop_index("idx_page_content_type", table_name="crawl_page_content")
    op.drop_table("crawl_page_content")

    op.drop_index("idx_parse_task_pending", table_name="crawl_parse_task")
    op.drop_table("crawl_parse_task")

    op.drop_index("idx_page_link_target", table_name="crawl_page_link")
    op.drop_table("crawl_page_link")

    op.drop_index("idx_crawl_page_task", table_name="crawl_page")
    op.drop_index("idx_crawl_page_hash", table_name="crawl_page")
    op.drop_index("idx_crawl_page_url", table_name="crawl_page")
    op.drop_table("crawl_page")

    op.drop_index("idx_crawl_url_domain", table_name="crawl_url")
    op.drop_index("idx_crawl_url_task_status", table_name="crawl_url")
    op.drop_table("crawl_url")

    op.drop_index("idx_crawl_task_status", table_name="crawl_task")
    op.drop_table("crawl_task")
