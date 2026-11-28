"""后台 API 通用 Pydantic Schema：分页响应、统一错误体、登录与任务模型。"""

import datetime as dt
from typing import Literal, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResponse[T](BaseModel):
    """标准分页响应体：PageResponse[T]。"""

    items: list[T]
    total: int = Field(description="符合条件的总记录数")
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class ErrorResponse(BaseModel):
    """统一错误响应体（异常处理器输出）。"""

    code: str
    message: str
    detail: object | None = None


class LoginRequest(BaseModel):
    """管理员登录请求。"""

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    """JWT 登录响应。"""

    access_token: str
    token_type: str = "bearer"
    expires_at: dt.datetime


# ---- 任务管理（T6.3）----


class TaskCreateRequest(BaseModel):
    """新建抓取任务请求。"""

    task_name: str = Field(min_length=1, max_length=200)
    seed_urls: list[str] = Field(min_length=1, max_length=100, description="种子 URL 列表")
    scope: Literal["domain", "host"] = "domain"
    max_depth: int = Field(default=3, ge=0, le=20)
    max_pages: int = Field(default=1000, ge=1, le=1_000_000)
    render_mode: Literal["http", "browser", "auto"] = "auto"
    save_raw: bool = True
    ignore_query_params: list[str] = Field(default_factory=list, max_length=50)


class TaskCreateResponse(BaseModel):
    """新建任务响应。"""

    id: int
    task_name: str
    task_status: str
    normalized_seeds: list[str]


class TaskSummary(BaseModel):
    """任务列表项（含进度百分比）。"""

    id: int
    task_name: str
    task_status: str
    scope: str
    max_depth: int
    max_pages: int
    render_mode: str
    save_raw: bool
    total_urls: int
    crawled_urls: int
    failed_urls: int
    progress_percent: float
    created_at: dt.datetime
    started_at: dt.datetime | None
    completed_at: dt.datetime | None


class DomainStat(BaseModel):
    """任务详情中的域名分布统计。"""

    domain: str
    total: int
    crawled: int
    failed: int


class ErrorStat(BaseModel):
    """任务详情中的失败错误 Top N 聚合。"""

    error_message: str
    count: int


class FetchMethodStat(BaseModel):
    """任务详情中的页面抓取方式（HTTP / Playwright）分布。"""

    fetch_method: str
    count: int


class TaskDetail(TaskSummary):
    """任务详情（含配置、域名分布、错误聚合与抓取方式统计）。"""

    config: dict
    domain_stats: list[DomainStat]
    top_errors: list[ErrorStat]
    fetch_stats: list[FetchMethodStat]


class MessageResponse(BaseModel):
    """操作类接口的统一响应体。"""

    message: str


class TaskLogResponse(BaseModel):
    """任务日志增量拉取响应。"""

    content: str
    next_offset: int
    eof: bool


# ---- URL 队列与页面查询（T6.4）----


class UrlItem(BaseModel):
    """URL 队列表项。"""

    id: int
    url: str
    normalized_url: str
    domain: str
    depth: int
    status: str
    retry_count: int
    source_url: str | None
    last_error: str | None
    created_at: dt.datetime
    scheduled_at: dt.datetime | None
    completed_at: dt.datetime | None


class UrlRetryRequest(BaseModel):
    """批量重试失败 URL 请求。"""

    url_ids: list[int] = Field(min_length=1, max_length=500)


class UrlRetryResponse(BaseModel):
    """批量重试结果。"""

    reset_count: int
    task_status: str
    message: str


class PageSummary(BaseModel):
    """抓取页面列表项。"""

    id: int
    task_id: int
    url: str
    final_url: str
    status_code: int | None
    content_type: str | None
    encoding: str | None
    content_length: int | None
    content_hash: str | None
    compression: str
    fetch_method: str | None
    fetch_duration: int | None
    fetched_at: dt.datetime
    error_message: str | None


class PageLink(BaseModel):
    """页面链接关系（出链/入链）。"""

    page_id: int | None
    url: str
    anchor_text: str | None


class PageDetail(PageSummary):
    """页面详情（含响应头与链接关系）。"""

    is_truncated: bool
    response_headers: dict
    raw_storage_key: str | None
    out_links: list[PageLink]
    in_links: list[PageLink]


class PageRawResponse(BaseModel):
    """原始 HTML 纯文本响应（前端安全预览用源码视图/沙盒）。"""

    page_id: int
    encoding: str | None
    compression: str
    content_hash: str | None
    size: int
    text: str


# ---- 结构化内容与解析队列（T6.5）----


