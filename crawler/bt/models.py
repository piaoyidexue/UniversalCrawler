"""BT 资源发现业务数据模型（bt_* 表）。

设计约定（沿用 res_*/ab_* 模式）：
- bt_ 前缀避免共享库裸名冲突；主键 BigInteger Identity（迁移层）；
- 无 users 表：不建 user_id 外键；bt_config 单行状态表（固定 id=1）；
- 资源身份（info_hash_v1/v2）与来源（bt_resource_source）、观测
  （bt_resource_observation）分离；v1/v2 各自部分唯一索引（NULL 不参与唯一约束）；
- bt_metadata_task 为元数据获取队列：同一资源至多一个活跃任务（部分唯一索引）。
"""

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from crawler.models.tables import Base


class BtResource(Base):
    """资源索引主表（info_hash 去重；blocked = 合规封锁，全链路拦截）。"""

    __tablename__ = "bt_resource"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    info_hash_v1: Mapped[str | None] = mapped_column(String(40))
    # v2 multihash 全文：1220 前缀 + 64 位 sha256 hex
    info_hash_v2: Mapped[str | None] = mapped_column(String(68))
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    name_norm: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    total_size: Mapped[int | None] = mapped_column(BigInteger)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    piece_length: Mapped[int | None] = mapped_column(BigInteger)
    metadata_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    alive_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    category: Mapped[str] = mapped_column(String(16), nullable=False, default="其他")
    last_seeders: Mapped[int | None] = mapped_column(Integer)
    last_leechers: Mapped[int | None] = mapped_column(Integer)
    last_observed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extra: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    first_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index(
            "uk_bt_resource_v1",
            "info_hash_v1",
            unique=True,
            postgresql_where=text("info_hash_v1 IS NOT NULL"),
        ),
        Index(
            "uk_bt_resource_v2",
            "info_hash_v2",
            unique=True,
            postgresql_where=text("info_hash_v2 IS NOT NULL"),
        ),
        Index("idx_bt_resource_meta", "metadata_status", "alive_status"),
        Index("idx_bt_resource_category", "category"),
        Index("idx_bt_resource_seen", "last_seen_at"),
    )


class BtResourceFile(Base):
    """资源文件清单（元数据获取成功后整体替换）。"""

    __tablename__ = "bt_resource_file"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("bt_resource.id", ondelete="CASCADE"), nullable=False
    )
    file_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("resource_id", "file_index", name="uk_bt_resource_file_idx"),
        Index("idx_bt_resource_file_resource", "resource_id"),
    )


class BtSource(Base):
    """数据源台账（rss / torznab / manual；熔断字段沿用 res_source 模式）。"""

    __tablename__ = "bt_source"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_code: Mapped[str] = mapped_column(String(64), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    channel_type: Mapped[str] = mapped_column(String(32), nullable=False, default="rss")
    adapter_type: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    endpoint: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    collect_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1440)
    last_collect_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    total_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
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
        UniqueConstraint("source_code", name="uk_bt_source_code"),
        Index("idx_bt_source_channel", "channel_type", "enabled"),
    )


class BtResourceSource(Base):
    """资源-来源溯源（手工提交 source_id 为空；raw_ref 区分同源多条发现）。"""

    __tablename__ = "bt_resource_source"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("bt_resource.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[int | None] = mapped_column(ForeignKey("bt_source.id", ondelete="SET NULL"))
    magnet_uri: Mapped[str] = mapped_column(Text, nullable=False)
    raw_ref: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    discovered_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("resource_id", "raw_ref", name="uk_bt_resource_source_ref"),
        Index("idx_bt_resource_source_source", "source_id"),
    )


class BtMetadataTask(Base):
    """元数据获取任务队列（BtWorker SKIP LOCKED 消费；同资源至多一个活跃任务）。"""

    __tablename__ = "bt_metadata_task"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("bt_resource.id", ondelete="CASCADE"), nullable=False
    )
    magnet_uri: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_bt_metadata_task_status", "status", "id"),
        Index("idx_bt_metadata_task_resource", "resource_id"),
        Index(
            "uk_bt_metadata_task_active",
            "resource_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'running', 'retry')"),
        ),
    )


