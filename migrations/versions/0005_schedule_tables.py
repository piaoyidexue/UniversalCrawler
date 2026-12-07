"""schedule tables for autonomous crawl scheduling

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-28

后台自主调度能力（M7）：
- crawl_schedule：调度计划（任务模板 + interval/cron 触发规则 + 下次运行时间）；
- crawl_schedule_run：每次触发/跳过的执行历史（关联产生的抓取任务）。
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crawl_schedule",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("schedule_type", sa.String(20), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=True),
        sa.Column("cron_expr", sa.String(100), nullable=True),
        sa.Column(
            "task_config",
            JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_task_id", sa.BigInteger(), nullable=True),
        sa.Column("run_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_schedule_due",
        "crawl_schedule",
        ["enabled", "next_run_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "crawl_schedule_run",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column(
            "schedule_id",
            sa.BigInteger(),
            sa.ForeignKey("crawl_schedule.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "triggered_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("task_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index(
        "idx_schedule_run_schedule", "crawl_schedule_run", ["schedule_id", "triggered_at"]
    )


def downgrade() -> None:
    op.drop_index("idx_schedule_run_schedule", table_name="crawl_schedule_run")
    op.drop_table("crawl_schedule_run")
    op.drop_index("idx_schedule_due", table_name="crawl_schedule")
    op.drop_table("crawl_schedule")
