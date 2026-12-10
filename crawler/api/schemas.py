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


class JsonApiConfig(BaseModel):
    """通用 JSON API 采集配置（声明后走 JsonApiSpider/JsonApiParser，无需新写代码）。

    覆盖常见 JSON 接口形态：
    - 分页：page_param（页码递增）或 none（单页）；
    - 列表定位：`list_path` 点分隔路径（如 `data.item`）指向条目数组；
    - 翻页终止：`total_path`（如 `data.numFound`）计算总页数；缺省时以空列表页终止；
    - 详情扩散（可选）：`detail_url_template` 以条目字段占位符（如 `https://host/x/{id}.json`）
      产详情页请求，模板域名必须属于种子域名（API 层校验）。
    """

    pagination: Literal["page_param", "none"] = "none"
    page_param: str = Field(default="page", min_length=1, max_length=20)
    page_size_param: str = Field(default="size", max_length=20, description="空串表示不加每页参数")
    page_size: int = Field(default=20, ge=1, le=500)
    list_path: str = Field(default="data", min_length=1, max_length=200)
    total_path: str | None = Field(default=None, min_length=1, max_length=200)
    detail_url_template: str | None = Field(default=None, min_length=1, max_length=2000)
    ok_code: str = Field(default="0000", min_length=1, max_length=50)


class TaskCreateRequest(BaseModel):
    """新建抓取任务请求。"""

    task_name: str = Field(min_length=1, max_length=200)
    seed_urls: list[str] = Field(
        min_length=1, max_length=10_000, description="种子 URL 列表（批量全量采集场景可上万）"
    )
    scope: Literal["domain", "host"] = "domain"
    max_depth: int = Field(default=3, ge=0, le=20)
    max_pages: int = Field(default=1000, ge=1, le=1_000_000)
    render_mode: Literal["http", "browser", "auto"] = "auto"
    save_raw: bool = True
    ignore_query_params: list[str] = Field(default_factory=list, max_length=50)
    json_api_config: JsonApiConfig | None = Field(
        default=None, description="通用 JSON API 采集配置（声明后走 JsonApiSpider，免写专用代码）"
    )
    parse_hint: str | None = Field(
        default=None,
        max_length=50,
        description="解析提示（如 company_site）：离线解析直通分派专用解析器，缺省 auto",
    )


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
    last_error: str | None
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


class TaskErrorItem(BaseModel):
    """任务异常事件流水项（crawl_task_error）。"""

    id: int
    task_id: int | None
    stage: str
    error_type: str
    message: str
    context: dict
    created_at: dt.datetime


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


# ---- 自主调度（M7）----


class ScheduleTaskConfig(BaseModel):
    """调度计划的任务模板（不含任务名，触发时自动命名）。"""

    seed_urls: list[str] = Field(
        min_length=1, max_length=10_000, description="种子 URL 列表（批量全量采集场景可上万）"
    )
    scope: Literal["domain", "host"] = "domain"
    max_depth: int = Field(default=3, ge=0, le=20)
    max_pages: int = Field(default=1000, ge=1, le=1_000_000)
    render_mode: Literal["http", "browser", "auto"] = "auto"
    save_raw: bool = True
    ignore_query_params: list[str] = Field(default_factory=list, max_length=50)
    json_api_config: JsonApiConfig | None = Field(
        default=None, description="通用 JSON API 采集配置（声明后走 JsonApiSpider，免写专用代码）"
    )
    parse_hint: str | None = Field(
        default=None,
        max_length=50,
        description="解析提示（如 company_site）：离线解析直通分派专用解析器，缺省 auto",
    )


class ScheduleCreateRequest(BaseModel):
    """新建/更新调度计划请求。"""

    name: str = Field(min_length=1, max_length=200)
    schedule_type: Literal["interval", "cron"]
    interval_seconds: int | None = Field(default=None, ge=60, le=31_536_000)
    cron_expr: str | None = Field(default=None, min_length=1, max_length=100)
    task_config: ScheduleTaskConfig


