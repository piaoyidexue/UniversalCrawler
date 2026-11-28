
## 整体推进路线与依赖关系

```text
[阶段一: 工程与基建] T1.1 -> T1.2 -> T1.3 -> T1.4
                                               |
       +---------------------------------------+---------------------------------------+
       v                                                                               v
[阶段二: 核心与安全] T2.1 -> T2.2 -> T2.3 -> T2.4                 [阶段四: 离线解析] T4.1 -> T4.2 -> T4.3
       |                                                                               |
       v                                                                               v
[阶段三: 采集与存储] T3.1 -> T3.2 -> T3.3 -> T3.4 -> T3.5                              T4.4 -> T4.5
       |                                                                               |
       +---------------------------------------+---------------------------------------+
                                               v
[阶段五: 测试与交付]                 T5.1 -> T5.2 -> T5.3 -> T5.4
```

> **并行提示**：一旦完成 `T1.4`（数据库 Schema 落库），**“阶段二/三（采集链路）”** 与 **“阶段四的 T4.1~T4.3（离线解析器）”** 可以完全并行开发。

---

## 阶段一：工程初始化与基础设施搭建（Bootstrap & Infra）

### T1.1 项目脚手架与 `uv` 依赖初始化
- **前置依赖**：无
- **交付产物**：`pyproject.toml`、`uv.lock`、`scrapy.cfg`、标准目录骨架（`crawler/`、`migrations/`、`tests/`）、`.gitignore`、`agent.md`
- **具体工作**：
  1. 使用 `uv init --python 3.12` 初始化项目。
  2. 安装核心依赖：`scrapy`、`w3lib`、`scrapy-playwright>=0.0.48`、`sqlalchemy`、`asyncpg`、`alembic`、`minio`、`pydantic`、`pydantic-settings`、`trafilatura`、`httpx`。
  3. 安装开发依赖：`pytest`、`pytest-asyncio`、`ruff`。
  4. 执行 `uv run playwright install chromium` 安装 Chromium 浏览器二进制。
  5. 配置 `pyproject.toml` 中的 `ruff` 规则与 `pytest` 异步模式（`asyncio_mode = "auto"`）。
- **验收标准**：`uv run scrapy version` 与 `uv run python -c "import playwright"` 正常输出且无报错。

### T1.2 Docker Compose 编排与 MinIO 自动初始化
- **前置依赖**：T1.1
- **交付产物**：`docker-compose.yml`、`.env.example`、本地 `.env`
- **具体工作**：
  1. 编排 `postgres:16.4`（配置健康检查 `pg_isready`、数据卷、`Asia/Shanghai` 时区）。
  2. 编排 `minio`（固定镜像 Tag、配置 `mc ready local` 健康检查）。
  3. 编排一次性初始化容器 `minio-init`（使用 `minio/mc`）：等待 MinIO 健康后自动创建 `crawler-raw` Bucket，并创建业务专用 AK/SK 账号及读写策略。
- **验收标准**：`docker compose up -d` 后无需手工点控制台，MinIO 中自动存在 `crawler-raw` Bucket 与业务密钥，PG 可正常连接。

### T1.3 全局配置管理与 Scrapy/Playwright 基础配置
- **前置依赖**：T1.1、T1.2
- **交付产物**：`crawler/core/config.py`、`crawler/settings.py`
- **具体工作**：
  1. 使用 `pydantic-settings` 定义强类型环境变量配置类（PG DSN、MinIO Endpoint/AK/SK/Bucket、浏览器并发参数、默认限速参数）。
  2. 编写 `crawler/settings.py`：
     - 启用 `TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"`；
     - 启用 `ScrapyPlaywrightDownloadHandler` 接管 `http`/`https`；
     - 配置 `PLAYWRIGHT_MAX_CONTEXTS=2`、`PLAYWRIGHT_MAX_PAGES_PER_CONTEXT=2`、启动参数 `["--disable-dev-shm-usage", "--no-sandbox"]`；
     - 配置 `ROBOTSTXT_OBEY = True`、`DOWNLOAD_MAXSIZE = 5MB`、`CLOSESPIDER_PAGECOUNT = 1000`。
