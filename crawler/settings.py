"""Scrapy 全局配置：AsyncioSelectorReactor + scrapy-playwright 统一接管 HTTP。"""

from crawler.core.config import settings

BOT_NAME = "universal_crawler"

SPIDER_MODULES = ["crawler.spiders"]
NEWSPIDER_MODULE = "crawler.spiders"

# 统一 Twisted 与 asyncio 事件循环，确保 scrapy-playwright 与 asyncpg 正常运行
TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"

# 启用 ScrapyPlaywrightDownloadHandler 统一接管 HTTP 与浏览器请求
DOWNLOAD_HANDLERS = {
    "http": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
    "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
}

# Playwright 浏览器池与资源限制配置
PLAYWRIGHT_BROWSER_TYPE = "chromium"
PLAYWRIGHT_LAUNCH_OPTIONS = {
    "headless": True,
    "args": [
        "--disable-dev-shm-usage",  # 容器环境防止 /dev/shm 内存不足崩溃
        "--no-sandbox",
    ],
}
PLAYWRIGHT_MAX_CONTEXTS = settings.playwright_max_contexts
PLAYWRIGHT_MAX_PAGES_PER_CONTEXT = settings.playwright_max_pages_per_context
PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT = settings.playwright_navigation_timeout_ms

# 浏览器子请求拦截（屏蔽无关静态资源 + 防 SSRF 逃逸）
PLAYWRIGHT_ABORT_REQUEST = "crawler.middlewares.playwright_guard.should_abort_request"

# 遵守 Robots 协议与礼貌抓取
ROBOTSTXT_OBEY = True

CONCURRENT_REQUESTS = settings.concurrent_requests
CONCURRENT_REQUESTS_PER_DOMAIN = settings.concurrent_requests_per_domain
DOWNLOAD_DELAY = settings.download_delay
DOWNLOAD_TIMEOUT = settings.download_timeout

RETRY_ENABLED = True
RETRY_TIMES = 3
RETRY_HTTP_CODES = [500, 502, 503, 504, 429]

# 单页最大下载大小（5MB），超限截断并标记 is_truncated
DOWNLOAD_MAXSIZE = settings.download_maxsize
DOWNLOAD_WARNSIZE = 2 * 1024 * 1024

USER_AGENT = "UniversalCrawler/1.2 (+https://example.com/bot-info)"
TELNETCONSOLE_ENABLED = False

# 任务级最大页数兜底（启动任务时可通过 -s CLOSESPIDER_PAGECOUNT=N 覆盖）
CLOSESPIDER_PAGECOUNT = settings.closespider_pagecount

# 中间件顺序：SSRF 防护 -> 域名边界 -> 动态渲染降级（在重定向处理之后）
DOWNLOADER_MIDDLEWARES = {
    "crawler.middlewares.ssrf_middleware.SSRFGuardMiddleware": 100,
    "crawler.middlewares.domain_limit.DomainLimitMiddleware": 150,
    "crawler.middlewares.dynamic_render.DynamicRenderMiddleware": 543,
}

ITEM_PIPELINES = {
    "crawler.pipelines.raw_storage.RawStoragePipeline": 300,
    "crawler.pipelines.pg_storage.PostgresStoragePipeline": 400,
}

# 扩展：任务状态管理与 Stats 定时刷盘
EXTENSIONS = {
    "crawler.core.task_manager.TaskManagerExtension": 500,
}

# 异步 Pipeline 依赖 AsyncioSelectorReactor；显式声明以避免误配
REQUEST_FINGERPRINTER_IMPLEMENTATION = "2.7"

# Stats 采集与断点续爬
JOBDIR = "data/jobs"