class ScheduleItem(BaseModel):
    """调度计划列表/详情项。"""

    id: int
    name: str
    schedule_type: str
    interval_seconds: int | None
    cron_expr: str | None
    task_config: dict
    enabled: bool
    next_run_at: dt.datetime
    last_run_at: dt.datetime | None
    last_task_id: int | None
    last_task_status: str | None  # 上次触发任务状态（LEFT JOIN 展示）
    run_count: int
    created_at: dt.datetime


class ScheduleCreateResponse(BaseModel):
    """创建调度计划响应。"""

    id: int
    name: str
    next_run_at: dt.datetime
    message: str


class ScheduleRunItem(BaseModel):
    """调度执行历史项。"""

    id: int
    triggered_at: dt.datetime
    task_id: int | None
    task_name: str | None
    task_status: str | None
    status: str  # triggered / skipped / failed
    error_message: str | None


class ScheduleRunResponse(BaseModel):
    """立即触发结果。"""

    schedule_id: int
    status: str
    task_id: int | None
    reason: str | None
    message: str


# ---- 志愿填报数据同步 ----


class GaokaoSyncConfigUpdate(BaseModel):
    """定期同步配置更新请求。"""

    enabled: bool = Field(description="是否启用定期同步")
    interval_hours: int = Field(ge=1, le=24 * 30, description="同步间隔小时数（1~720）")


# ---- 志愿填报助手（advisor P0）----


class AdvisorDiagnoseRequest(BaseModel):
    """位次诊断请求（batch_name 缺省时自动选该科类人数最多的批次）。"""

    province_id: int = Field(ge=1)
    type_id: int = Field(ge=1)
    level_id: int = Field(ge=1)
    score: int = Field(ge=0, le=750, description="高考分数")
    batch_name: str | None = Field(default=None, max_length=100)


class AdvisorPlanCreate(BaseModel):
    """新建志愿方案请求。"""

    name: str = Field(min_length=1, max_length=100)
    province_id: int | None = Field(default=None, ge=1)
    province_name: str | None = Field(default=None, max_length=50)
    type_id: int | None = Field(default=None, ge=1)
    score: int | None = Field(default=None, ge=0, le=750)
    rank: int | None = Field(default=None, ge=1)


class AdvisorPlanUpdate(BaseModel):
    """更新志愿方案请求（仅更新非空字段）。"""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    province_id: int | None = Field(default=None, ge=1)
    province_name: str | None = Field(default=None, max_length=50)
    type_id: int | None = Field(default=None, ge=1)
    score: int | None = Field(default=None, ge=0, le=750)
    rank: int | None = Field(default=None, ge=1)


class AdvisorItemAdd(BaseModel):
    """加入志愿项（概率/标签/位次为推荐快照，可缺省）。"""

    school_id: int = Field(ge=1)
    special_group: str | None = Field(default=None, max_length=50)
    major_names: list[str] | None = Field(
        default=None, max_length=50, description="意向专业名列表（JSONB 字符串数组）"
    )
    adjust: bool = True
    probability: int | None = Field(default=None, ge=0, le=100)
    tag: Literal["冲", "稳", "保"] | None = None
    min_section: int | None = Field(default=None, ge=1)


class AdvisorItemsAddRequest(BaseModel):
    """批量加入志愿项请求。"""

    items: list[AdvisorItemAdd] = Field(min_length=1, max_length=200)


class AdvisorItemUpdate(BaseModel):
    """更新志愿项请求（move=up/down 上移下移；其余字段直接更新）。"""

    adjust: bool | None = None
    special_group: str | None = Field(default=None, max_length=50)
    major_names: list[str] | None = Field(
        default=None, max_length=50, description="意向专业名列表（传空列表清空）"
    )
    probability: int | None = Field(default=None, ge=0, le=100)
    tag: Literal["冲", "稳", "保"] | None = None
    min_section: int | None = Field(default=None, ge=1)
    move: Literal["up", "down"] | None = None


