"""资源发现管理 API Pydantic Schema（res_* 域独立）。"""

import datetime as dt

from pydantic import BaseModel, Field

# ---- 数据源台账 ----


class ResSourceItem(BaseModel):
    id: int
    source_code: str
    source_name: str
    channel_type: str
    adapter_type: str
    endpoint: str | None
    config: dict
    credentials_ref: str | None
    # None = 无需凭据；True/False = 凭据环境变量是否齐备
    credentials_ready: bool | None = None
    enabled: bool
    priority: int
    collect_interval_minutes: int
    last_collect_at: dt.datetime | None
    total_found: int
    success_rate: float
    fail_streak: int
    circuit_open_until: dt.datetime | None
    terms_note: str | None
    created_at: dt.datetime
    updated_at: dt.datetime


class ResSourceCreateRequest(BaseModel):
    source_code: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    source_name: str = Field(min_length=1, max_length=255)
    channel_type: str = Field(max_length=32)
    adapter_type: str = Field(default="manual", max_length=32)
    endpoint: str | None = None
    config: dict = Field(default_factory=dict)
    credentials_ref: str | None = Field(default=None, max_length=255)
    enabled: bool = False
    priority: int = Field(default=5, ge=1, le=10)
    collect_interval_minutes: int = Field(default=1440, ge=5)
    terms_note: str | None = None


class ResSourceUpdateRequest(BaseModel):
    source_name: str | None = Field(default=None, min_length=1, max_length=255)
    endpoint: str | None = None
    config: dict | None = None
    credentials_ref: str | None = Field(default=None, max_length=255)
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=10)
    collect_interval_minutes: int | None = Field(default=None, ge=5)
    terms_note: str | None = None


class ResCollectJobItem(BaseModel):
    id: int
    source_id: int | None
    trigger: str
    status: str
    found_count: int
    new_count: int
    blocked_count: int
    started_at: dt.datetime
    finished_at: dt.datetime | None
    error_message: str | None


# ---- 资源索引 ----


class ResResourceItem(BaseModel):
    id: int
    title: str
    platform: str
    share_url: str
    access_code: str | None
    category: str
    quality_score: int
    alive_status: str
    last_checked_at: dt.datetime | None
    publish_time: dt.datetime | None
    first_seen_at: dt.datetime
    last_seen_at: dt.datetime
    source_count: int
    blocked: bool


class ResTraceItem(BaseModel):
    source_id: int
    source_code: str
    source_name: str
    channel_type: str
    raw_ref: str
    found_at: dt.datetime


class ResResourceDetail(ResResourceItem):
    fingerprint: str
    extra: dict
    traces: list[ResTraceItem]


class ResBlockRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


# ---- 下架审核 ----


class ResTakedownItem(BaseModel):
    id: int
    url: str
    resource_id: int | None
    reason: str
    contact: str | None
    status: str
    handler_note: str | None
    handled_at: dt.datetime | None
    created_at: dt.datetime


class ResTakedownHandleRequest(BaseModel):
    # accept 必填（路由层校验）；reject 可选
    handler_note: str | None = Field(default=None, max_length=2000)


# ---- 全局配置 ----


class ResConfigItem(BaseModel):
    realtime_enabled: bool
    plugin_timeout_ms: int
    alive_interval_hours: int
    public_daily_quota: int
    updated_at: dt.datetime | None = None


class ResConfigRequest(BaseModel):
    realtime_enabled: bool | None = None
    plugin_timeout_ms: int | None = Field(default=None, ge=500, le=30000)
    alive_interval_hours: int | None = Field(default=None, ge=1, le=720)
    public_daily_quota: int | None = Field(default=None, ge=0, le=100000)
