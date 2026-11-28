# UniversalCrawler 通用网页采集系统技术方案

**文档版本：** V1.2（Playwright 统一架构版）  
**技术方案：** Scrapy + scrapy-playwright + PostgreSQL + MinIO  
**运行环境：** Python 3.12 + uv  
**建设目标：** 构建异步非阻塞、动静一体调度、支持原始内容寻址去重留存与离线二次解析的通用网页采集系统。

---

# 一、项目背景与建设目标

## 1.1 项目背景

传统爬虫系统通常采用针对性开发模式：

1. 确定目标网站。
2. 分析网站 HTML 结构。
3. 编写 CSS、XPath 或 JSON 解析规则。
4. 提取指定业务字段。
5. 将数据写入数据库。

这种模式适合明确的业务采集任务，但存在显著问题：

- 每增加一个网站，可能需要重新开发爬虫。
- 网站 HTML 结构变化后，原有解析规则容易失效。
- 抓取逻辑和业务解析逻辑高度耦合。
- 无法充分复用已经抓取的网页数据。
- 更换解析规则时，往往需要重新请求目标网站。
- 难以演进为搜索引擎、知识库和 AI 内容生产基础设施。

因此，本项目采用 **ELT（Extract-Load-Transform）** 架构思路，构建“抓取调度统一、原始数据留存、解析逻辑离线解耦”的通用网页采集基础设施。

## 1.2 核心建设目标

系统需要实现：

| 能力 | 具体要求 |
|---|---|
| URL 自动发现 | 自动提取网页中的超链接，准确记录重定向后的落地 URL |
| URL 管理 | 基于标准的 URL 规范化、任务级去重、优先级与深度管理 |
| 通用网页抓取 | 不依赖具体业务解析规则，默认走纯 HTTP 高速采集 |
| 动态网页抓取 | 通过 `scrapy-playwright` 原生接入 Chromium，支持按需 JS 渲染 |
| 原始数据留存 | Gzip 压缩留存原始 HTML（内容寻址去重）与响应元数据 |
| 页面自动分类 | 识别文章、新闻、商品、列表等类型并输出置信度 |
| 通用内容提取 | 提取标题、正文、摘要、图片、结构化元数据与链接图谱 |
| 二次数据处理 | 独立 Worker 异步消费，支持不重抓网站重跑历史 HTML |
| 解析规则扩展 | 支持注册表扩展自定义规则与 AI 兜底解析 |
| 任务管理 | 支持任务状态、失败重试、进度聚合和断点恢复 |
| 安全与合规 | 严格限制授权域名、防 SSRF（含浏览器子请求）、遵守 Robots 协议 |
| 分布式扩展 | 为后续多 Worker 与分布式 Frontier 预留接口 |

## 1.3 第一阶段不建设的内容

为了控制第一版复杂度，暂不实现：

- 全互联网无边界爬取。
- 大规模分布式 URL Frontier（V1 以单机 Scrapy 调度 + PG 持久化审计为主）。
- 搜索引擎 PageRank 计算。
- 复杂 AI Agent 自动研究流程。
- 全功能可视化管理后台。
- 绕过登录、验证码或强风控反爬体系的能力。

第一版优先保证**动静统一采集、非阻塞对象存储、独立异步解析 Worker**三个核心环节高可靠运行。

---

# 二、技术选型

## 2.1 技术栈

| 技术 | 选型 | 主要职责 |
|---|---|---|
| Python | 3.12 | 开发语言 |
| uv | 项目管理 | Python 依赖与虚拟环境管理 |
| Scrapy | 爬虫核心框架 | 异步调度、下载并发、去重、Middleware、Pipeline |
| scrapy-playwright | 动态渲染集成（`>=0.0.48`） | 原生 `DownloadHandler`，按需驱动 Chromium 渲染动态页面 |
| PostgreSQL | 16（含 `pg_trgm`） | 任务、URL 状态、抓取记录、解析队列、结构化内容 |
| MinIO | 对象存储 | 原始 HTML 压缩包留存（内容寻址 CAS） |
| Trafilatura | 正文提取 | 通用文章正文及元数据提取（`bare_extraction`） |
| w3lib | URL 与编码工具 | RFC 标准 URL 规范化与 HTML 编码探测 |
| Pydantic | 数据校验 | 配置管理与结构化解析结果校验 |
| SQLAlchemy + asyncpg | 数据库访问 | 异步数据库连接池与仓储层 |
| Docker Compose | 部署 | 基础设施容器化与 Bucket 自动初始化 |
| pytest / ruff | 测试与规范 | 单元测试、集成测试与代码检查 |

## 2.2 核心架构选型原则

### 1. 异步模型统一原则（避免事件循环阻塞）
Scrapy 底层基于 Twisted，而 `asyncpg` 与 `scrapy-playwright` 依赖 Python 原生 `asyncio`。
- 必须在 Scrapy 中显式启用 **`AsyncioSelectorReactor`**，将 Twisted 与 `asyncio` 统一到同一事件循环。
- MinIO 官方 Python SDK 为同步阻塞实现，在 Scrapy `Pipeline` 中上传对象时**严禁直接同步调用**，必须通过 `asyncio.to_thread` 放入线程池或使用异步 S3 客户端，避免阻塞全局抓取并发。

### 2. 为什么选择 `Scrapy + scrapy-playwright`？
相较于额外维护独立的浏览器抓取工具：
- **调度与下载器原生一体**：`ScrapyPlaywrightDownloadHandler` 直接继承 Scrapy 标准 HTTP DownloadHandler。未标记 `playwright=True` 的普通请求自动走高速 HTTP；仅在 `render_mode=browser` 或 `auto` 模式下检测到 SPA 空壳时，才通过标记 `meta={"playwright": True}` 拉起浏览器上下文。
- **开箱即用的资源池化**：原生通过 `PLAYWRIGHT_MAX_CONTEXTS` 和 `PLAYWRIGHT_MAX_PAGES_PER_CONTEXT` 管控内存与并发，无需手写浏览器池维护代码。
- **反爬隐身扩展友好**：`scrapy-playwright >= 0.0.48` 已支持 `PLAYWRIGHT_BROWSER_PROVIDER` 接口，未来如需应对强风控站点，可无缝挂载 `patchright` / `camoufox` 等隐身内核，无需重构采集架构。
- **解析完全解耦**：通用提取依赖 `Trafilatura` + `GenericParser` + 后续 `AI Parser`，不依赖站点头尾脆弱的硬编码规则；若未来特定垂直站点需要 DOM 自适应定位，可在离线 `ParseWorker` 中按需引入纯解析库，不影响采集层。

### 3. PostgreSQL + MinIO 冷热分层与 CAS 去重
- **PostgreSQL**：存储任务配置、URL 调度记录、HTTP 响应头（JSONB）、抓取历史、解析队列和结构化内容。
- **MinIO**：采用**内容寻址存储（CAS）**，按原始字节的 SHA-256 哈希路径存放 Gzip 压缩后的 HTML，彻底实现跨任务、跨时间的相同网页零重复存储。响应头统一存入 PostgreSQL，不在 MinIO 产生海量小文件。

---

# 三、整体系统架构

## 3.1 系统架构图

```text
                    UniversalCrawler
                           |
                    任务管理中心 (Task API / CLI)
                           |
                  Seed URL / Crawl Config
                           |
                           v
              +--------------------------+
              |  Scrapy Engine (Asyncio) |
              |  Scheduler / JOBDIR      |
              |  DupeFilter + PG 审计同步 |
              +--------------------------+
                           |
             ScrapyPlaywrightDownloadHandler
              (+ SSRFGuard / DomainLimit)
                           |
               +-----------+-----------+
               |                       | (meta["playwright"]=True)
               v                       v
          HTTP Fetcher            Browser Fetcher
       (Scrapy 原生 HTTP)       (Playwright Chromium)
                                (+ PLAYWRIGHT_ABORT_REQUEST)
               |                       |
               +-----------+-----------+
                           |
                           v
                 DynamicRenderMiddleware
                (auto 模式下检测 SPA 并降级重试)
                           |
                           v
                  Scrapy Pipelines
        (异步线程池 Gzip 压缩上传 + 批量落库)
                           |
             +-------------+-------------+
             |                           |
             v                           v
      MinIO (CAS存储)              PostgreSQL 16
   blobs/ab/cd/<sha256>.html.gz   crawl_url / crawl_page
                                  crawl_page_link
                                  crawl_parse_task (队列)
                                         |
                                         v (FOR UPDATE SKIP LOCKED)
                              Independent Parse Worker
                              (独立常驻解析进程)
                                         |
                     +-------------------+-------------------+
                     |                   |                   |
                     v                   v                   v
               Article Parser      Product Parser      Generic Parser
               (Trafilatura)        (Rules/AI)         (Baseline)
                     |                   |                   |
                     +-------------------+-------------------+
                                         |
                                         v
                              Pydantic Schema 校验
                                         |
                                         v
                            PostgreSQL (crawl_page_content)
                                         |
                                         v
                        全文检索 / 知识库 / AI 应用 (后续扩展)
```