class AdvisorProfileUpdate(BaseModel):
    """防雷档案更新请求（仅更新非空字段；单科成绩 0~150）。"""

    color_vision: str | None = Field(default=None, max_length=20)
    height: str | None = Field(default=None, max_length=20)
    foreign_language: str | None = Field(default=None, max_length=20)
    english_score: int | None = Field(default=None, ge=0, le=150)
    math_score: int | None = Field(default=None, ge=0, le=150)
    tuition_limit: int | None = Field(default=None, ge=0)
    subject1: str | None = Field(default=None, max_length=20)
    subject2: str | None = Field(default=None, max_length=20)
    subject3: str | None = Field(default=None, max_length=20)


# ---- 静态内容库（advisor P1）----


class LifeTagMatchRequest(BaseModel):
    """生活标签匹配请求（标签 key 列表，多选打分）。"""

    keys: list[str] = Field(min_length=1, max_length=30, description="生活标签 key 列表")


# ---- 企业情报：内部服务 API（M4，X-Service-Token 鉴权）----


class NlqParseRequest(BaseModel):
    """自然语言找客户解析请求。"""

    text: str = Field(min_length=1, max_length=2000, description="自然语言获客诉求")


class MatchEnqueueResponse(BaseModel):
    """活动匹配任务入队响应（已有在队任务时幂等返回）。"""

    task_id: int
    campaign_id: int
    status: str  # queued / already_queued
    message: str


# ---- 企业情报：数据源注册中心（M4，admin JWT）----


class SourceCreateRequest(BaseModel):
    """新建数据源请求（含授权台账字段）。"""

    source_code: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_]+$")
    source_name: str = Field(min_length=1, max_length=255)
    category: str = Field(min_length=1, max_length=64)
    base_url: str | None = Field(default=None, max_length=512)
    adapter_type: Literal["ccgp", "ggzy", "website", "json_api"]
    config: dict = Field(default_factory=dict)
    license_reference: str | None = Field(default=None, max_length=255)
    terms_url: str | None = Field(default=None, max_length=512)
    rate_limit_hint: str | None = Field(default=None, max_length=255)
    enabled: bool = True


class SourceUpdateRequest(BaseModel):
    """更新数据源请求（仅更新传入字段；source_code 不可改）。"""

    source_name: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    base_url: str | None = Field(default=None, max_length=512)
    adapter_type: Literal["ccgp", "ggzy", "website", "json_api"] | None = None
    config: dict | None = None
    license_reference: str | None = Field(default=None, max_length=255)
    terms_url: str | None = Field(default=None, max_length=512)
    rate_limit_hint: str | None = Field(default=None, max_length=255)
    enabled: bool | None = None


class SourceItem(BaseModel):
    """数据源列表/详情项（schedule_id 取自 config 关联键）。"""

    id: int
    source_code: str
    source_name: str
    category: str
    base_url: str | None
    adapter_type: str
    config: dict
    license_reference: str | None
    terms_url: str | None
    rate_limit_hint: str | None
    enabled: bool
    last_crawled_at: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime
    schedule_id: int | None = None


class SourceCollectResponse(BaseModel):
    """按数据源生成采集任务响应。"""

    source_code: str
    task_ids: list[int]
    message: str


class SourceScheduleRequest(BaseModel):
    """数据源关联调度计划请求（任务模板由数据源配置自动生成）。"""

    schedule_type: Literal["interval", "cron"]
    interval_seconds: int | None = Field(default=None, ge=60, le=31_536_000)
    cron_expr: str | None = Field(default=None, min_length=1, max_length=100)


class SourceScheduleResponse(BaseModel):
    """数据源调度关联响应。"""

    source_code: str
    schedule_id: int
    name: str
    next_run_at: dt.datetime
    message: str
