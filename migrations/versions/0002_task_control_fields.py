"""task control fields: crawl_task + control_signal/worker_pid/heartbeat_at

供 CrawlDispatcher 调度器使用：
- control_signal：API 写入的控制信号（pause/cancel），dispatcher 消费后置 NULL；
- worker_pid：当前执行该任务的采集子进程 PID；
- heartbeat_at：dispatcher 周期刷新的心跳时间戳（僵尸任务检测）。

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-25

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("crawl_task", sa.Column("control_signal", sa.String(length=20), nullable=True))
    op.add_column("crawl_task", sa.Column("worker_pid", sa.Integer(), nullable=True))
    op.add_column(
        "crawl_task", sa.Column("heartbeat_at", sa.TIMESTAMP(timezone=True), nullable=True)
    )
    # dispatcher 领取 pending 任务时的扫描索引（pending 任务数量远小于全表）
    op.create_index(
        "idx_crawl_task_pending",
        "crawl_task",
        ["task_status", "id"],
        postgresql_where=sa.text("deleted_at IS NULL AND task_status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("idx_crawl_task_pending", table_name="crawl_task")
    op.drop_column("crawl_task", "heartbeat_at")
    op.drop_column("crawl_task", "worker_pid")
    op.drop_column("crawl_task", "control_signal")