- **验收标准**：`uv run scrapy settings --get TWISTED_REACTOR` 返回 `AsyncioSelectorReactor`。

### T1.4 数据库 ORM 模型、Alembic 迁移与异步引擎
- **前置依赖**：T1.2、T1.3
- **交付产物**：`crawler/storage/postgres.py`、`crawler/models/tables.py`、`migrations/`
- **具体工作**：
  1. 搭建 `SQLAlchemy` 异步引擎（`create_async_engine` + `async_sessionmaker`）。
  2. 定义 6 张核心表 ORM：`crawl_task`、`crawl_url`、`crawl_page`、`crawl_page_link`、`crawl_parse_task`、`crawl_page_content`。
  3. 编写 Alembic 迁移脚本：
     - 启用 `CREATE EXTENSION IF NOT EXISTS pg_trgm`；
     - 补充 `crawl_page` 的 `final_url`、`encoding`、`compression`、`is_truncated` 字段；
     - 为 `crawl_parse_task` 建立 `(page_id, parser_type, parser_version)` 唯一约束及部分索引 `WHERE status IN ('pending', 'retry')`；
     - 为 `crawl_page_content.title` 建立 `gin_trgm_ops` 索引。
- **验收标准**：`uv run alembic upgrade head` 幂等执行成功，PostgreSQL 中所有表、外键与索引完整创建。

---

## 阶段二：基础核心组件与安全防线（Core & Security）

### T2.1 URL 规范化与哈希工具
- **前置依赖**：T1.1
- **交付产物**：`crawler/core/url_normalizer.py`、`crawler/utils/hash_utils.py`
- **具体工作**：
  1. 基于 `w3lib.url.canonicalize_url(..., keep_fragments=False)` 实现 `normalize_url()`，支持大小写、默认端口、相对路径归一化、查询参数排序。
  2. 内置常见跟踪参数黑名单（`utm_*`、`fbclid`、`gclid`、`spm` 等）并支持按任务追加忽略参数，**保留**有业务语义的查询参数（如 `?id=1001`）。
  3. 实现 `sha256_text()` 与 `sha256_bytes()` 工具函数。
- **验收标准**：通过边界用例测试（Fragment 剔除、参数重排等价、业务参数保留、中文路径编码一致）。

### T2.2 SSRF 纵深校验核心模块
- **前置依赖**：T1.1
- **交付产物**：`crawler/core/ssrf_guard.py`
- **具体工作**：
  1. 实现协议白名单校验（仅放行 `http` / `https`）。
  2. 实现异步 DNS 解析（`loop.getaddrinfo` + 短时内存缓存）与同步包装，提取所有 A/AAAA IP 地址。
  3. 校验所有解析 IP 不属于私网/环回/链路本地/保留网段（`127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`169.254.0.0/16`、`::1`、`fc00::/7` 等）。
  4. 暴露统一接口 `is_safe_url_async(url)` 供中间件与 Playwright 钩子调用。
- **验收标准**：`127.0.0.1`、`localhost`、`169.254.169.254`、`[::1]`、`file://` 等均被精准阻断。

### T2.3 Scrapy HTTP 安全中间件（SSRF + 重定向 + 域名边界）
- **前置依赖**：T2.2
- **交付产物**：`crawler/middlewares/ssrf_middleware.py`、`crawler/middlewares/domain_limit.py`
- **具体工作**：
  1. `SSRFGuardMiddleware`：在 `process_request` 拦截不安全 URL；处理 HTTP 3xx 响应或与 Scrapy `RedirectMiddleware` 协同，对重定向 `Location` 目标重新做 SSRF 与域名校验（防重定向逃逸）。
  2. `DomainLimitMiddleware`：基于 `urlsplit(url).hostname` 做精确主机名或 `.domain` 边界校验（防止 `example.com.evil.com` 绕过）。