class ContentItem(BaseModel):
    """结构化内容检索结果项。"""

    id: int
    page_id: int
    task_id: int
    final_url: str
    page_type: str
    confidence: float
    title: str | None
    description: str | None
    author: str | None
    publish_time: dt.datetime | None
    language: str | None
    parser_version: str
    parsed_at: dt.datetime


class ContentVersion(ContentItem):
    """单页多版本结构化结果（对比视图用）。"""

    content: str | None
    metadata: dict


class ParseTaskItem(BaseModel):
    """离线解析队列状态项。"""

    id: int
    page_id: int
    final_url: str | None
    parser_type: str
    parser_version: str
    status: str
    retry_count: int
    error_message: str | None
    created_at: dt.datetime
    started_at: dt.datetime | None
    completed_at: dt.datetime | None


class ReparseRequest(BaseModel):
    """批量触发离线重解析请求。"""

    task_id: int | None = None
    page_type: str | None = Field(default=None, max_length=50)
    page_ids: list[int] | None = Field(default=None, min_length=1, max_length=500)
    parser_type: str = Field(default="auto", max_length=50)
    parser_version: str = Field(default="article-v2", min_length=1, max_length=50)


class ReparseResponse(BaseModel):
    """重解析触发结果。"""

    created_count: int
    parser_version: str
    message: str


# ---- 仪表盘统计与系统运维（T6.6）----


class TaskStatusStat(BaseModel):
    """任务状态分布项。"""

    status: str
    count: int


class HourlyStat(BaseModel):
    """按小时聚合的采集趋势项。"""

    hour: int
    count: int


class DailyStat(BaseModel):
    """按天聚合的采集/解析趋势项。"""

    day: str  # YYYY-MM-DD
    pages: int
    contents: int


class PageTypeStat(BaseModel):
    """页面类型分布项。"""

    page_type: str
    count: int


class CasStats(BaseModel):
    """MinIO CAS 去重效果统计。"""

    total_bytes: int  # 原始总字节 SUM(content_length)（解压后）
    unique_hashes: int  # 唯一内容哈希数
    stored_bytes: int  # 唯一对象实际存储字节（gzip 压缩后，仅被引用对象）
    object_count: int  # MinIO blobs/ 对象总数
    orphan_objects: int  # 无引用的孤儿对象数（可被 GC 清理的候选）
    dedup_ratio: float  # 去重率 = 1 - stored_bytes / total_bytes（0~1）


class DashboardStats(BaseModel):
    """仪表盘聚合统计。"""

    tasks: list[TaskStatusStat]
    total_pages: int
    total_contents: int
    today_pages: int
    today_trend: list[HourlyStat]
    daily_trend: list[DailyStat]  # 近 7 日采集/解析量（按天）
    page_types: list[PageTypeStat]  # 页面类型分布
    parse_queue_backlog: int
    parse_running: int
    cas: CasStats


class WorkerStatus(BaseModel):
    """CrawlDispatcher 与 ParseWorker 运行状态。"""

    dispatcher_alive: bool
    dispatcher_running_tasks: int
    crawl_zombies: int  # running 但心跳超时的任务数
    parse_pending: int
    parse_retry: int
    parse_running: int
    parse_completed_1h: int
    parse_rate_per_min: float  # 近 1 小时完成数 / 60
    parse_zombies: int  # running 超 10 分钟的解析任务数


class MaintenanceResult(BaseModel):
    """运维操作结果。"""

    action: str
    affected_count: int
    message: str


class GcRequest(BaseModel):
    """CAS 孤儿对象 GC 请求。retention_hours=0 表示无保留期（仅未引用对象立即纳入清理）。"""

    retention_hours: int = Field(default=24, ge=0, le=720)


class GcResponse(BaseModel):
    """CAS 孤儿对象 GC 结果（preview 与 run 共用）。"""

    orphan_count: int
    referenced_count: int
    total_objects: int
    dry_run: bool
    message: str


class SecurityPolicy(BaseModel):
    """当前生效的安全策略只读视图（供系统运维页展示）。"""

    allowed_schemes: list[str]
    blocked_networks: list[str]  # SSRF 拦截网段（含 IPv4/IPv6）
    ssrf_allowed_hosts: list[str]  # 显式豁免主机名（默认空）
    download_maxsize: int  # 单页下载大小上限（字节）
    robots_obey: bool  # 是否遵循 robots.txt
    playwright_max_contexts: int
    playwright_max_pages_per_context: int
    playwright_navigation_timeout_ms: int