## 3.2 系统分层说明

1. **任务管理层**：负责任务创建、授权域名校验、最大深度与页数配额控制、状态流转及 Stats 周期同步。
2. **URL 调度层**：V1 采用单轨主从协同模式——**Scrapy 内存调度器 + `JOBDIR` 负责高速请求调度与断点续爬，PostgreSQL `crawl_url` 负责规范化去重审计与状态快照**，彻底消除双轨调度不一致问题。
3. **网页抓取层**：由 `ScrapyPlaywrightDownloadHandler` 统一承接 HTTP 请求与 Playwright 动态渲染，配合 `SSRFGuardMiddleware`、`DomainLimitMiddleware` 与 `PLAYWRIGHT_ABORT_REQUEST` 实现动静一体的安全防护。
4. **原始数据层**：负责计算内容 SHA-256、Gzip 压缩、CAS 去重上传 MinIO，并在 PG 记录完整响应元信息（含 `final_url`、真实编码 `encoding`）。
5. **异步解析层（独立 Worker）**：与爬虫进程完全解耦。独立运行 `ParseWorker`，通过 `SELECT ... FOR UPDATE SKIP LOCKED` 领取解析任务，从 MinIO 拉取解压 HTML，执行分类与解析并支持按版本重跑。
6. **数据应用层**：基于结构化内容和链接图谱，服务于检索、知识库和 AI 自动化分析。

---

# 四、核心业务流程

## 4.1 创建抓取任务

用户提交任务配置：

```json
{
  "task_name": "技术文章采集",
  "seed_urls": [
    "https://example.com"
  ],
  "scope": "domain",
  "max_depth": 3,
  "max_pages": 1000,
  "render_mode": "auto",
  "save_raw": true
}
```

系统执行：
1. 校验种子 URL 合法性及 SSRF 安全检查。
2. 提取授权域名边界，写入 `crawl_task`。
3. 规范化种子 URL 并写入 `crawl_url`（状态为 `pending`）。
4. 启动 Scrapy 爬虫任务（绑定独立 `JOBDIR` 路径及 `CLOSESPIDER_PAGECOUNT`）。

## 4.2 URL 发现与调度去重

抓取 HTML 页面后，基于**重定向后的最终地址（`response.url`）**解析相对链接：

1. 使用 `w3lib.url.canonicalize_url` 规范化 URL，并剔除配置的跟踪参数（如 `utm_*`、`fbclid`）。
2. 执行过滤：剔除静态资源后缀（`.jpg/.png/.css/.js/.zip/.pdf` 等）、非 HTTP/HTTPS 协议、超出 `max_depth` 与授权域名范围的 URL。
3. 执行 SSRF 地址校验。
4. 通过 Scrapy 去重器 + PostgreSQL `crawl_url` 的 `ON CONFLICT (task_id, url_hash) DO NOTHING` 完成任务级去重落库。
5. 提交给 Scrapy Scheduler 调度。

## 4.3 动态网页抓取与 `auto` 降级机制

根据任务 `render_mode` 配置执行不同策略：
- **`http`**：全程仅使用 Scrapy 原生 HTTP Downloader，吞吐量最高。
- **`browser`**：请求直接携带 `meta={"playwright": True}`，经由 Chromium 渲染后返回完整 DOM。
- **`auto`（默认推荐）**：先使用 Scrapy 原生 HTTP 下载；`DynamicRenderMiddleware` 检查响应，若发现正文字数极少且存在典型 SPA 挂载特征（如 `#app`、`#root`、`__next`），自动将该请求标记 `playwright=True` 重新放回调度器执行一次浏览器渲染。

浏览器渲染期间，通过 `PLAYWRIGHT_ABORT_REQUEST` 自动拦截图片、字体、音视频等非正文静态资源，并拦截内部私有 IP 的非法子请求。

## 4.4 原始网页留存（CAS 去重与压缩）

每次成功获取响应后：
1. 计算未压缩响应字节的 `SHA-256`（`content_hash`）。
2. 构造 CAS 对象键：`blobs/{hash[:2]}/{hash[2:4]}/{content_hash}.html.gz`。
3. 检查是否已有相同 `content_hash`（先查内存热缓存及 MinIO `stat_object`）；若不存在，则使用 Gzip 压缩后通过线程池异步上传至 MinIO。
4. 在 PostgreSQL 同一事务内：
   - 插入 `crawl_page`（记录 `final_url`、`encoding`、`fetch_method`、`response_headers`、`raw_storage_key` 等）；
   - 更新 `crawl_url` 状态为 `completed`；
   - 批量插入 `crawl_page_link`；
   - 若为合法 HTML 且未被截断，向 `crawl_parse_task` 插入一条 `pending` 解析任务。

> **一致性质保**：若 MinIO 上传失败，Pipeline 抛出异常中止事务，数据库不标记抓取成功。

## 4.5 异步二次解析（独立 Parse Worker）

解析过程完全离线，不访问目标网站：

```text
ParseWorker 常驻进程
    |
    v
PG: SELECT ... FROM crawl_parse_task WHERE status IN ('pending', 'retry') FOR UPDATE SKIP LOCKED
    |
    v
关联 crawl_page 获取 raw_storage_key, final_url, encoding
    |
    v
MinIO 拉取 .html.gz 并解压，按记录的 encoding 解码为文本
    |
    v
页面分类器 (Rule + Metadata -> page_type + confidence)
    |
    v
ParserRegistry 分发 (Article / Product / Generic)
    |
    v
Pydantic 校验 -> 写入 crawl_page_content (支持多 parser_version 共存)
    |
    v
更新 crawl_parse_task 为 completed / failed
```

---

# 五、数据库设计

第一版采用 PostgreSQL 16，启用 `pg_trgm` 扩展。所有业务表使用 `BIGINT` 主键，时间统一使用 `TIMESTAMPTZ`。

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
```

## 5.1 抓取任务表 (`crawl_task`)

```sql
CREATE TABLE crawl_task (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_name VARCHAR(200) NOT NULL,
    task_status VARCHAR(30) NOT NULL DEFAULT 'pending',
    scope VARCHAR(30) NOT NULL DEFAULT 'domain',
    max_depth INT NOT NULL DEFAULT 3,
    max_pages INT NOT NULL DEFAULT 1000,
    render_mode VARCHAR(30) NOT NULL DEFAULT 'auto',
    save_raw BOOLEAN NOT NULL DEFAULT TRUE,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_urls BIGINT NOT NULL DEFAULT 0,
    crawled_urls BIGINT NOT NULL DEFAULT 0,
    failed_urls BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    deleted_at TIMESTAMPTZ
);