- **验收标准**：种子 URL 或 302 跳转指向内网 IP 或未授权外域时，请求被拦截并抛出 `IgnoreRequest`。

### T2.4 Playwright 浏览器子请求拦截钩子
- **前置依赖**：T2.2、T1.3
- **交付产物**：`crawler/middlewares/playwright_guard.py`
- **具体工作**：
  1. 实现异步回调 `async def should_abort_request(request) -> bool`，绑定到 `PLAYWRIGHT_ABORT_REQUEST`。
  2. 屏蔽 `{"image", "media", "font", "stylesheet"}` 非必要静态资源以提升渲染速度、节省带宽。
  3. 对所有浏览器内部子请求（XHR/Fetch/Iframe/导航跳转）调用 `is_safe_url_async(request.url)`；对 `request.is_navigation_request()` 额外校验域名边界。
- **验收标准**：含内网 JS `fetch("http://169.254.169.254/")` 的网页在 Playwright 渲染时，子请求被 `abort` 并计入 Scrapy `playwright/request_count/aborted` 统计。

---

## 阶段三：存储层与采集调度流水线（Crawler & CAS Storage）

### T3.1 数据库异步仓储层（Repositories）
- **前置依赖**：T1.4、T2.1
- **交付产物**：`crawler/storage/repositories.py`
- **具体工作**：
  1. 封装任务查询与状态更新（`pending -> running -> completed/failed`）。
  2. 实现 `bulk_upsert_urls()`：利用 `INSERT ... ON CONFLICT (task_id, url_hash) DO NOTHING RETURNING ...` 高效记录发现的 URL 并获取 `url_id`。
  3. 实现 `save_crawled_page_bundle()`：在同一数据库事务内写入 `crawl_page`、更新对应 `crawl_url` 为 `completed`、批量写入 `crawl_page_link`、向 `crawl_parse_task` 插入 `pending` 记录（使用 `ON CONFLICT DO NOTHING`）。
- **验收标准**：重复插入同一 `(task_id, url_hash)` 不报错；失败时整个页面事务完整回滚。

### T3.2 异步非阻塞 MinIO CAS 存储 Pipeline
- **前置依赖**：T1.3、T2.1
- **交付产物**：`crawler/storage/minio_client.py`、`crawler/pipelines/raw_storage.py`
- **具体工作**：
  1. 实现 `RawStoragePipeline.process_item`（`async def`）：
     - 计算未压缩 `body` 的 SHA-256，生成 CAS Key：`blobs/{h[:2]}/{h[2:4]}/{h}.html.gz`；
     - 结合内存 LRU 热缓存与 `stat_object` 检查对象是否已存在；
     - 使用 `await asyncio.to_thread(gzip.compress, body, 6)` 压缩后，再通过 `await asyncio.to_thread(put_object, ...)` 上传 MinIO；
     - 若上传失败直接抛出异常，阻止后续 `PostgresStoragePipeline` 执行。
  2. 不生成任何 `headers.json` 小文件。
- **验收标准**：同一网页抓取两次，MinIO 中仅产生 1 个 `.html.gz` 对象；模拟上传耗时 2s 时不阻塞并行 HTTP 请求。

### T3.3 PostgreSQL 落库 Pipeline 与任务进度同步扩展
- **前置依赖**：T3.1、T3.2
- **交付产物**：`crawler/pipelines/pg_storage.py`、`crawler/core/task_manager.py`
- **具体工作**：
  1. `PostgresStoragePipeline`：接收包含 `raw_storage_key` 的 Item，调用 `repositories.save_crawled_page_bundle()` 落库。
  2. 编写 Scrapy Extension（挂载在 `task_manager.py`）：`spider_opened` 标记 `crawl_task` 为 `running`；运行期间每 5 秒将 `crawler.stats` 中的成功/失败/发现数批量同步到 `crawl_task`；`spider_closed` 执行最终刷盘并更新任务终态（`completed`/`failed`）。
