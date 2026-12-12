"""资源发现业务数据模型（res_* 表）。

设计约定（沿用 ab_* 模式）：
- res_ 前缀避免共享库裸名冲突；主键 BigInteger Identity；
- 无 users 表：下架请求联系人为自由文本，不建外键；
- res_config 单行状态表（固定 id=1）；
- fingerprint 为归一化分享 URL 的 sha256，是全局去重键。
"""

import datetime as dt

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from crawler.models.tables import Base


class ResSource(Base):
    """数据源台账（12 类渠道；manual = 仅登记无采集器）。"""

    __tablename__ = "res_source"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_code: Mapped[str] = mapped_column(String(64), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    channel_type: Mapped[str] = mapped_column(String(32), nullable=False)
    adapter_type: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    endpoint: Mapped[str | None] = mapped_column(Text)
    # 渠道配置：channels/subreddits/queries/feed_url/search_url_template 等
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 凭据环境变量名（如 RES_TG_API_ID），secrets 不落库
    credentials_ref: Mapped[str | None] = mapped_column(String(255))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    collect_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1440)
    last_collect_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    total_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # 熔断：连续失败计数与冷却截止时间
    fail_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    circuit_open_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    terms_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_code", name="uk_res_source_code"),
        Index("idx_res_source_channel", "channel_type", "enabled"),
    )


class ResResource(Base):
    """资源索引主表（fingerprint 全局去重；blocked = 下架封锁）。"""

    __tablename__ = "res_resource"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    title_norm: Mapped[str] = mapped_column(String(500), nullable=False)
    platform: Mapped[str] = mapped_column(String(16), nullable=False, default="other")
    share_url: Mapped[str] = mapped_column(Text, nullable=False)
    access_code: Mapped[str | None] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="其他")
    quality_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    alive_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    last_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    publish_time: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extra: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("fingerprint", name="uk_res_resource_fp"),
        Index("idx_res_resource_platform", "platform", "alive_status"),
        Index("idx_res_resource_category", "category"),
        Index("idx_res_resource_seen", "last_seen_at"),
        Index("idx_res_resource_check", "alive_status", "last_checked_at"),
    )


class ResResourceSource(Base):
    """资源-来源溯源（多对多；同一资源被多源发现各记一行）。"""

    __tablename__ = "res_resource_source"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("res_resource.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("res_source.id", ondelete="CASCADE"), nullable=False
    )
    # 原始位置：Telegram 消息 ID / 帖子 URL / README 路径等
    raw_ref: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    found_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("resource_id", "source_id", "raw_ref", name="uk_res_resource_source"),
        Index("idx_res_resource_source_source", "source_id"),
    )


class ResCollectJob(Base):
    """采集作业历史（仿 ab_sync_job）。"""

    __tablename__ = "res_collect_job"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("res_source.id", ondelete="SET NULL"))
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    found_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("idx_res_collect_job_started", "started_at"),)


class ResTakedown(Base):
    """通知-下架请求（公开提交 → 管理员审核）。"""

    __tablename__ = "res_takedown"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    resource_id: Mapped[int | None] = mapped_column(
        ForeignKey("res_resource.id", ondelete="SET NULL")
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    contact: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    handler_note: Mapped[str | None] = mapped_column(Text)
    handled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("idx_res_takedown_status", "status", "id"),)


class ResBlocklist(Base):
    """封锁名单（下架 accepted 写入；采集入口前置拦截防复活）。"""

    __tablename__ = "res_blocklist"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    title_pattern: Mapped[str | None] = mapped_column(String(500))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("fingerprint", name="uk_res_blocklist_fp"),)


class ResSearchCache(Base):
    """实时聚合搜索缓存（query_hash 唯一，TTL 由 expires_at 控制）。"""

    __tablename__ = "res_search_cache"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    query_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    results: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (UniqueConstraint("query_hash", name="uk_res_search_cache_qh"),)


class ResConfig(Base):
    """资源发现全局配置（单行表，固定 id=1）。"""

    __tablename__ = "res_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    realtime_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    plugin_timeout_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=4000)
    alive_interval_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    public_daily_quota: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