CREATE INDEX idx_crawl_task_status ON crawl_task(task_status) WHERE deleted_at IS NULL;
```

> **工程防锁说明**：`total_urls`、`crawled_urls`、`failed_urls` 禁止在每个请求完成时执行单行 `UPDATE + 1`。由 Scrapy 内存 `StatsCollector` 累计，每隔 5~10 秒或任务结束时批量刷盘同步一次。

任务状态枚举：`pending`、`running`、`paused`、`completed`、`failed`、`cancelled`。

## 5.2 URL 队列表 (`crawl_url`)

```sql
CREATE TABLE crawl_url (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id BIGINT NOT NULL REFERENCES crawl_task(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    url_hash CHAR(64) NOT NULL,
    domain VARCHAR(255) NOT NULL,
    depth INT NOT NULL DEFAULT 0,
    priority INT NOT NULL DEFAULT 100,
    status VARCHAR(30) NOT NULL DEFAULT 'pending',
    retry_count INT NOT NULL DEFAULT 0,
    source_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    scheduled_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    last_error TEXT,
    CONSTRAINT uk_crawl_url_task_hash UNIQUE(task_id, url_hash)
);

CREATE INDEX idx_crawl_url_task_status ON crawl_url(task_id, status, priority DESC, id);
CREATE INDEX idx_crawl_url_domain ON crawl_url(domain);
```

## 5.3 抓取记录表 (`crawl_page`)

```sql
CREATE TABLE crawl_page (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id BIGINT NOT NULL REFERENCES crawl_task(id) ON DELETE CASCADE,
    url_id BIGINT NOT NULL REFERENCES crawl_url(id) ON DELETE CASCADE,
    final_url TEXT NOT NULL,
    status_code INT,
    content_type VARCHAR(255),
    encoding VARCHAR(30),
    content_length BIGINT,
    content_hash CHAR(64),
    compression VARCHAR(16) NOT NULL DEFAULT 'gzip',
    raw_storage_key TEXT,
    is_truncated BOOLEAN NOT NULL DEFAULT FALSE,
    response_headers JSONB NOT NULL DEFAULT '{}'::jsonb,
    fetch_method VARCHAR(30),
    fetch_duration INT,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    error_message TEXT
);

CREATE INDEX idx_crawl_page_url ON crawl_page(url_id, fetched_at DESC);
CREATE INDEX idx_crawl_page_hash ON crawl_page(content_hash);
CREATE INDEX idx_crawl_page_task ON crawl_page(task_id, fetched_at DESC);
```

> **重要工程说明**：
> 1. `final_url` 记录重定向或客户端跳转后的最终落地 URL，提取链接及正文解析均以 `final_url` 为基准。
> 2. `encoding` 记录响应实际字符编码（Playwright 渲染后的 `response.body` 固定为 `utf-8`，HTTP 响应则取 Scrapy 探测结果）。
> 3. Scrapy `HttpCompressionMiddleware` 会自动解压网络传输层的 `gzip/br` 响应，因此 MinIO 中的压缩方式统一以 `compression` 字段为准，不依赖原始 `response_headers` 中的 `Content-Encoding`。

## 5.4 页面链接关系表 (`crawl_page_link`)

```sql
CREATE TABLE crawl_page_link (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_page_id BIGINT NOT NULL REFERENCES crawl_page(id) ON DELETE CASCADE,
    target_url_id BIGINT NOT NULL REFERENCES crawl_url(id) ON DELETE CASCADE,
    anchor_text TEXT,
    link_type VARCHAR(30) DEFAULT 'normal',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uk_page_link UNIQUE(source_page_id, target_url_id)
);

CREATE INDEX idx_page_link_target ON crawl_page_link(target_url_id);
```

## 5.5 解析任务表 (`crawl_parse_task`)

```sql
CREATE TABLE crawl_parse_task (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    page_id BIGINT NOT NULL REFERENCES crawl_page(id) ON DELETE CASCADE,
    parser_type VARCHAR(50) NOT NULL DEFAULT 'auto',
    parser_version VARCHAR(50) NOT NULL DEFAULT 'v1',
    status VARCHAR(30) NOT NULL DEFAULT 'pending',
    retry_count INT NOT NULL DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    CONSTRAINT uk_parse_task_page_ver UNIQUE(page_id, parser_type, parser_version)
);

CREATE INDEX idx_parse_task_pending ON crawl_parse_task(status, id) WHERE status IN ('pending', 'retry');
```

## 5.6 页面结构化内容表 (`crawl_page_content`)

```sql
CREATE TABLE crawl_page_content (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    page_id BIGINT NOT NULL REFERENCES crawl_page(id) ON DELETE CASCADE,
    page_type VARCHAR(50) NOT NULL DEFAULT 'unknown',
    confidence REAL NOT NULL DEFAULT 1.0,
    title TEXT,
    description TEXT,
    content TEXT,
    author VARCHAR(255),
    publish_time TIMESTAMPTZ,
    language VARCHAR(30),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    parser_version VARCHAR(50) NOT NULL,
    parsed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uk_page_parser_version UNIQUE(page_id, parser_version)
);

CREATE INDEX idx_page_content_type ON crawl_page_content(page_type);
CREATE INDEX idx_page_content_title_trgm ON crawl_page_content USING GIN (title gin_trgm_ops);
```

---

# 六、对象存储设计

## 6.1 MinIO Bucket 与 CAS 路径规范

创建 Bucket：`crawler-raw`

采用**基于内容哈希的分片寻址路径（Content-Addressable Storage, CAS）**：

```text
crawler-raw/
    blobs/
        ab/
            cd/
                abcd1234567890...ef.html.gz
```

核心收益：
1. **跨任务内容去重**：不同任务、不同时间抓取到内容完全一致的网页（如未修改的首页、通用错误页）共享同一个 `raw_storage_key`，零重复写入。
2. **高压缩率节省**：Gzip 压缩通常可减少 **75%~85%** 的原始 HTML 存储空间。
3. **防止目录热点**：哈希前 4 位两级分片避免单目录对象过多影响列表与元数据性能。
4. **避免小文件碎片**：响应头直接随 `crawl_page` 落入 PostgreSQL JSONB，不在 MinIO 额外创建 `headers.json`。

## 6.2 存储清理策略

禁止在删减某条 `crawl_page` 记录时直接删除 MinIO 对象（可能存在多条记录引用同一哈希）。离线 GC 脚本定期扫描超期且在 `crawl_page` 表中引用计数为 0 的 `raw_storage_key` 并清理。

---

# 七、项目工程结构

使用 `scrapy-playwright` 后，省去独立浏览器池封装，整体结构更加精简清晰：

```text
UniversalCrawler/
│
├── pyproject.toml
├── uv.lock
├── scrapy.cfg
├── .env
├── .env.example
├── docker-compose.yml
│
├── crawler/
│   ├── __init__.py
│   ├── settings.py
│   │
│   ├── core/
│   │   ├── task_manager.py       # 任务创建、校验、Stats 定时同步
│   │   ├── url_normalizer.py     # 基于 w3lib 的 URL 规范化
│   │   └── ssrf_guard.py         # 异步/同步 DNS 解析与私网 IP 校验
│   │
│   ├── spiders/
│   │   ├── general_spider.py     # 通用爬取 Spider
│   │   └── sitemap_spider.py     # Sitemap 补充发现
│   │
│   ├── middlewares/
│   │   ├── ssrf_middleware.py    # HTTP 请求与重定向 SSRF 防护
│   │   ├── domain_limit.py       # 严格域名边界校验
│   │   ├── dynamic_render.py     # auto 模式 SPA 探测与 Playwright 降级
│   │   └── playwright_guard.py   # PLAYWRIGHT_ABORT_REQUEST 资源屏蔽与 SSRF 拦截
│   │
│   ├── pipelines/
│   │   ├── raw_storage.py        # 异步 Gzip 压缩与 CAS 上传 MinIO
│   │   └── pg_storage.py         # 异步写入 crawl_page / url / link / parse_task
│   │
│   ├── parser/
│   │   ├── registry.py           # 解析器注册表
│   │   ├── classifier.py         # 带置信度的页面分类器
│   │   ├── base_parser.py        # 解析器基类
│   │   ├── article_parser.py     # Trafilatura bare_extraction 封装
│   │   ├── generic_parser.py     # 兜底通用结构化提取
│   │   └── product_parser.py     # 商品结构化提取（Schema.org/规则）
│   │
│   ├── workers/
│   │   └── parse_worker.py       # 独立常驻解析 Worker（SKIP LOCKED）
│   │
│   ├── storage/
│   │   ├── postgres.py           # SQLAlchemy asyncpg 引擎与 Session
│   │   ├── repositories.py       # 数据访问层
│   │   └── minio_client.py       # MinIO 客户端封装
│   │
│   ├── models/
│   │   ├── schemas.py            # Pydantic 校验模型
│   │   └── tables.py             # SQLAlchemy ORM 映射
│   │
│   └── utils/
│       └── hash_utils.py
│
├── migrations/                   # Alembic 数据库迁移脚本
├── tests/
└── README.md
```

---

# 八、核心代码设计

## 8.1 初始化项目与安装依赖

```powershell
mkdir UniversalCrawler
cd UniversalCrawler

uv init --python 3.12

uv add scrapy w3lib
uv add "scrapy-playwright>=0.0.48"
uv add sqlalchemy asyncpg alembic
uv add minio
uv add pydantic pydantic-settings
uv add trafilatura
uv add httpx

uv add --dev pytest pytest-asyncio ruff

# 仅安装 Chromium 浏览器，控制镜像体积
uv run playwright install chromium
# Linux 容器构建环境还需执行系统依赖安装：
# uv run playwright install-deps chromium
```

## 8.2 Scrapy 与 Playwright 核心配置 (`crawler/settings.py`)

```python
BOT_NAME = "universal_crawler"

SPIDER_MODULES = ["crawler.spiders"]
NEWSPIDER_MODULE = ["crawler.spiders"]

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
PLAYWRIGHT_MAX_CONTEXTS = 2
PLAYWRIGHT_MAX_PAGES_PER_CONTEXT = 2
PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT = 20_000  # 20s

# 浏览器子请求拦截（屏蔽无关静态资源 + 防 SSRF 逃逸）
PLAYWRIGHT_ABORT_REQUEST = "crawler.middlewares.playwright_guard.should_abort_request"

ROBOTSTXT_OBEY = True

CONCURRENT_REQUESTS = 8
CONCURRENT_REQUESTS_PER_DOMAIN = 2
DOWNLOAD_DELAY = 1.0
DOWNLOAD_TIMEOUT = 30

RETRY_ENABLED = True
RETRY_TIMES = 3
RETRY_HTTP_CODES = [500, 502, 503, 504, 429]

# 单页最大下载大小（5MB）
DOWNLOAD_MAXSIZE = 5 * 1024 * 1024
DOWNLOAD_WARNSIZE = 2 * 1024 * 1024

USER_AGENT = "UniversalCrawler/1.2 (+https://example.com/bot-info)"
TELNETCONSOLE_ENABLED = False

# 任务级最大页数兜底（启动任务时可通过 -s CLOSESPIDER_PAGECOUNT=N 覆盖）
CLOSESPIDER_PAGECOUNT = 1000

DOWNLOADER_MIDDLEWARES = {
    "crawler.middlewares.ssrf_middleware.SSRFGuardMiddleware": 100,
    "crawler.middlewares.domain_limit.DomainLimitMiddleware": 150,
    "crawler.middlewares.dynamic_render.DynamicRenderMiddleware": 543,
}

ITEM_PIPELINES = {
    "crawler.pipelines.raw_storage.RawStoragePipeline": 300,
    "crawler.pipelines.pg_storage.PostgresStoragePipeline": 400,
}
```

## 8.3 URL 规范化 (`crawler/core/url_normalizer.py`)

```python
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from w3lib.url import canonicalize_url

DEFAULT_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "spm", "from", "isappinstalled",
}