- **验收标准**：并发采集 500 个页面期间，PostgreSQL 无 `crawl_task` 行锁阻塞，任务结束后计数准确。

### T3.4 `auto` 模式动态渲染降级中间件
- **前置依赖**：T1.3
- **交付产物**：`crawler/middlewares/dynamic_render.py`
- **具体工作**：
  1. 实现 `looks_like_spa_shell(response)` 判定逻辑（HTTP 200 HTML 正文极少且存在 `#app`/`#root`/`__next` 或提示开启 JS）。
  2. 当 `render_mode == "auto"` 且尚未经 Playwright 重试时，构造 `request.replace(meta={..., "playwright": True, "_pw_retried": True}, dont_filter=True)` 放回调度器重抓。
  3. 明确 `wait_until="domcontentloaded"` 与超时兜底策略，避免长连接页面卡死。
- **验收标准**：访问纯客户端渲染页面时，系统自动经历“HTTP 探测 -> 识别空壳 -> Playwright 渲染 -> 产出完整 HTML”流程。

### T3.5 通用爬虫 Spider、Sitemap 补充与任务 CLI 入口
- **前置依赖**：T2.1、T2.3、T2.4、T3.3、T3.4
- **交付产物**：`crawler/spiders/general_spider.py`、`crawler/spiders/sitemap_spider.py`、`crawler/cli.py`
- **具体工作**：
  1. 实现 `GeneralSpider`：
     - 过滤非 `text/html` 响应及静态资源后缀；
     - 按 `max_depth` 与 `render_mode`（`http`/`browser`/`auto`）构建子请求；
     - 正确记录 `origin_url`、`final_url`（`response.url`）、`fetch_method`（`"playwright"`/`"scrapy_http"`）、`encoding`（Playwright 固定 `"utf-8"`）、`fetch_duration` 与 `discovered_links`。
     - 严禁使用 `self.visited_count` 控制全局页数上限，交由 `CLOSESPIDER_PAGECOUNT` 控制。
  2. 实现 `SitemapSpider`（辅助发现站点 `sitemap.xml` URL）。
  3. 实现 CLI 任务入口（创建任务记录、校验种子 SSRF、动态拼装 `CLOSESPIDER_PAGECOUNT` 与 `JOBDIR` 拉起 `CrawlerProcess`）。
- **验收标准**：通过一条 CLI 命令即可发起抓取任务，支持 `Ctrl+C` 中断后使用同一 `JOBDIR` 断点续爬。

---

## 阶段四：离线解析引擎与 ParseWorker（Offline Parser）

### T4.1 Pydantic 解析结果 Schema 与注册表
- **前置依赖**：T1.1
- **交付产物**：`crawler/models/schemas.py`、`crawler/parser/base_parser.py`、`crawler/parser/registry.py`
- **具体工作**：
  1. 定义 `ParsedPageContent` Pydantic v2 模型（校验 `page_type`、`confidence`、`title`、`content`、`publish_time`、`metadata`、`parser_version`）。
  2. 定义 `BaseParser` 抽象基类与 `ParserRegistry` 注册表（支持按 `page_type` 获取对应解析器及 `unknown` 兜底回退）。
- **验收标准**：非法解析结构（如 `confidence` 越界、缺失 `parser_version`）在入库前被 Pydantic 拦截。

### T4.2 页面自动分类器
- **前置依赖**：T4.1
- **交付产物**：`crawler/parser/classifier.py`
- **具体工作**：
  1. 实现 `classify_page(html: str, url: str = "") -> tuple[str, float]`。
  2. 结合 OpenGraph（`og:type`）、Schema.org（`Product`/`Article`）、`<article>` 标签以及链接/段落密度，输出分类结果与置信度。
