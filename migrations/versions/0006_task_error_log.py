"""task error log for full-lifecycle exception tracking

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-03

任务全生命周期异常记录：
- crawl_task_error：任务异常事件流水（dispatcher 拉起/崩溃、抓取 pipeline、
  离线解析、调度触发失败等），task_id 可空（调度失败等尚无任务时）；
- crawl_task.last_error：任务级最新异常摘要（终态 failed 时必有）。
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crawl_task_error",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column(
            "task_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_task.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("stage", sa.String(30), nullable=False),
        sa.Column("error_type", sa.String(50), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "context",
            JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("idx_task_error_task", "crawl_task_error", ["task_id", "id"])
    op.create_index("idx_task_error_stage", "crawl_task_error", ["stage", "created_at"])
    op.add_column(
        "crawl_task",
        sa.Column("last_error", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("crawl_task", "last_error")
    op.drop_index("idx_task_error_stage", table_name="crawl_task_error")
    op.drop_index("idx_task_error_task", table_name="crawl_task_error")
    op.drop_table("crawl_task_error")
