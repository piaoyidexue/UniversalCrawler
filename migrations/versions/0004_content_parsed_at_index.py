"""content parsed_at index for 7-day trend

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-25

为 T6.8 仪表盘"近 7 日解析量趋势"聚合查询添加索引：
- crawl_page_content.parsed_at：按天聚合解析完成量。
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("idx_page_content_parsed_at", "crawl_page_content", ["parsed_at"])


def downgrade() -> None:
    op.drop_index("idx_page_content_parsed_at", table_name="crawl_page_content")