- **验收标准**：对文章页、商品页、列表导航页、空白页测试样本分类准确率达到预期。

### T4.3 文章、商品与通用兜底解析器
- **前置依赖**：T4.1
- **交付产物**：`crawler/parser/article_parser.py`、`crawler/parser/generic_parser.py`、`crawler/parser/product_parser.py`
- **具体工作**：
  1. `ArticleParser`（`article-v1`）：封装 `trafilatura.bare_extraction(..., with_metadata=True)`，直接使用返回值/`.as_dict()` 组装结构，避免 JSON 编解码开销。
  2. `GenericParser`（`generic-v1`）：提取 `title`、`description`、`canonical_url`、`h1/h2`、JSON-LD 结构化数据及剔除 `<script>/<style>` 后的基础纯文本，作为所有低置信度或专用提取失败页面的兜底。
  3. `ProductParser`（`product-v1`）：提取基础 Schema.org `Product` / OpenGraph 商品价格与描述到 `metadata`。
- **验收标准**：各解析器完全离线运行，解析失败或无正文时优雅返回 `None` 触发兜底，不抛未捕获异常。

### T4.4 独立常驻解析 Worker (`ParseWorker`)
- **前置依赖**：T1.4、T3.2、T4.2、T4.3
- **交付产物**：`crawler/workers/parse_worker.py`
- **具体工作**：
  1. 使用 `WITH picked AS (... FOR UPDATE SKIP LOCKED) UPDATE ... RETURNING` 批量原子领取 `pending`/`retry` 任务。
  2. 从 `crawl_page` 获取 `raw_storage_key`、`compression`、`encoding`、`final_url`，通过 `asyncio.to_thread` 从 MinIO 下载并按 `compression` 字段（而非 HTTP 响应头）解压并解码 HTML。
  3. 调用分类器与注册表解析（专用失败自动降级 `GenericParser`），经 Pydantic 校验后 `ON CONFLICT (page_id, parser_version) DO UPDATE` 写入 `crawl_page_content`。
  4. 异常时更新 `retry_count`（最多重试 3 次后转 `failed`）并记录截断后的 `error_message`。
  5. **内存保护**：每处理 500 条调用一次 `trafilatura.meta.reset_caches()`。
- **验收标准**：同时启动 2 个 `ParseWorker` 进程并发消费 200 条任务，无重复领取、无死锁、内存稳定。

### T4.5 运维恢复与数据维护脚本
- **前置依赖**：T4.4
- **交付产物**：`crawler/workers/maintenance.py`
- **具体工作**：
  1. **僵尸解析任务恢复**：扫描处于 `running` 且 `started_at < NOW() - INTERVAL '10 minutes'` 的任务重置为 `retry`。
  2. **历史数据批量重跑触发器**：支持按 `task_id` 或 `page_type` 批量向 `crawl_parse_task` 插入新 `parser_version` 任务（如 `article-v2`）。
  3. **CAS 孤儿对象 GC 脚本**：比对 MinIO `blobs/` 对象与 `crawl_page.raw_storage_key` 引用，安全清理超过保留期的无引用对象。
- **验收标准**：无需重新抓取目标网站，通过触发脚本即可完成历史网页新版本解析。

---

## 阶段五：测试体系、容器化与全链路验收（Testing & Acceptance）

### T5.1 单元测试套件
- **前置依赖**：阶段二、T4.1~T4.3
- **交付产物**：`tests/unit/test_url_normalizer.py`、`tests/unit/test_ssrf_guard.py`、`tests/unit/test_domain_limit.py`、`tests/unit/test_classifier.py`、`tests/unit/test_parsers.py`
- **具体工作**：针对核心纯函数与规则逻辑编写全覆盖单元测试（Mock DNS 解析测试 DNS Rebinding 与私网 IP）。
- **验收标准**：`uv run pytest tests/unit` 100% 通过。