def normalize_url(url: str, extra_ignore_params: set[str] | None = None) -> str:
    canon = canonicalize_url(url, keep_fragments=False)
    parts = urlsplit(canon)

    if parts.query:
        ignore = DEFAULT_TRACKING_PARAMS | (extra_ignore_params or set())
        filtered_qs = [
            (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in ignore
        ]
        filtered_qs.sort()
        query = urlencode(filtered_qs)
    else:
        query = ""

    path = parts.path or "/"
    return urlunsplit((parts.scheme, parts.netloc, path, query, ""))
```

## 8.4 通用 Spider (`crawler/spiders/general_spider.py`)

```python
import time
import scrapy
from crawler.core.url_normalizer import normalize_url

IGNORED_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico",
    ".css", ".js", ".woff", ".woff2", ".ttf", ".pdf", ".zip", ".mp4",
)


class GeneralSpider(scrapy.Spider):
    name = "general"

    def __init__(
        self,
        task_id: int,
        seed_urls: list[str],
        allowed_domains: list[str],
        max_depth: int = 3,
        render_mode: str = "auto",
        *args,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.task_id = int(task_id)
        self.seed_urls = seed_urls
        self.allowed_domains = allowed_domains
        self.max_depth = int(max_depth)
        self.render_mode = render_mode

    def _build_request_meta(self, depth: int, origin_url: str, source_url: str | None = None) -> dict:
        meta = {
            "depth": depth,
            "start_time": time.monotonic(),
            "origin_url": origin_url,
            "source_url": source_url,
            "render_mode": self.render_mode,
        }
        if self.render_mode == "browser":
            meta["playwright"] = True
            meta["playwright_page_goto_kwargs"] = {"wait_until": "domcontentloaded"}
        return meta

    def start_requests(self):
        for url in self.seed_urls:
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                meta=self._build_request_meta(depth=0, origin_url=url),
            )

    def parse(self, response):
        content_type = response.headers.get("Content-Type", b"").decode("latin1").lower()
        if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
            return

        duration_ms = int((time.monotonic() - response.meta.get("start_time", time.monotonic())) * 1000)
        current_depth = response.meta.get("depth", 0)
        fetch_method = "playwright" if response.meta.get("playwright") else "scrapy_http"

        discovered_links = []
        if current_depth < self.max_depth:
            for a_tag in response.css("a[href]"):
                href = a_tag.attrib.get("href", "").strip()
                if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                    continue
                abs_url = response.urljoin(href)
                if not abs_url.startswith(("http://", "https://")):
                    continue
                if abs_url.split("?")[0].lower().endswith(IGNORED_EXTENSIONS):
                    continue

                norm_url = normalize_url(abs_url)
                anchor_text = " ".join(a_tag.css("::text").getall()).strip()[:200]
                discovered_links.append({"url": norm_url, "anchor_text": anchor_text})

                yield scrapy.Request(
                    url=norm_url,
                    callback=self.parse,
                    meta=self._build_request_meta(
                        depth=current_depth + 1,
                        origin_url=norm_url,
                        source_url=response.url,
                    ),
                )

        yield {
            "task_id": self.task_id,
            "origin_url": response.meta.get("origin_url", response.url),
            "final_url": response.url,
            "status_code": response.status,
            "content_type": content_type.split(";")[0].strip(),
            "encoding": "utf-8" if fetch_method == "playwright" else response.encoding,
            "body": response.body,
            "headers": {
                k.decode("latin1"): [v.decode("latin1") for v in vals]
                for k, vals in response.headers.items()
            },
            "fetch_method": fetch_method,
            "fetch_duration": duration_ms,
            "depth": current_depth,
            "discovered_links": discovered_links,
        }
```

## 8.5 异步非阻塞 CAS 存储 Pipeline (`crawler/pipelines/raw_storage.py`)

```python
import asyncio
import gzip
import hashlib
import io
from minio import Minio
from minio.error import S3Error


class RawStoragePipeline:
    def __init__(self, minio_client: Minio, bucket: str):
        self.minio = minio_client
        self.bucket = bucket
        self._known_hashes: set[str] = set()

    @classmethod
    def from_crawler(cls, crawler):
        client = Minio(
            crawler.settings.get("MINIO_ENDPOINT"),
            access_key=crawler.settings.get("MINIO_ACCESS_KEY"),
            secret_key=crawler.settings.get("MINIO_SECRET_KEY"),
            secure=crawler.settings.getbool("MINIO_SECURE", False),
        )
        return cls(client, crawler.settings.get("MINIO_BUCKET", "crawler-raw"))

    def _upload_if_absent(self, object_name: str, compressed_bytes: bytes) -> None:
        try:
            self.minio.stat_object(self.bucket, object_name)
            return  # 对象已存在，直接复用（CAS 内容去重）
        except S3Error as e:
            if e.code != "NoSuchKey":
                raise

        self.minio.put_object(
            self.bucket,
            object_name,
            io.BytesIO(compressed_bytes),
            length=len(compressed_bytes),
            content_type="text/html",
            metadata={"compression": "gzip"},
        )

    async def process_item(self, item, spider):
        body: bytes = item["body"]
        content_hash = hashlib.sha256(body).hexdigest()
        object_name = f"blobs/{content_hash[:2]}/{content_hash[2:4]}/{content_hash}.html.gz"

        if content_hash not in self._known_hashes:
            compressed = await asyncio.to_thread(gzip.compress, body, 6)
            await asyncio.to_thread(self._upload_if_absent, object_name, compressed)
            if len(self._known_hashes) > 50000:
                self._known_hashes.clear()
            self._known_hashes.add(content_hash)

        item["content_hash"] = content_hash
        item["content_length"] = len(body)
        item["compression"] = "gzip"
        item["raw_storage_key"] = object_name
        return item
