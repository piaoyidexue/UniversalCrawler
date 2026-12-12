"""全局配置管理：基于 pydantic-settings 的强类型环境变量配置。"""

from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用全局配置，全部可通过环境变量或 `.env` 文件覆盖。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # PostgreSQL 异步 DSN（asyncpg 驱动）
    pg_dsn: PostgresDsn = Field(
        default="postgresql+asyncpg://crawler:crawler_dev_password@localhost:5432/crawler",
        validation_alias="PG_DSN",
    )

    # MinIO 对象存储
    minio_endpoint: str = Field(default="localhost:9000", validation_alias="MINIO_ENDPOINT")
    minio_access_key: str = Field(default="crawler_service_ak", validation_alias="MINIO_ACCESS_KEY")
    minio_secret_key: str = Field(
        default="crawler_service_sk_dev", validation_alias="MINIO_SECRET_KEY"
    )
    minio_secure: bool = Field(default=False, validation_alias="MINIO_SECURE")
    minio_bucket: str = Field(default="crawler-raw", validation_alias="MINIO_BUCKET")

    # SSRF 显式豁免主机名（逗号分隔），默认空。仅豁免 IP 网段校验，协议白名单仍强制。
    # 用途：本地开发 / E2E 靶场（如 127.0.0.1）；生产环境严禁配置。
    ssrf_allowed_hosts: str = Field(default="", validation_alias="SSRF_ALLOWED_HOSTS")

    # 浏览器并发参数
    playwright_max_contexts: int = Field(default=2, validation_alias="PLAYWRIGHT_MAX_CONTEXTS")
    playwright_max_pages_per_context: int = Field(
        default=2, validation_alias="PLAYWRIGHT_MAX_PAGES_PER_CONTEXT"
    )
    playwright_navigation_timeout_ms: int = Field(
        default=20_000, validation_alias="PLAYWRIGHT_NAVIGATION_TIMEOUT_MS"
    )

    # 默认限速与配额参数
    concurrent_requests: int = Field(default=8, validation_alias="CONCURRENT_REQUESTS")
    concurrent_requests_per_domain: int = Field(
        default=2, validation_alias="CONCURRENT_REQUESTS_PER_DOMAIN"
    )
    download_delay: float = Field(default=1.0, validation_alias="DOWNLOAD_DELAY")
    download_timeout: int = Field(default=30, validation_alias="DOWNLOAD_TIMEOUT")
    download_maxsize: int = Field(default=5 * 1024 * 1024, validation_alias="DOWNLOAD_MAXSIZE")
    closespider_pagecount: int = Field(default=1000, validation_alias="CLOSE SPIDER_PAGECOUNT")

    # ParseWorker 参数
    parse_worker_batch_size: int = Field(default=20, validation_alias="PARSE_WORKER_BATCH_SIZE")
    parse_worker_poll_interval: float = Field(
        default=2.0, validation_alias="PARSE_WORKER_POLL_INTERVAL"
    )
    parse_worker_max_retries: int = Field(default=3, validation_alias="PARSE_WORKER_MAX_RETRIES")
    parse_worker_cache_reset_interval: int = Field(
        default=500, validation_alias="PARSE_WORKER_CACHE_RESET_INTERVAL"
    )

    # 后台管理 API 鉴权（V1 单管理员：账密由环境变量初始化，生产必须改默认值）
    admin_username: str = Field(default="admin", validation_alias="ADMIN_USERNAME")
    admin_password: str = Field(default="admin123456", validation_alias="ADMIN_PASSWORD")
    # 默认值仅供开发（≥32 字节满足 HS256 推荐长度）；生产必须通过 JWT_SECRET 覆盖
    jwt_secret: str = Field(
        default="dev_secret_change_me_please_use_env_var_in_production",
        validation_alias="JWT_SECRET",
    )
    jwt_algorithm: str = Field(default="HS256", validation_alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=480, validation_alias="JWT_EXPIRE_MINUTES")
    # CORS 允许源（逗号分隔）：默认放行 Vite 开发端口与 Nginx 单入口
    api_cors_origins: str = Field(
        default="http://localhost:5173,http://localhost:8080",
        validation_alias="API_CORS_ORIGINS",
    )

    # CrawlDispatcher 调度器参数
    dispatcher_poll_interval: float = Field(
        default=2.0, validation_alias="DISPATCHER_POLL_INTERVAL"
    )
    dispatcher_max_workers: int = Field(default=2, validation_alias="DISPATCHER_MAX_WORKERS")
    dispatcher_heartbeat_timeout: int = Field(
        default=30, validation_alias="DISPATCHER_HEARTBEAT_TIMEOUT"
    )

    # 情报引擎：内部服务间调用令牌（Java server -> Python internal API，X-Service-Token）
    intel_service_token: str = Field(
        default="dev_intel_service_token_change_me", validation_alias="INTEL_SERVICE_TOKEN"
    )

    # IntelWorker 参数（消费 intel_process_task：extract 抽取 / match 匹配）
    intel_worker_batch_size: int = Field(default=10, validation_alias="INTEL_WORKER_BATCH_SIZE")
    intel_worker_poll_interval: float = Field(
        default=3.0, validation_alias="INTEL_WORKER_POLL_INTERVAL"
    )
    intel_worker_max_retries: int = Field(default=3, validation_alias="INTEL_WORKER_MAX_RETRIES")

    # LLM 可插拔接入（默认关闭，全部 AI 点位规则实现；配置 OpenAI 兼容端点即启用）
    llm_enabled: bool = Field(default=False, validation_alias="LLM_ENABLED")
    llm_base_url: str = Field(default="", validation_alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="", validation_alias="LLM_API_KEY")
    llm_model: str = Field(default="", validation_alias="LLM_MODEL")
    llm_timeout_seconds: float = Field(default=60.0, validation_alias="LLM_TIMEOUT_SECONDS")

    # 有声书平台（ab_*）：Google Books API key 可选（缺省走匿名配额）
    google_books_api_key: str = Field(default="", validation_alias="GOOGLE_BOOKS_API_KEY")
    # 采集器请求间隔（秒）与 429/5xx 重试次数
    ab_collect_delay: float = Field(default=1.0, validation_alias="AB_COLLECT_DELAY")
    ab_collect_max_retries: int = Field(default=3, validation_alias="AB_COLLECT_MAX_RETRIES")

    # 资源发现模块（res_*）：凭据缺失时对应渠道保持禁用，不阻塞其他源
    res_tg_api_id: int = Field(default=0, validation_alias="RES_TG_API_ID")
    res_tg_api_hash: str = Field(default="", validation_alias="RES_TG_API_HASH")
    res_tg_string_session: str = Field(default="", validation_alias="RES_TG_STRING_SESSION")
    res_github_token: str = Field(default="", validation_alias="RES_GITHUB_TOKEN")
    res_brave_key: str = Field(default="", validation_alias="RES_BRAVE_KEY")
    res_google_cse_key: str = Field(default="", validation_alias="RES_GOOGLE_CSE_KEY")
    res_discord_bot_token: str = Field(default="", validation_alias="RES_DISCORD_BOT_TOKEN")
    res_reddit_client_id: str = Field(default="", validation_alias="RES_REDDIT_CLIENT_ID")
    res_reddit_client_secret: str = Field(default="", validation_alias="RES_REDDIT_CLIENT_SECRET")
    # 采集限速与重试、实时插件超时、公开搜索限流、探活节奏
    res_collect_delay: float = Field(default=1.0, validation_alias="RES_COLLECT_DELAY")
    res_collect_max_retries: int = Field(default=3, validation_alias="RES_COLLECT_MAX_RETRIES")
    res_plugin_timeout_ms: int = Field(default=4000, validation_alias="RES_PLUGIN_TIMEOUT_MS")
    res_public_rate_per_minute: int = Field(
        default=20, validation_alias="RES_PUBLIC_RATE_PER_MINUTE"
    )
    res_public_daily_quota: int = Field(default=200, validation_alias="RES_PUBLIC_DAILY_QUOTA")
    res_alive_interval_hours: int = Field(default=24, validation_alias="RES_ALIVE_INTERVAL_HOURS")
    res_alive_batch_size: int = Field(default=50, validation_alias="RES_ALIVE_BATCH_SIZE")
    res_worker_poll_interval: float = Field(
        default=5.0, validation_alias="RES_WORKER_POLL_INTERVAL"
    )

    # BT 资源发现模块（bt_*）：采集限速/重试与元数据 Worker 参数
    bt_collect_delay: float = Field(default=1.0, validation_alias="BT_COLLECT_DELAY")
    bt_collect_max_retries: int = Field(default=3, validation_alias="BT_COLLECT_MAX_RETRIES")
    bt_worker_poll_interval: float = Field(default=3.0, validation_alias="BT_WORKER_POLL_INTERVAL")
    bt_worker_batch_size: int = Field(default=4, validation_alias="BT_WORKER_BATCH_SIZE")
    bt_worker_max_retries: int = Field(default=3, validation_alias="BT_WORKER_MAX_RETRIES")
    bt_metadata_timeout: int = Field(default=90, validation_alias="BT_METADATA_TIMEOUT")
    bt_max_concurrent_tasks: int = Field(default=4, validation_alias="BT_MAX_CONCURRENT_TASKS")
    # libtorrent 监听接口：默认随机端口（多实例不冲突）；DHT/Tracker 出站 UDP/TCP
    bt_listen_interfaces: str = Field(
        default="0.0.0.0:0,[::]:0", validation_alias="BT_LISTEN_INTERFACES"
    )


# 模块级单例：进程内共享同一份配置
settings = Settings()
