"""dashboard indexes: fetched_at / raw_storage_key / parse completed_at

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-25

为 T6.6 仪表盘统计与运维 API 的聚合查询添加索引，避免全表慢扫描：
- crawl_page.fetched_at：今日采集趋势按小时聚合；
- crawl_page.raw_storage_key：GC 孤儿对象比对时收集已引用 key；
- crawl_parse_task.completed_at（status='completed' 部分索引）：近 1 小时解析速率。
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("idx_crawl_page_fetched", "crawl_page", ["fetched_at"])
    op.create_index(
        "idx_crawl_page_raw_key",
        "crawl_page",
        ["raw_storage_key"],
        postgresql_where="raw_storage_key IS NOT NULL",
    )
    op.create_index(
        "idx_parse_task_completed",
        "crawl_parse_task",
        ["completed_at"],
        postgresql_where="status = 'completed'",
    )


def downgrade() -> None:
    op.drop_index("idx_parse_task_completed", table_name="crawl_parse_task")
    op.drop_index("idx_crawl_page_raw_key", table_name="crawl_page")
    op.drop_index("idx_crawl_page_fetched", table_name="crawl_page")