```

## 8.6 页面分类与解析器 (`crawler/parser/`)

### 页面分类器 (`classifier.py`)

```python
from parsel import Selector


def classify_page(html: str, url: str = "") -> tuple[str, float]:
    selector = Selector(text=html)

    og_type = (selector.css('meta[property="og:type"]::attr(content)').get() or "").lower()
    if og_type in ("article", "news"):
        return "article", 0.95
    if og_type == "product":
        return "product", 0.95

    if selector.css('[itemtype*="schema.org/Product"]'):
        return "product", 0.90

    if selector.css("article") or selector.css('[itemtype*="schema.org/Article"]'):
        return "article", 0.85

    if len(selector.css("a")) > 80 and len(selector.css("p")) < 5:
        return "list", 0.70

    return "unknown", 0.30
```

### 文章解析器 (`article_parser.py`)

```python
import trafilatura


class ArticleParser:
    parser_version = "article-v1"

    def parse(self, html: str, url: str) -> dict | None:
        doc = trafilatura.bare_extraction(
            html,
            url=url,
            with_metadata=True,
            include_tables=True,
            include_links=False,
        )
        if not doc:
            return None

        data = doc.as_dict() if hasattr(doc, "as_dict") else doc
        if not data.get("text"):
            return None

        return {
            "page_type": "article",
            "title": data.get("title"),
            "description": data.get("description"),
            "content": data.get("text"),
            "author": data.get("author"),
            "publish_time": data.get("date"),
            "language": data.get("language"),
            "metadata": {
                "sitename": data.get("sitename"),
                "categories": data.get("categories"),
                "tags": data.get("tags"),
            },
            "parser_version": self.parser_version,
        }
```

### 通用兜底解析器 (`generic_parser.py`)

```python
import json
from parsel import Selector


class GenericParser:
    parser_version = "generic-v1"

    def parse(self, html: str, url: str) -> dict:
        sel = Selector(text=html)

        title = (
            sel.css('meta[property="og:title"]::attr(content)').get()
            or sel.css("title::text").get()
            or ""
        ).strip()

        description = (
            sel.css('meta[name="description"]::attr(content)').get()
            or sel.css('meta[property="og:description"]::attr(content)').get()
            or ""
        ).strip()

        canonical = sel.css('link[rel="canonical"]::attr(href)').get()
        headings = [h.strip() for h in sel.css("h1::text, h2::text").getall() if h.strip()][:20]

        json_lds = []
        for raw_ld in sel.css('script[type="application/ld+json"]::text').getall():
            try:
                json_lds.append(json.loads(raw_ld))
            except json.JSONDecodeError:
                continue

        clean_texts = sel.xpath(
            "//body//*[not(self::script or self::style or self::noscript)]/text()"
        ).getall()
        plain_text = " ".join(t.strip() for t in clean_texts if t.strip())[:50000]

        return {
            "page_type": "generic",
            "title": title or None,
            "description": description or None,
            "content": plain_text or None,
            "author": None,
            "publish_time": None,
            "language": None,
            "metadata": {
                "canonical_url": canonical,
                "headings": headings,
                "json_ld": json_lds[:5],
            },
            "parser_version": self.parser_version,
        }
```

## 8.7 独立异步解析 Worker (`crawler/workers/parse_worker.py`)

```python
import asyncio
import gzip
import json
import logging
from sqlalchemy import text
from trafilatura.meta import reset_caches

from crawler.parser.classifier import classify_page
from crawler.parser.registry import build_default_registry

logger = logging.getLogger(__name__)


class ParseWorker:
    def __init__(self, db_session_factory, minio_client, bucket: str, batch_size: int = 20):
        self.session_factory = db_session_factory
        self.minio = minio_client
        self.bucket = bucket
        self.batch_size = batch_size
        self.registry = build_default_registry()
        self._processed_count = 0

    async def _fetch_raw_html(self, storage_key: str, compression: str, encoding: str | None) -> str:
        def _download():
            resp = self.minio.get_object(self.bucket, storage_key)
            try:
                return resp.read()
            finally:
                resp.close()
                resp.release_conn()

        raw_bytes = await asyncio.to_thread(_download)
        if compression == "gzip":
            raw_bytes = await asyncio.to_thread(gzip.decompress, raw_bytes)

        enc = encoding or "utf-8"
        return raw_bytes.decode(enc, errors="replace")

    async def _save_content_and_complete(
        self, session, task_id: int, page_id: int, parsed: dict, confidence: float
    ):
        await session.execute(
            text("""
                INSERT INTO crawl_page_content (
                    page_id, page_type, confidence, title, description,
                    content, author, publish_time, language, metadata, parser_version
                ) VALUES (
                    :page_id, :page_type, :confidence, :title, :description,
                    :content, :author, :publish_time, :language, CAST(:metadata AS jsonb), :parser_version
                )
                ON CONFLICT (page_id, parser_version) DO UPDATE SET
                    page_type = EXCLUDED.page_type,
                    confidence = EXCLUDED.confidence,
                    title = EXCLUDED.title,
                    description = EXCLUDED.description,
                    content = EXCLUDED.content,
                    author = EXCLUDED.author,
                    publish_time = EXCLUDED.publish_time,
                    language = EXCLUDED.language,
                    metadata = EXCLUDED.metadata,
                    parsed_at = NOW()
            """),
            {
                "page_id": page_id,
                "page_type": parsed["page_type"],
                "confidence": confidence,
                "title": parsed.get("title"),
                "description": parsed.get("description"),
                "content": parsed.get("content"),
                "author": parsed.get("author"),
                "publish_time": parsed.get("publish_time"),
                "language": parsed.get("language"),
                "metadata": json.dumps(parsed.get("metadata") or {}),
                "parser_version": parsed["parser_version"],
            },
        )
        await session.execute(
            text("UPDATE crawl_parse_task SET status = 'completed', completed_at = NOW() WHERE id = :id"),
            {"id": task_id},
        )

    async def process_batch(self) -> int:
        async with self.session_factory() as session:
            rows = (
                await session.execute(
                    text("""
                        WITH picked AS (
                            SELECT id, page_id, parser_type
                            FROM crawl_parse_task
                            WHERE status IN ('pending', 'retry')
                            ORDER BY id
                            LIMIT :limit
                            FOR UPDATE SKIP LOCKED
                        )
                        UPDATE crawl_parse_task t
                        SET status = 'running', started_at = NOW()
                        FROM picked
                        WHERE t.id = picked.id
                        RETURNING t.id, t.page_id, t.parser_type
                    """),
                    {"limit": self.batch_size},
                )
            ).fetchall()

            if not rows:
                await session.commit()
                return 0
            await session.commit()

        for task_id, page_id, req_parser_type in rows:
            await self._handle_one(task_id, page_id, req_parser_type)
            self._processed_count += 1
            if self._processed_count % 500 == 0:
                reset_caches()

        return len(rows)

    async def _handle_one(self, task_id: int, page_id: int, req_parser_type: str):
        async with self.session_factory() as session:
            page = (
                await session.execute(
                    text("""
                        SELECT final_url, raw_storage_key, compression, encoding
                        FROM crawl_page WHERE id = :pid
                    """),
                    {"pid": page_id},
                )
            ).fetchone()

            if not page or not page.raw_storage_key:
                await session.execute(
                    text("UPDATE crawl_parse_task SET status='failed', error_message='missing raw object' WHERE id=:id"),
                    {"id": task_id},
                )
                await session.commit()
                return

            try:
                html = await self._fetch_raw_html(page.raw_storage_key, page.compression, page.encoding)
                page_type, confidence = (
                    (req_parser_type, 1.0)
                    if req_parser_type != "auto"
                    else classify_page(html, page.final_url)
                )

                parser = self.registry.get_parser(page_type)
                parsed = parser.parse(html, page.final_url)
                if not parsed:
                    parsed = self.registry.get_parser("unknown").parse(html, page.final_url)

                await self._save_content_and_complete(session, task_id, page_id, parsed, confidence)
                await session.commit()
            except Exception as exc:
                await session.rollback()
                logger.exception("Parse failed for page_id=%s", page_id)
                await session.execute(
                    text("""
                        UPDATE crawl_parse_task
                        SET status = CASE WHEN retry_count < 3 THEN 'retry' ELSE 'failed' END,
                            retry_count = retry_count + 1,
                            error_message = :err
                        WHERE id = :id
                    """),
                    {"id": task_id, "err": str(exc)[:1000]},
                )
                await session.commit()

    async def run_forever(self):
        while True:
            processed = await self.process_batch()
            if processed == 0:
                await asyncio.sleep(2.0)
