"""情报处理任务队列 intel_process_task（Java↔Python 协调，PG SKIP LOCKED）。

job_type=extract：parse_worker 解析出情报类页面后入队，intel_worker 做
实体关联/画像/信号落库；job_type=match：Java 经内部 API 入队，intel_worker
执行获客活动匹配评分并回写 lead_campaign.match_status。
(job_type, page_id) 唯一索引保证同一页面 extract 任务幂等（match 任务
page_id 为 NULL，PostgreSQL NULL 互不冲突，允许重复匹配）。

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intel_process_task",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        # extract|match
        sa.Column("job_type", sa.String(length=16), nullable=False),
        sa.Column("page_id", sa.BigInteger(), nullable=True),
        sa.Column("campaign_id", sa.BigInteger(), nullable=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        # pending|running|completed|failed
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.UniqueConstraint("job_type", "page_id", name="uk_intel_job_page"),
    )
    op.create_index("idx_intel_job_status", "intel_process_task", ["status", "job_type"])
    op.create_index("idx_intel_job_campaign", "intel_process_task", ["campaign_id"])


def downgrade() -> None:
    op.drop_table("intel_process_task")
