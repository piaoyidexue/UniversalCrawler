"""SQLAlchemy ORM 表定义：任务、URL、抓取记录、链接关系、解析任务与结构化内容。

所有业务表使用 BIGINT 主键，时间统一使用 TIMESTAMPTZ（`TIMESTAMP(timezone=True)`）。
"""

import datetime as dt

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """ORM 基类。"""


class CrawlTask(Base):
    """抓取任务表。"""

    __tablename__ = "crawl_task"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_name: Mapped[str] = mapped_column(String(200), nullable=False)
    task_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    scope: Mapped[str] = mapped_column(String(30), nullable=False, default="domain")
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    max_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    render_mode: Mapped[str] = mapped_column(String(30), nullable=False, default="auto")
    save_raw: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    total_urls: Mapped[int] = mapped_column(default=0)
    crawled_urls: Mapped[int] = mapped_column(default=0)
    failed_urls: Mapped[int] = mapped_column(default=0)
    # ---- CrawlDispatcher 控制字段（T6.2）----
    control_signal: Mapped[str | None] = mapped_column(String(20))
    worker_pid: Mapped[int | None] = mapped_column(Integer)
    heartbeat_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # 任务级最新异常摘要（终态 failed 时必有，详见 crawl_task_error 流水）
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("idx_crawl_task_status", "task_status", postgresql_where=deleted_at.is_(None)),
    )


class CrawlUrl(Base):
    """URL 队列表：任务级规范化去重审计与状态快照。"""

    __tablename__ = "crawl_url"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_task.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_url: Mapped[str] = mapped_column(Text, nullable=False)
    url_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), nullable=False)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    scheduled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("task_id", "url_hash", name="uk_crawl_url_task_hash"),
        Index("idx_crawl_url_task_status", "task_id", "status", "priority", "id"),
        Index("idx_crawl_url_domain", "domain"),
    )


class CrawlPage(Base):
    """抓取记录表：记录真实落地态（final_url / encoding / fetch_method / compression）。"""

    __tablename__ = "crawl_page"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_task.id", ondelete="CASCADE"), nullable=False
    )
    url_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_url.id", ondelete="CASCADE"), nullable=False
    )
    final_url: Mapped[str] = mapped_column(Text, nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(255))
    encoding: Mapped[str | None] = mapped_column(String(30))
    content_length: Mapped[int | None]
    content_hash: Mapped[str | None] = mapped_column(String(64))
    compression: Mapped[str] = mapped_column(String(16), nullable=False, default="gzip")
    raw_storage_key: Mapped[str | None] = mapped_column(Text)
    is_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    response_headers: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    fetch_method: Mapped[str | None] = mapped_column(String(30))
    fetch_duration: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    error_message: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("idx_crawl_page_url", "url_id", "fetched_at"),
        Index("idx_crawl_page_hash", "content_hash"),
        Index("idx_crawl_page_task", "task_id", "fetched_at"),
        # 仪表盘聚合（T6.6）：今日采集趋势与 GC 引用收集
        Index("idx_crawl_page_fetched", "fetched_at"),
        Index(
            "idx_crawl_page_raw_key",
            "raw_storage_key",
            postgresql_where=raw_storage_key.is_not(None),
        ),
    )


class CrawlPageLink(Base):
    """页面链接关系表。"""

    __tablename__ = "crawl_page_link"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_page_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_page.id", ondelete="CASCADE"), nullable=False
    )
    target_url_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_url.id", ondelete="CASCADE"), nullable=False
    )
    anchor_text: Mapped[str | None] = mapped_column(Text)
    link_type: Mapped[str] = mapped_column(String(30), default="normal")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_page_id", "target_url_id", name="uk_page_link"),
        Index("idx_page_link_target", "target_url_id"),
    )


class CrawlParseTask(Base):
    """解析任务表：离线 ParseWorker 的消费队列。"""

    __tablename__ = "crawl_parse_task"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    page_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_page.id", ondelete="CASCADE"), nullable=False
    )
    parser_type: Mapped[str] = mapped_column(String(50), nullable=False, default="auto")
    parser_version: Mapped[str] = mapped_column(String(50), nullable=False, default="v1")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("page_id", "parser_type", "parser_version", name="uk_parse_task_page_ver"),
        # 部分索引：仅覆盖待消费任务，加速 SKIP LOCKED 扫描
        Index(
            "idx_parse_task_pending",
            "status",
            "id",
            postgresql_where=status.in_(["pending", "retry"]),
        ),
        # 仪表盘聚合（T6.6）：近 1 小时解析速率
        Index(
            "idx_parse_task_completed",
            "completed_at",
            postgresql_where=status == "completed",
        ),
    )


class CrawlPageContent(Base):
    """页面结构化内容表：允许同一页面共存多个 parser_version。"""

    __tablename__ = "crawl_page_content"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    page_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_page.id", ondelete="CASCADE"), nullable=False
    )
    page_type: Mapped[str] = mapped_column(String(50), nullable=False, default="unknown")
    confidence: Mapped[float] = mapped_column(nullable=False, default=1.0)
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(255))
    publish_time: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    language: Mapped[str | None] = mapped_column(String(30))
    # 列名保持 "metadata"（对齐 README 表设计），属性名避开 DeclarativeBase.metadata
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    parser_version: Mapped[str] = mapped_column(String(50), nullable=False)
    parsed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("page_id", "parser_version", name="uk_page_parser_version"),
        Index("idx_page_content_type", "page_type"),
        Index("idx_page_content_parsed_at", "parsed_at"),
        # 中文标题模糊检索使用 pg_trgm，不用对中文无效的 to_tsvector
        Index(
            "idx_page_content_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )


class CrawlSchedule(Base):
    """调度计划表（M7 自主调度）：任务模板 + interval/cron 触发规则。"""

    __tablename__ = "crawl_schedule"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    schedule_type: Mapped[str] = mapped_column(String(20), nullable=False)
    interval_seconds: Mapped[int | None] = mapped_column(Integer)
    cron_expr: Mapped[str | None] = mapped_column(String(100))
    # 任务模板：seed_urls/scope/max_depth/max_pages/render_mode/save_raw/ignore_query_params
    task_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_task_id: Mapped[int | None] = mapped_column(Integer)
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # 到期领取扫描（enabled + next_run_at），排除软删除
        Index(
            "idx_schedule_due",
            "enabled",
            "next_run_at",
            postgresql_where=deleted_at.is_(None),
        ),
    )


class CrawlScheduleRun(Base):
    """调度执行历史表（M7）：每次触发/跳过记录与产生的任务。"""

    __tablename__ = "crawl_schedule_run"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    schedule_id: Mapped[int] = mapped_column(
        ForeignKey("crawl_schedule.id", ondelete="CASCADE"), nullable=False
    )
    triggered_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    task_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("idx_schedule_run_schedule", "schedule_id", "triggered_at"),)


class CrawlTaskError(Base):
    """任务异常事件流水表：记录任务全生命周期异常（分发/抓取/解析/调度）。

    - task_id 可空：调度触发失败等场景尚无对应任务；
    - context 存结构化上下文（url、page_id、exit_code 等），便于排查定位。
    """

    __tablename__ = "crawl_task_error"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("crawl_task.id", ondelete="CASCADE"), nullable=True
    )
    stage: Mapped[str] = mapped_column(String(30), nullable=False)
    error_type: Mapped[str] = mapped_column(String(50), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_task_error_task", "task_id", "id"),
        Index("idx_task_error_stage", "stage", "created_at"),
    )