```

---

# 九、Playwright 深度集成方案

## 9.1 `auto` 模式动态降级中间件 (`crawler/middlewares/dynamic_render.py`)

默认全部走高速 HTTP；当返回体疑似客户端渲染空壳时，重调度交由 Playwright 渲染：

```python
from parsel import Selector


def looks_like_spa_shell(response) -> bool:
    if response.status != 200:
        return False
    text = response.text
    if len(text) < 200:
        return True
    sel = Selector(text=text)
    visible_text = "".join(
        sel.xpath("//body//text()[not(ancestor::script or ancestor::style)]").getall()
    ).strip()
    has_spa_root = bool(sel.css("#app, #root, #__next, app-root"))
    return len(visible_text) < 120 and (has_spa_root or "enable javascript" in text.lower())


class DynamicRenderMiddleware:
    def process_response(self, request, response, spider):
        render_mode = request.meta.get("render_mode", "auto")

        if request.meta.get("playwright") or request.meta.get("_pw_retried") or render_mode != "auto":
            return response

        content_type = response.headers.get("Content-Type", b"").decode("latin1").lower()
        if "text/html" in content_type and looks_like_spa_shell(response):
            spider.logger.info("SPA shell detected, switching to Playwright: %s", request.url)
            new_meta = dict(request.meta)
            new_meta["playwright"] = True
            new_meta["_pw_retried"] = True
            # 注意：部分站点存在持续心跳轮询会导致 networkidle 超时，生产可按站点配置 domcontentloaded + PageMethod
            new_meta["playwright_page_goto_kwargs"] = {"wait_until": "domcontentloaded"}
            return request.replace(meta=new_meta, dont_filter=True)

        return response
```

## 9.2 浏览器内子请求拦截与 SSRF 防护 (`crawler/middlewares/playwright_guard.py`)

页面进入 Playwright 后，JS 发起的 `fetch/XHR` 与页面重定向不再经过 Scrapy `DownloaderMiddleware`，必须通过 `PLAYWRIGHT_ABORT_REQUEST` 在浏览器内核层强制把关：

```python
from urllib.parse import urlsplit
from crawler.core.ssrf_guard import is_safe_url_async

BLOCKED_RESOURCE_TYPES = {"image", "media", "font", "stylesheet"}


async def should_abort_request(request) -> bool:
    # 1. 屏蔽非必要静态资源，大幅减少流量消耗与渲染耗时
    if request.resource_type in BLOCKED_RESOURCE_TYPES:
        return True

    # 2. 协议限制
    scheme = urlsplit(request.url).scheme.lower()
    if scheme not in ("http", "https"):
        return True

    # 3. 拦截浏览器内部子请求或跳转指向内网/元数据的 SSRF 行为
    if not await is_safe_url_async(request.url):
        return True

    return False
```

## 9.3 Playwright 工程注意事项

1. **Header 覆盖控制**：默认情况下 `scrapy-playwright` 会把 Scrapy 设置的 `USER_AGENT` 等 Header 注入浏览器请求。如果某些目标站点对浏览器请求头一致性校验严格（如要求 UA 与 `sec-ch-ua` 匹配），可在对应 Spider 的 `custom_settings` 中设置 `PLAYWRIGHT_PROCESS_REQUEST_HEADERS = None`，恢复浏览器原生 Header。
2. **等待策略调优**：`wait_until="networkidle"` 遇到存在 WebSocket 长连接或高频埋点轮询的站点容易触发 20s 超时；通用场景建议默认用 `domcontentloaded` 配合 `PageMethod("wait_for_timeout", 1500)` 或针对关键选择器使用 `PageMethod("wait_for_selector", ...)`。
3. **隐身扩展预留**：`scrapy-playwright >= 0.0.48` 原生支持 `PLAYWRIGHT_BROWSER_PROVIDER` 扩展接口，后续如需对抗高级 WAF，可在不改业务代码的情况下接入 `patchright` 或 `camoufox`。

---

# 十、解析引擎设计

## 10.1 Parser 注册表

```python
class ParserRegistry:
    def __init__(self):
        self.parsers = {}

    def register(self, page_type: str, parser):
        self.parsers[page_type] = parser

    def get_parser(self, page_type: str):
        return self.parsers.get(page_type, self.parsers["unknown"])
```

## 10.2 解析降级流水线

```text
原始 HTML 解压解码
       |
       v
页面分类 (classify_page -> type, confidence)
       |
       +---- 高置信度 (article/product) ----> 对应专用 Parser
       |                                        | (失败/正文为空)
       +---- 低置信度 / 专用失败 --------------> GenericParser 兜底提取
       |
       +---- 特殊任务 / AI 增强标记 -----------> AIContentExtractor (V3)
       |
       v
Pydantic 校验 -> 落库 crawl_page_content
```

## 10.3 AI 解析预留接口

```python
class AIContentExtractor:
    async def extract(self, html: str, page_type: str, schema: dict) -> dict:
        # 1. 剥离 <script>/<style>/冗余导航，控制 Token 长度
        # 2. 隔离不可信页面文本，防提示词注入 (Prompt Injection)
        # 3. 调用模型生成严格 JSON
        # 4. Pydantic Schema 强校验，不合格则标记失败不入库
        raise NotImplementedError