class BtResourceObservation(Base):
    """资源网络观测历史（元数据获取时顺带记录 Peer 数；来源与时间必须留痕）。"""

    __tablename__ = "bt_resource_observation"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("bt_resource.id", ondelete="CASCADE"), nullable=False
    )
    seeders: Mapped[int | None] = mapped_column(Integer)
    leechers: Mapped[int | None] = mapped_column(Integer)
    peer_count: Mapped[int | None] = mapped_column(Integer)
    observer: Mapped[str] = mapped_column(String(32), nullable=False, default="libtorrent")
    checked_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_bt_observation_resource_time", "resource_id", text("checked_at DESC")),
    )


class BtCollectJob(Base):
    """采集作业历史（仿 res_collect_job）。"""

    __tablename__ = "bt_collect_job"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    found_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    started_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("idx_bt_collect_job_started", "started_at"),)


class BtConfig(Base):
    """BT 模块全局配置（单行表，固定 id=1）。"""

    __tablename__ = "bt_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collect_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    collect_interval_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    metadata_timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    max_concurrent_tasks: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    last_run_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # ---- DHT 网络观测（BEP 5 / BEP 51）----
    dht_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dht_node_budget: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    dht_sample_batch: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    dht_request_delay_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    dht_cycle_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    dht_bootstrap_nodes: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="router.bittorrent.com:6881,dht.transmissionbt.com:6881,router.utorrent.com:6881",
    )
    last_dht_run_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BtDhtNode(Base):
    """DHT 节点台账（(ip,port) 唯一；Node ID 学到后回填，部分唯一索引）。

    bep51_support 三态：yes=采样成功过；no=连续超时达阈值（统计性不支持）；
    unknown=尚未探测或仅偶发超时。不支持 ≠ 没有资源，仅停止高频采样。
    """

    __tablename__ = "bt_dht_node"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    node_id: Mapped[str | None] = mapped_column(String(40))
    ip: Mapped[str] = mapped_column(String(45), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    bep51_support: Mapped[str] = mapped_column(String(8), nullable=False, default="unknown")
    sample_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=1800)
    num_infohashes: Mapped[int | None] = mapped_column(Integer)
    last_sample_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    next_sample_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    timeout_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hash_yield: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("ip", "port", name="uk_bt_dht_node_endpoint"),
        Index(
            "uk_bt_dht_node_id",
            "node_id",
            unique=True,
            postgresql_where=text("node_id IS NOT NULL"),
        ),
        Index("idx_bt_dht_node_due", "next_sample_at", "bep51_support"),
        Index("idx_bt_dht_node_seen", "last_seen_at"),
    )


class BtDhtInfohash(Base):
    """BEP 51 样本目录（与资源主表分离；promoted 标记已入册解析）。"""

    __tablename__ = "bt_dht_infohash"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    info_hash: Mapped[str] = mapped_column(String(40), nullable=False)
    seen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    node_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    promoted_resource_id: Mapped[int | None] = mapped_column(
        ForeignKey("bt_resource.id", ondelete="SET NULL")
    )
    promoted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("info_hash", name="uk_bt_dht_infohash"),
        Index("idx_bt_dht_infohash_seen", "last_seen_at"),
        Index("idx_bt_dht_infohash_count", "seen_count"),
    )


class BtDhtObservation(Base):
    """采样留痕：哪个节点、何时、节点当时声称保存多少条（覆盖率/历史分析依据）。"""

    __tablename__ = "bt_dht_observation"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    info_hash: Mapped[str] = mapped_column(
        ForeignKey("bt_dht_infohash.info_hash", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[int] = mapped_column(
        ForeignKey("bt_dht_node.id", ondelete="CASCADE"), nullable=False
    )
    num_at_sample: Mapped[int | None] = mapped_column(Integer)
    observed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_bt_dht_obs_hash_time", "info_hash", text("observed_at DESC")),
        Index("idx_bt_dht_obs_time", "observed_at"),
    )