### T5.2 存储与异步并发集成测试
- **前置依赖**：T3.1~T3.3、T4.4
- **交付产物**：`tests/integration/test_cas_storage.py`、`tests/integration/test_parse_worker.py`
- **具体工作**：
  1. 验证 CAS 跨任务去重（两个任务存同一 HTML，MinIO 仅 1 份对象）。
  2. 验证 MinIO 写入失败时 PG 不落脏记录。
  3. 验证 `HttpCompressionMiddleware` 解压后写入 CAS 再被 `ParseWorker` 读取的编解码一致性。
  4. 验证 `ParseWorker` 多版本重跑共存。
- **验收标准**：连接 Docker 中的真实 PG 与 MinIO 跑通全部集成测试。

### T5.3 端到端 Mock 靶场全链路验收测试
- **前置依赖**：T3.5、T4.4
- **交付产物**：`tests/e2e/mock_site.py`、`tests/e2e/test_full_pipeline.py`
- **具体工作**：使用本地轻量 HTTP Server（如 `aiohttp`/`FastAPI`）构造包含以下场景的靶场站点并执行真实端到端采集与解析：
  1. 普通静态文章页 + 多级超链接（验证 `max_depth` 与 `CLOSESPIDER_PAGECOUNT`）；
  2. 302 重定向到站内目标 & 302 跳转外域/内网（验证 `final_url` 记录与越界拦截）；
  3. 纯 JS 动态渲染 SPA 页面（验证 `auto` 模式自动切换 Playwright 采集完整正文）；
  4. 含恶意 `<script>fetch("http://169.254.169.254/")</script>` 的页面（验证浏览器层拦截）；
  5. 关闭靶场 Server 后，运行 `ParseWorker` 完成结构化入库与二次版本重跑。
- **验收标准**：全链路 0 人工干预自动跑通，数据表与 MinIO 状态完全一致。

### T5.4 爬虫容器化 Dockerfile 与质量门禁
- **前置依赖**：T5.1~T5.3
- **交付产物**：`Dockerfile`、更新后的 `docker-compose.yml`（可选 `crawler`/`worker` profile）、`README.md`
- **具体工作**：
  1. 编写基于 `python:3.12-slim` + `uv` 的多阶段 `Dockerfile`，执行 `uv run playwright install --with-deps chromium`。
  2. 配置爬虫容器 `shm_size`（或确认 `--disable-dev-shm-usage` 生效）与网络出站策略说明。
  3. 跑通最终全量质量门禁：`uv run ruff check . && uv run ruff format --check . && uv run pytest`。
- **验收标准**：容器内可独立启动采集任务与 `ParseWorker`，全部测试与 Lint 检查通过。

---

## 附：V1 里程碑检查点（Milestone Gates）

| 里程碑 | 包含任务 | 核心可演示成果（Definition of Done） |
|---|---|---|
| **M1：基建就绪** | T1.1 ~ T1.4 | `docker compose up` 一键拉起 PG + MinIO，Alembic 建表完成，Scrapy 环境确认使用 `AsyncioSelectorReactor`。 |
| **M2：安全防线就绪** | T2.1 ~ T2.4 | URL 规范化与 4 层 SSRF/域名边界防护单元测试全部绿灯。 |
| **M3：动静采集闭环** | T3.1 ~ T3.5 | 一条命令采集真实测试站点（含 SPA 页面），MinIO 可见 CAS `.html.gz` 对象，PG 可见完整任务/页面/待解析队列记录。 |
| **M4：离线解析闭环** | T4.1 ~ T4.5 | 启动 `ParseWorker` 离线消费队列，`crawl_page_content` 产出结构化文章/通用内容，支持断网重跑升级版解析器。 |
| **M5：V1.2 验收交付** | T5.1 ~ T5.4 | 全套单测、集成测试、E2E 靶场验收通过，代码规范与容器构建就绪。 |