```

---

# 十一、Docker Compose 部署方案

## 11.1 基础设施编排

基础设施（PostgreSQL + MinIO）采用固定镜像版本，配备健康检查与 `minio-init` 自动初始化脚本。应用容器（采集 Runner 与解析 Worker）由根目录多阶段 `Dockerfile` 构建，按 profile 启用（见 11.2）。

```yaml
services:
  postgres:
    image: postgres:16.4
    container_name: crawler-postgres
    restart: unless-stopped
    environment:
      POSTGRES_DB: crawler
      POSTGRES_USER: crawler
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      TZ: Asia/Shanghai
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U crawler -d crawler"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks:
      - internal_net

  minio:
    image: universalcrawler/minio:RELEASE.2025-09-07T16-13-09Z  # 官方镜像下架后本地构建（docker/minio.Dockerfile）
    container_name: crawler-minio
    restart: unless-stopped
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: ${MINIO_ROOT_USER}
      MINIO_ROOT_PASSWORD: ${MINIO_ROOT_PASSWORD}
    ports:
      - "9000:9000"
      - "9001:9001"
    volumes:
      - minio_data:/data
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks:
      - internal_net

  # 一次性初始化容器：复用 minio 镜像，入口覆盖为初始化脚本（创建 Bucket + 业务 AK/SK）
  minio-init:
    image: universalcrawler/minio:RELEASE.2025-09-07T16-13-09Z
    container_name: crawler-minio-init
    depends_on:
      minio:
        condition: service_healthy
    entrypoint: ["/bin/sh", "/usr/local/bin/minio-init.sh"]
    environment:
      MINIO_ROOT_USER: ${MINIO_ROOT_USER}
      MINIO_ROOT_PASSWORD: ${MINIO_ROOT_PASSWORD}
      MINIO_ACCESS_KEY: ${MINIO_ACCESS_KEY}
      MINIO_SECRET_KEY: ${MINIO_SECRET_KEY}
      MINIO_BUCKET: ${MINIO_BUCKET}
      MINIO_ENDPOINT_INIT: http://minio:9000
    networks:
      - internal_net

  # ---- 应用容器（crawler/worker 共用镜像，按 profile 启用） ----

  # 一次性采集 Runner：创建任务并拉起 CrawlerProcess，结束后容器退出
  crawler:
    image: universalcrawler/app:latest
    container_name: crawler-runner
    profiles: ["crawler"]
    restart: "no"
    shm_size: "2gb"  # 无头浏览器渲染需要较大 /dev/shm（同时保留 --disable-dev-shm-usage 双保险）
    depends_on:
      postgres: { condition: service_healthy }
      minio: { condition: service_healthy }
      minio-init: { condition: service_completed_successfully }
    environment:
      PG_DSN: postgresql+asyncpg://crawler:${POSTGRES_PASSWORD}@postgres:5432/crawler
      MINIO_ENDPOINT: minio:9000
      MINIO_ACCESS_KEY: ${MINIO_ACCESS_KEY}
      MINIO_SECRET_KEY: ${MINIO_SECRET_KEY}
      MINIO_SECURE: "false"
      MINIO_BUCKET: ${MINIO_BUCKET}
      TZ: Asia/Shanghai
    volumes:
      - crawler_jobs:/app/data  # JOBDIR 断点续爬数据
    entrypoint: ["python", "-m", "crawler.cli"]
    command:
      - crawl
      - --name
      - ${CRAWL_NAME:-example-demo}
      - --seeds
      - ${CRAWL_SEEDS:-https://example.com}
      - --max-depth
      - ${CRAWL_MAX_DEPTH:-3}
      - --max-pages
      - ${CRAWL_MAX_PAGES:-50}
      - --render-mode
      - ${CRAWL_RENDER_MODE:-auto}
      - --log-level
      - ${CRAWL_LOG_LEVEL:-INFO}
    networks:
      - internal_net

  # 常驻离线解析 Worker：SKIP LOCKED 消费 crawl_parse_task，支持多实例水平扩展
  worker:
    image: universalcrawler/app:latest
    container_name: crawler-worker
    profiles: ["worker"]
    restart: unless-stopped
    shm_size: "2gb"
    depends_on:
      postgres: { condition: service_healthy }
      minio: { condition: service_healthy }
      minio-init: { condition: service_completed_successfully }
    environment:
      PG_DSN: postgresql+asyncpg://crawler:${POSTGRES_PASSWORD}@postgres:5432/crawler
      MINIO_ENDPOINT: minio:9000
      MINIO_ACCESS_KEY: ${MINIO_ACCESS_KEY}
      MINIO_SECRET_KEY: ${MINIO_SECRET_KEY}
      MINIO_SECURE: "false"
      MINIO_BUCKET: ${MINIO_BUCKET}
      TZ: Asia/Shanghai
    command: ["python", "-m", "crawler.workers.parse_worker"]
    networks:
      - internal_net

volumes:
  postgres_data:
  minio_data:
  crawler_jobs:

networks:
  internal_net:
    driver: bridge
```

`.env.example`：

```env
POSTGRES_PASSWORD=change_me_strong_password
MINIO_ROOT_USER=minioadmin
MINIO_ROOT_PASSWORD=change_me_root_password
MINIO_ENDPOINT=localhost:9000
MINIO_ACCESS_KEY=crawler_service_ak
MINIO_SECRET_KEY=change_me_service_sk
MINIO_SECURE=false
MINIO_BUCKET=crawler-raw

# Python 端读取 PG DSN 使用 PG_DSN 变量（容器内主机名替换为 compose 服务名 postgres）
PG_DSN=postgresql+asyncpg://crawler:change_me_strong_password@localhost:5432/crawler

# 采集任务容器默认参数（crawler profile）
CRAWL_NAME=example-demo
CRAWL_SEEDS=https://example.com
CRAWL_MAX_DEPTH=3
CRAWL_MAX_PAGES=50
CRAWL_RENDER_MODE=auto
CRAWL_LOG_LEVEL=INFO
```

## 11.2 应用容器化（Dockerfile）

根目录 `Dockerfile` 基于 `python:3.12-slim` + `uv` 多阶段构建，同一镜像支持两种运行角色：

```text
阶段 1（builder）：安装 uv -> uv sync 同步全部依赖 ->
                  uv run playwright install --with-deps chromium（含系统运行库）
阶段 2（runtime）：仅复制虚拟环境 + Chromium 二进制（/ms-playwright）+
                  项目源码；补充 install-deps chromium 的系统库后交付精简镜像
```

关键要点：

- **浏览器路径统一**：通过 `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright` 收敛浏览器二进制，两阶段 COPY 不丢文件。
- **共享内存双保险**：编排层配置 `shm_size: "2gb"`，同时 `crawler/settings.py` 保留 `--disable-dev-shm-usage`、`--no-sandbox` 启动参数，防止无头浏览器在高并发页面渲染时因 `/dev/shm` 不足崩溃。
- **网络出站策略**：
  - 应用层：SSRF 四层校验（协议白名单 / 私网 IP 拦截 / 3xx 重定向复检 / Playwright `should_abort_request`）拦截环回、私网与云元数据地址；
  - 网络层：爬虫容器仅加入 `internal_net`（bridge，采集需出站访问目标网站）；生产环境建议配合宿主机防火墙做 egress 白名单（仅放行 TCP 80/443，阻断 RFC1918 与 `169.254.169.254`）；
  - 解析 Worker 本身零出站需求，生产环境可为其单独划 `internal: true` 网络，从网络层彻底切断出站。
- **`.dockerignore`**：排除 `.venv/`、`.git/`、`.env`（严禁进镜像，避免覆盖容器环境变量）、`data/` 等本地产物。

容器化启动流程：

```bash
# 1. 构建镜像（首次或代码变更后）
docker build -t universalcrawler/app:latest .

# 2. 启动基础设施（PG + MinIO + 自动初始化 Bucket）
docker compose up -d

# 3. 数据库迁移（镜像内含 migrations/，容器内执行一次）
docker compose --profile crawler run --rm --entrypoint python crawler -m alembic upgrade head

# 4. 启动常驻离线解析 Worker
docker compose --profile worker up -d worker

# 5. 启动一次性采集任务（entrypoint 固定为 crawler.cli，run 直接传子命令参数；
#    亦可通过 .env 的 CRAWL_* 变量覆盖默认参数）
docker compose --profile crawler run --rm crawler crawl \
  --name demo --seeds https://example.com \
  --max-depth 3 --max-pages 100 --render-mode auto

# 6. 容器内质量门禁/验证（完全覆盖入口执行任意命令）
docker compose --profile crawler run --rm --entrypoint python crawler -m pytest tests/e2e -q
```

> **断点续爬**：`crawler` 服务将 `/app/data`（JOBDIR 所在目录）挂载到 `crawler_jobs` 卷，采集进程中断后可用同一 `task_id` 的 JOBDIR 恢复。

---

# 十二、任务管理与运行机制

## 12.1 进程角色拆分

1. **Crawl Runner（采集进程）**：运行 Scrapy Spider（集成 `scrapy-playwright`），负责调度、HTTP/浏览器采集、CAS 上传 MinIO 及 PG 元数据落库。
2. **Parse Worker（解析进程）**：独立常驻运行 `python -m crawler.workers.parse_worker`，基于 `FOR UPDATE SKIP LOCKED` 消费 `crawl_parse_task` 进行离线解析。

## 12.2 失败重试矩阵

| 错误场景 | 处理策略 |
|---|---|
| DNS 解析失败 / 超时 | Scrapy 自动有限重试（最多 3 次） |
| Playwright 渲染超时 / 崩溃 | `scrapy-playwright` 自动重连浏览器上下文并触发重试 |
| HTTP 429 | 遵循 `Retry-After` 头，自动退避降速 |
| HTTP 403 / 401 | 标记 `failed`（访问受限），不盲目高频重试 |
| HTTP 404 / 410 | 标记 `completed`（或 `skipped`），记录状态码 |
| HTTP 5xx | 指数退避重试 |
| MinIO 上传失败 | 抛出异常中断当前 Item 落库，重试上传，禁止写入脏 DB 记录 |
| HTML 解析失败 | 降级 `GenericParser`；仍异常则 `crawl_parse_task` 重试至多 3 次后转 `failed` |

## 12.3 任务恢复与进度同步

- **采集恢复**：每个任务分配独立 `JOBDIR`（如 `./data/jobs/task_{id}`），支持进程中断后断点续爬；同时依赖 PG `crawl_url` 的唯一约束防止重复入库。
- **解析恢复**：若 `ParseWorker` 进程崩溃导致部分任务卡在 `running` 状态，守护脚本每分钟巡检 `started_at < NOW() - INTERVAL '10 minutes'` 的僵尸解析任务，重置回 `retry`。
- **进度同步**：Scrapy 扩展每 5 秒将内存 Stats 批量同步一次至 `crawl_task`，避免高并发更新锁争用。

---

# 十三、安全与稳定性设计

## 13.1 SSRF 纵深防护

必须在**种子校验、Scrapy HTTP 中间件、重定向响应以及 Playwright `PLAYWRIGHT_ABORT_REQUEST` 钩子**四处同步设防：
- 协议白名单：仅允许 `http://` 与 `https://`。
- IP 黑名单：异步解析域名 A/AAAA 记录，拦截 `127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`169.254.0.0/16`、`::1`、`fc00::/7` 等环回、私网及链路本地地址。
- 重定向防逃逸：接管 HTTP 3xx 重定向，同时依赖 `should_abort_request` 校验浏览器内部跳转目标（防 DNS Rebinding）。
- 网络层兜底：通过宿主机防火墙/容器出口网关禁止爬虫节点访问内网网段。

## 13.2 域名访问边界

域名校验基于完整主机名（`hostname`）做精确匹配或子域名边界匹配（如 `.example.com`），禁止简单的字符串包含判断。浏览器主文档导航请求（`request.is_navigation_request()`）同样遵守授权域名限制。

## 13.3 Robots 与礼貌抓取

- 默认开启 `ROBOTSTXT_OBEY = True`。
- 严格限制单域名并发（`CONCURRENT_REQUESTS_PER_DOMAIN = 2`）与下载延迟（`1s`）。
- 遵守目标网站服务条款及相关法律法规。

## 13.4 内容安全

- 限制单页下载大小（5MB）与解压体积上限（防压缩炸弹）。
- 为浏览器设置硬性导航超时（20s）与上下文并发上限，隔离恶意耗尽 CPU/内存的网页脚本。
- 提取后的文本进入前端展示前执行 XSS 清洗；进入 AI 模型前做截断和提示词隔离。

---

# 十四、性能与容量规划

| 参数 | V1 初始推荐值 | 说明 |
|---|---:|---|
| Scrapy 全局并发 | 8 | 基于 `AsyncioSelectorReactor` |
| 单域名并发 | 2 | 礼貌控制，避免触发封禁 |
| 请求间隔 | 1.0 秒 | — |
| HTTP 超时 | 30 秒 | — |
| 单页最大体积 | 5 MB | 超限截断并标记 `is_truncated` |
| Playwright 最大上下文数 | 2 | `PLAYWRIGHT_MAX_CONTEXTS` |
| 单上下文最大标签页数 | 2 | `PLAYWRIGHT_MAX_PAGES_PER_CONTEXT`（浏览器总并发上限 4） |
| 最大抓取深度 | 3 | 按任务可配 |
| 单任务默认上限 | 1000 页 | `CLOSESPIDER_PAGECOUNT` 控制 |
| 原始网页压缩 | Gzip (level 6) | 预计节省 75%~85% 对象存储空间 |
| ParseWorker 批大小 | 20 条/批 | 支持多进程水平扩展 |

---

# 十五、测试和验收方案

## 15.1 功能测试

- 种子任务创建、授权域名越界拦截（含 HTTP 302 与 JS `window.location` 越界跳转）。
- URL 规范化测试（跟踪参数剔除、业务查询参数保留）。
- `auto` 模式动态降级测试：模拟一个纯 JS 渲染的 SPA 页面，验证是否自动触发 Playwright 重试并成功采集完整 DOM。
- 深度限制与 `CLOSESPIDER_PAGECOUNT` 上限准确性测试。
- `ParseWorker` 离线消费测试（关闭目标 Web 服务后重跑解析）。

## 15.2 数据一致性与安全测试

1. **事件循环阻塞测试**：模拟 MinIO 上传延迟 2 秒，验证 Scrapy HTTP 与 Playwright 并发不被阻塞。
2. **CAS 去重验证**：两个不同任务抓取内容完全一致的网页，MinIO 中仅保留 1 份 `.html.gz` 对象，`crawl_page` 两条记录复用同一 `raw_storage_key`。
3. **故障一致性验证**：模拟 MinIO 不可用，验证对应页面不标记 `completed` 或写入无效键。
4. **多版本重跑验证**：在不访问目标站点前提下，新增 `article-v2` 解析任务，`crawl_page_content` 共存 `v1` 与 `v2`。
5. **浏览器层 SSRF 防护验证**：测试恶意页面通过 JS `fetch("http://169.254.169.254/latest/meta-data/")`，确认被 `should_abort_request` 拦截并记入 Scrapy `aborted` 统计。

## 15.3 最终验收标准

- 从种子 URL 自动发现并按规则去重、限深、限域采集。
- HTTP 与 Playwright 动静一体无缝协同，全链路异步非阻塞。
- MinIO 实现 Gzip 压缩与 CAS 内容去重，PostgreSQL 完整保留重定向落地 URL、编码、抓取方式及历史版本。
- 独立 `ParseWorker` 稳定消费队列完成文章正文与兜底结构化提取，支持离线升级重跑。

---

# 十六、后续版本规划

- **V1.2（当前基线）**：`Scrapy + scrapy-playwright` 动静一体采集 + PG 审计 + MinIO CAS 压缩存储 + 独立 `ParseWorker`。
- **V1.5（增强采集能力）**：Sitemap 自动解析、网页内容变化检测（Diff）、通过 `PLAYWRIGHT_BROWSER_PROVIDER` 按需接入隐身浏览器内核。
- **V2.0（分布式架构）**：引入 Redis 实现分布式 URL Frontier、跨节点域名级全局限流、多采集 Worker 扩缩容与任务管理 API。
- **V3.0（AI 智能解析）**：独立 AI 解析 Worker、自定义 Schema 提取、自动规则生成（可按需在离线 Worker 中引入自适应 DOM 定位）与质量评分。
- **V4.0（数据应用层）**：接入全文搜索引擎与向量数据库，赋能知识库、RAG、行业研究与竞品监控系统。

---

# 十七、最终技术决策

| 决策项 | 最终选择 |
|---|---|
| 核心调度与事件循环 | Scrapy + `AsyncioSelectorReactor` |
| 动静一体抓取引擎 | `ScrapyPlaywrightDownloadHandler`（HTTP 默认，Playwright 按需降级） |
| 异步非阻塞 I/O | `asyncpg` + `asyncio.to_thread` 封装 MinIO 与 Gzip |
| V1 调度与去重边界 | Scrapy `JOBDIR` 主调度 + PG `crawl_url` 唯一约束审计 |
| 浏览器资源与安全控制 | `PLAYWRIGHT_MAX_CONTEXTS` 限制 + `PLAYWRIGHT_ABORT_REQUEST` 拦截 |
| 原始网页存储 | MinIO CAS 内容寻址（`blobs/.../*.html.gz`） |
| 离线解析架构 | 独立 `ParseWorker` + PG `FOR UPDATE SKIP LOCKED` |
| 正文与兜底提取 | Trafilatura `bare_extraction` + `GenericParser` |
| URL 规范化 | `w3lib.url.canonicalize_url` + 跟踪参数过滤 |
| 全文模糊检索 | PostgreSQL `pg_trgm`（后续扩展独立搜索引擎） |

## 核心架构原则

1. **抓取与解析彻底分离**：采集进程只管拿回完整原始响应，独立 `ParseWorker` 离线消费并提取结构化数据。
2. **统一引擎、动静无缝协同**：基于 `scrapy-playwright` 让 HTTP 与无头浏览器共享同一个调度器与事件循环，消灭双套调度胶水代码。
3. **统一事件循环，零阻塞 I/O**：严禁同步网络或大文件操作阻塞 Scrapy 核心 Reactor。
4. **原始数据内容寻址留存**：原始字节经压缩去重后永久可追溯，更换解析规则无需重爬目标站点。
5. **纵深安全边界**：协议、域名、DNS/IP、浏览器子请求与容器网络层层设防，只采集授权范围内的内容。