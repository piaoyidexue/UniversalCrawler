
# UniversalCrawler — AI Agent 开发规范与上下文指南

> 本文件面向在本仓库中执行编码、重构、调试与测试的 AI Coding Agent。
> 在修改任何代码之前，请务必完整阅读本文件中的**模块边界**、**架构铁律**与**安全红线**。

---

## 1. 项目定位与核心哲学

**UniversalCrawler** 是一个采用 **ELT（Extract-Load-Transform）** 思想构建的通用网页采集系统，核心目标是**采集与解析彻底解耦、原始数据优先留存、支持离线二次重解析**。

- **技术栈**：Python 3.12 + `uv` + Scrapy (`AsyncioSelectorReactor`) + `scrapy-playwright` (`>=0.0.48`) + PostgreSQL 16 (`asyncpg` + SQLAlchemy + `pg_trgm`) + MinIO + Trafilatura + `w3lib` + Pydantic v2。
- **核心流水线**：
  1. **采集端 (`GeneralSpider`)**：通过 `ScrapyPlaywrightDownloadHandler` 统一处理静态 HTTP 与动态 Playwright 渲染，将原始 HTML 压缩存入 MinIO（CAS 去重），并将元数据与解析任务写入 PostgreSQL。
  2. **解析端 (`ParseWorker`)**：完全离线的独立常驻进程，通过 PostgreSQL `FOR UPDATE SKIP LOCKED` 消费 `crawl_parse_task`，从 MinIO 读取原始网页，提取结构化内容存入 `crawl_page_content`。

---

## 2. 开发环境与常用命令

本项目严格使用 **`uv`** 管理依赖与虚拟环境，**禁止**直接使用全局 `pip` 或手动修改虚拟环境。

```powershell
# 1. 安装依赖与浏览器（仅安装 Chromium）
uv sync
uv run playwright install chromium

# 2. 启动基础设施（PostgreSQL 16 + MinIO + 自动初始化 Bucket）
docker compose up -d

# 3. 数据库迁移（Alembic）
uv run alembic upgrade head

# 4. 运行采集任务（示例）
uv run scrapy crawl general -a task_id=1 -s CLOSESPIDER_PAGECOUNT=100 -s JOBDIR=data/jobs/task_1

# 5. 运行独立离线解析 Worker
uv run python -m crawler.workers.parse_worker

# 6. 代码检查与测试（每次修改后必跑）
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

---

## 3. 目录结构与模块职责边界

```text
crawler/
├── settings.py                 # Scrapy / AsyncioReactor / Playwright / Pipeline 全局配置
├── core/
│   ├── task_manager.py         # 任务生命周期、配额参数、Stats 定时刷盘同步
│   ├── url_normalizer.py       # 基于 w3lib.url.canonicalize_url 的规范化与跟踪参数剔除
│   └── ssrf_guard.py           # 异步/同步 DNS 解析与内网/元数据 IP 校验
├── spiders/
│   ├── general_spider.py       # 通用发现与采集 Spider（严禁包含业务解析或直接操作 DB/MinIO）
│   └── sitemap_spider.py       # Sitemap 补充发现
├── middlewares/
│   ├── ssrf_middleware.py      # HTTP 请求及 3xx 重定向 SSRF 校验
│   ├── domain_limit.py         # 基于完整 hostname 边界的授权域名校验
│   ├── dynamic_render.py       # render_mode=auto 时检测 SPA 空壳并降级到 Playwright
│   └── playwright_guard.py     # PLAYWRIGHT_ABORT_REQUEST 钩子（屏蔽静态资源 + 拦截浏览器 SSRF）
├── pipelines/
│   ├── raw_storage.py          # 异步 Gzip 压缩 + MinIO CAS 去重上传
│   └── pg_storage.py           # 事务写入 crawl_page / crawl_url / crawl_page_link / crawl_parse_task
├── parser/
│   ├── registry.py             # ParserRegistry 注册表
│   ├── classifier.py           # 返回 (page_type, confidence) 的分类器
│   ├── article_parser.py       # Trafilatura bare_extraction 封装
│   ├── generic_parser.py       # 通用兜底解析（title/description/headings/JSON-LD/纯文本）
│   └── product_parser.py       # 商品结构化提取
├── workers/
│   └── parse_worker.py         # 独立常驻离线解析进程（SKIP LOCKED）
├── storage/
│   ├── postgres.py             # SQLAlchemy asyncpg 引擎与 Session 工厂
│   ├── repositories.py         # 数据库仓储层
│   └── minio_client.py         # MinIO 客户端封装
└── models/
    ├── tables.py               # SQLAlchemy ORM 定义
    └── schemas.py              # Pydantic 校验模型
```

### 强隔离约束（Module Boundaries）
- **Spider 禁止直接访问 MinIO 或 PostgreSQL**：Spider 只负责发现链接和产出标准 Item；存储逻辑全部收口在 `pipelines/` 与 `storage/`。
- **Parser 禁止发起任何网络请求**：所有解析逻辑必须完全基于离线 HTML 字符串与传入的 `final_url` 运行。
- **采集层与业务解析解耦**：禁止在 Spider 或 Pipeline 中编写针对特定网站的标题/正文提取规则。

---

## 4. 核心架构铁律（CRITICAL INVARIANTS）

AI Agent 在编写或重构代码时，**严禁违反以下 6 条铁律**：

### 铁律 1：统一事件循环，绝对禁止同步阻塞 I/O
- `settings.py` 已启用 `TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"`。
- MinIO 官方 Python SDK (`minio`) 是**同步阻塞**库，且 `gzip.compress`/`gzip.decompress` 属于 CPU 密集操作。在 `async def` 方法（如 `RawStoragePipeline.process_item`、`ParseWorker`）中调用它们时，**必须使用 `await asyncio.to_thread(...)`**，严禁直接在事件循环线程中同步调用。
- 数据库访问统一使用 `SQLAlchemy` + `asyncpg` 异步会话，禁止引入 `psycopg2` 同步驱动阻塞 Reactor。

### 铁律 2：单轨调度，禁止制造“双轨裂脑”
- V1 阶段由 **Scrapy Scheduler + `JOBDIR`** 承担实际的请求排队、并发控制与断点续爬；PostgreSQL `crawl_url` 表用于**规范化去重审计与状态快照**（`ON CONFLICT (task_id, url_hash) DO NOTHING`）。
- **禁止**在 V1 中自行实现轮询 PG `crawl_url` 喂给 Scrapy 的第二套调度器。
- **禁止**在 `GeneralSpider` 中使用内存变量 `self.visited_count` 控制抓取上限（并发下不可靠）；任务页数上限由 Scrapy 原生 `CLOSESPIDER_PAGECOUNT` 控制。

### 铁律 3：MinIO 严格遵循 CAS 内容寻址与压缩存储
- 原始网页 Object Key 必须固定为：**`blobs/{sha256[:2]}/{sha256[2:4]}/{sha256}.html.gz`**（其中 `sha256` 为**未压缩**响应字节 `body` 的哈希）。
- **禁止**在 Object Key 中拼接 `task_id`、日期或随机 `uuid`（会彻底破坏跨任务内容去重）。
- 上传前必须先检查存在性（热缓存 + `stat_object`），已存在则直接复用，禁止重复覆盖上传。
- **禁止**在 MinIO 写入 `headers.json` 小文件；HTTP 响应头统一存入 `crawl_page.response_headers`（JSONB）。
- MinIO 上传失败时，Pipeline 必须抛出异常中断后续数据库落库，严禁出现“MinIO 无文件但 PG 标记成功”的脏数据。

### 铁律 4：PostgreSQL 数据一致性与防锁规范
- **禁止高频单行计数更新**：严禁在每次抓取完成时执行 `UPDATE crawl_task SET crawled_urls = crawled_urls + 1`。任务进度由 Scrapy `StatsCollector` 在内存中累计，通过扩展每 5~10 秒或任务结束时批量同步一次。
- **必须记录真实落地态字段**：`crawl_page` 必须准确写入 `final_url`（重定向后的 `response.url`）、`encoding`（Playwright 固定为 `"utf-8"`，HTTP 取 `response.encoding`）、`fetch_method`（`"playwright"` 或 `"scrapy_http"`）、`compression`（`"gzip"`）和 `is_truncated`。
- **HTTP 解压一致性陷阱**：Scrapy 的 `HttpCompressionMiddleware` 会自动解压网络传输层的 `gzip/br` 响应，导致 `response.body` 已经是明文，但 `response_headers` 里仍保留 `Content-Encoding: gzip`。**读写 MinIO 时一律以 `crawl_page.compression` 字段为准，严禁根据 `response_headers` 判断压缩格式！**
- **中文检索索引规范**：`crawl_page_content.title` 使用 `pg_trgm`（`gin_trgm_ops`），不要改回对中文无效的 `to_tsvector('simple', ...)`。

### 铁律 5：Playwright 动态渲染与生命周期规范
- **禁止**自行创建独立的 Playwright 浏览器进程池或引入外部独立浏览器调度器；统一通过 `scrapy-playwright` 的 `ScrapyPlaywrightDownloadHandler`（`meta={"playwright": True}`）驱动。
- 严格保留 `PLAYWRIGHT_MAX_CONTEXTS`、`PLAYWRIGHT_MAX_PAGES_PER_CONTEXT` 以及启动参数 `--disable-dev-shm-usage`、`--no-sandbox`，防止容器 `/dev/shm` OOM 崩溃。
- 默认优先使用 `wait_until="domcontentloaded"`（慎用全局 `"networkidle"`，避免含长连接/轮询埋点的站点超时）。
- 当需要目标站点原生浏览器指纹头时，通过 Spider `custom_settings` 配置 `PLAYWRIGHT_PROCESS_REQUEST_HEADERS = None`，不要强行伪造不一致的 UA。

### 铁律 6：离线解析 Worker 的资源与幂等规范
- `ParseWorker` 必须使用 `SELECT ... FOR UPDATE SKIP LOCKED` 原子领取任务，支持多实例安全并发。
- `ArticleParser` 必须调用 `trafilatura.bare_extraction(...)` 直接获取结果对象（禁止使用 `output_format="json"` 后再 `json.loads` 造成无谓编解码开销）。
- `ParseWorker` 常驻运行期间，必须每处理固定批次（如每 500 页）调用一次 `trafilatura.meta.reset_caches()`，防止内部缓存导致内存持续增长。
- 写入 `crawl_page_content` 必须通过 Pydantic 校验并使用 `ON CONFLICT (page_id, parser_version) DO UPDATE` 保持幂等，允许同一页面共存多个 `parser_version`。

---

## 5. 安全红线（SECURITY GUARDRAILS）

任何涉及 URL 处理、请求调度、浏览器渲染或 HTML 输出的修改，必须满足以下要求：

1. **SSRF 纵深防御（四层校验缺一不可）**：
   - 仅允许 `http://` 与 `https://` 协议。
   - 禁止访问 `127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`169.254.0.0/16`、`::1`、`fc00::/7` 等环回、私网及云元数据地址。
   - 必须在**种子校验、HTTP 请求中间件、3xx 重定向目标、以及 `PLAYWRIGHT_ABORT_REQUEST` (`should_abort_request`)** 中全部执行异步 DNS + IP 校验，防止 DNS Rebinding 和浏览器内 JS `fetch/XHR` 绕过。
2. **域名边界校验**：
   - 域名匹配必须基于解析后的完整 `hostname` 边界（精确匹配或 `.domain` 后缀），**禁止**使用 `"example.com" in url` 这种可被 `example.com.attacker.com` 绕过的写法。
3. **URL 规范化**：
   - 必须通过 `crawler/core/url_normalizer.py`（基于 `w3lib.url.canonicalize_url`）处理，**禁止**手写简陋的 `url.split("?")[0]` 丢弃所有查询参数。
4. **不可信输入隔离**：
   - HTML 与提取出的正文均属于不可信外部输入；注意下载大小限制（`DOWNLOAD_MAXSIZE = 5MB`）与解压上限，防止压缩炸弹；后续 AI 接口必须做好长度截断与 Prompt Injection 隔离。

---

## 6. Agent 修改代码后的自检清单（Verification Checklist）

在宣布任何功能开发或 Bug 修复完成之前，Agent 必须确认：

- [ ] 新增的 I/O 操作是否全部异步化（或通过 `asyncio.to_thread` 隔离），未阻塞 Scrapy 事件循环？
- [ ] 是否破坏了 MinIO CAS 路径格式或 PG 事务一致性（上传失败不得写入完成态）？
- [ ] 修改 URL 发现/过滤/渲染逻辑后，SSRF 防护（HTTP + Playwright `should_abort_request`）和域名边界是否依然生效？
- [ ] 所有结构化数据输入输出是否经过 Pydantic 校验？
- [ ] 若变更了数据库表结构，是否同步生成并验证了 Alembic 迁移脚本？
- [ ] 是否已运行 `uv run ruff check .` 与 `uv run pytest` 且全部通过？

---

## 7. V1 范围约束（Out of Scope）

除非用户明确要求进入下一版本，否则**不要主动引入以下重型组件或过度设计**：
- 不要引入 Redis / Celery / Kafka（V1 队列完全由 Scrapy `JOBDIR` 和 PG `SKIP LOCKED` 承担）。
- 不要引入全功能管理后台前端或复杂认证绕过逻辑（如打码平台、强反爬对抗）。
- 不要引入依赖本地浏览器的 Scrapling Fetcher（动态渲染已统一由 `scrapy-playwright` 负责）。

---

## 8. 学信网反爬结论与 EOL 替代数据源（2026-12 实验结论）

### 学信网（gaokao.chsi.com.cn）不可采集——已实验确认

学信网由**瑞数信息（RiverSecurity）动态安全 + 阿里云 WAF** 双层防护。经 12 组实验（含真实 Chrome + 真实
登录 Cookie + headful + 系统代理组合）全部被拦截（412 挑战页 / 39 字节空壳 / 400），结论：

- 瑞数检测的是 **CDP 自动化通道本身**，其信任 Cookie 与浏览器环境指纹绑定，**无法移植**到 Playwright/Scrapy；
- 不要继续投入学信网采集对抗（绕过成本高于价值，且存在法律风险）。

### EOL（中国教育在线·掌上高考）替代数据源

采集目标已切换为公开数据源（已验证 200 直出 JSON / HTML，普通 HTTP 即可抓取）：

| 数据源 | 内容 | 采集方式 |
|---|---|---|
| `api.eol.cn` JSON 接口 | 院校库、专业分数线、院校分数线 | `EolApiSpider`（自动分页） |
| `gaokao.eol.cn` 页面 | 招生章程等文章页 | `GeneralSpider` |

**JSON 接口结构**：`https://api.eol.cn/gkcx/api/?uri=apidata/api/gk/<接口>&page=N&size=M`
返回 `{"code":"0000","data":{"item":[...],"numFound":N}}`。可用 uri：
- `apidata/api/gk/school/lists` 院校库（~2988 所，numFound 准确，150 页）
- `apidata/api/gk/score/special` 专业分数线（numFound 固定为 **10000 截断值**，实际 ~200 页，超出后接口返回 `data: []` 空 list）
- `apidata/api/gk/score/province` 院校分数线（同上，numFound 截断、~200 页）
- `apidata/api/gk/school/detail` **不可用**（返回 1064 接口版本不存在）
- 限流：接口对非浏览器 UA 可能返 503，默认 UA `UniversalCrawler/1.2` 可正常采集；`size` 固定 20（传 100 返回空）

**接入实现**（见 `crawler/spiders/eol_api_spider.py`、`crawler/parser/eol_json_parser.py`）：
- `EolApiSpider` 继承 `GeneralSpider`：按 `numFound/size` 计算总页数自动翻页（仅更新 `page` 参数），
  JSON body 落库 `content_type=application/json`；`code != "0000"` 或非法 JSON 记为失败页。
- **空数据页终止**：`data` 非 dict 或 `item` 为空时视为分页终止信号（numFound 截断值的实际边界），
  不落库空页、不再产下一页。
- `ParseWorker` 按 `content_type` 分派：`application/json` -> `EolJsonParser`（`page_type=eol_json`、
  `parser_version=eol-json-v1`），**跳过 HTML 启发式分类**（parsel 对 JSON 调 `.css()` 会抛异常）。
- `cli.py` 按种子域名自动选 Spider：全部种子属于 `api.eol.cn` 时用 `EolApiSpider`，否则 `GeneralSpider`。
- 任务示例（API 或 CLI 均可）：seed `https://api.eol.cn/gkcx/api/?page=1&size=20&uri=apidata/api/gk/school/lists`，
  `render_mode=http`（JSON 无需浏览器渲染）。

### 任务终态语义（closespider 原因）

`spider_closed` 退出原因中 `finished` 与配置上限触发的 `closespider_pagecount / closespider_itemcount /
closespider_timeout` 均映射为 `completed`（任务健康、达到上限提前收尾）；其余原因映射 `failed` 并写
`last_error` 与异常流水。语义定义在 `crawler/core/task_manager.py::final_status_for_reason`，修改需同步更新
`tests/unit/test_task_manager_reason.py`。

### 掌上高考招生快讯数据通道（static-data.gaokao.cn）

`gaokao.eol.cn/e_html/gk/zszc/` 的章程链接全部指向 `www.gaokao.cn/school/{id}/sturule`（SPA 壳），但页面
数据实际来自阿里云 OSS 静态 JSON 通道，**无需 Playwright，普通 HTTP 直抓**（无反爬）：

- 列表：`https://static-data.gaokao.cn/www/2.0/school/{school_id}/news/list.json?a=www.gaokao.cn`，
  `data` 为条目数组（`id/school_id/type/title/year/update_time`），每校最多 100 条（超出截断）。
- 详情：`https://static-data.gaokao.cn/www/2.0/school/{school_id}/news/{type}/{news_id}.json?a=www.gaokao.cn`，
  `data.content` 为章程 HTML 全文。
- 快讯类型映射（68000=招生简章、68002=本科招生章程、68003=自主招生、68004=高水平运动员/艺术团、
  68005=艺术类、68008=保送生、68009=招生计划、68017/68022=招生信息等），见 `gk_news_spider.py::NEWS_TYPE_NAMES`。
- 接入实现：`GkNewsSpider`（继承 `EolApiSpider`，列表页扩散详情页）+ `GkNewsJsonParser`（`page_type=gk_news`、
  `parser_version=gk-news-v1`，列表/详情同解析器按 `data` 结构区分）；`ParseWorker` 按 host 分派，
  `cli.py` 按种子域名自动选 Spider。年份过滤由 spider 参数 `min_year`（默认 2017，新高考元年）控制。

### 掌上高考一分一段表数据通道（2026-12 探测结论）

志愿填报三大频道（位次表/选科要求/招生计划）实测结论，详见 `scripts/probe_gaokao_channels.py`：

- **位次表（一分一段）**：`https://static-data.gaokao.cn/www/2.0/section2021/{year}/{province_id}/{type_id}/{level_id}/lists.json?a=www.gaokao.cn`，
  无签名直抓；单页 300~530 条分数段（`score/num/total/rank_range/batch_name/controlscore/appositive_fraction`，
  appositive_fraction 为近两年同位分换算）。枚举字典
  `https://static-data.gaokao.cn/www/2.0/section2021/dicScoreSection.json`
  （`{province}.{year}.{type_key|level}`），全量 623 个组合（29 省 × 2016~2026）。
  种子生成：`uv run python scripts/generate_section_seeds.py --province 13 --out <json>`（缺省省 = 全量 623）。
  接入：`JsonApiSpider` + `json_api_config={"pagination":"none","list_path":"data.list"}`；
  已验证河北 24 种子试采 24/24 成功、0 失败。
- **选科要求**：已全量采集的 `api.eol.cn` 专业分数线（`score/special`）自带 `sg_info/sg_sxk/sg_type/sg_name`，无需新采集。
- **招生计划**：不可直抓——`api-gaokao.zjzw.cn/apidata/web` 的 `v1/plan/*` 即使逆向出 signsafe 签名
  （`md5(base64(HmacSHA1(url去协议, "D23ABC@#56")))`）也存在重放/环境防护（同浏览器重放 404）；
  旧接口 `schoolspecialplan/{school}/{year}/{province}.json` 已下线。需专用浏览器方案或换数据源，勿再投入纯 HTTP 对抗。
- 附带可用静态文件（均无签名直抓）：省控线 `provinceScore.json`/`province_control.json`、
  院校库 `school/list.json`/`list_v2.json`（含 985/211/双一流标签）、院校专业库 `school/{id}/pc_special.json`。

### 掌上高考院校专业目录数据通道（2026-12 采集完成）

院校开设专业目录：`https://static-data.gaokao.cn/www/2.0/school/{school_id}/pc_special.json?a=www.gaokao.cn`，
无签名直抓，每校一个 JSON（2988 所全量，任务 655 已 0 失败采完）：

- `data.special`：按专业类分组的开设专业列表，item 含 `special_name` 专业名、`special_id`（关联专业库）、
  `limit_year` 学制、`type_name`（本科/专科）、`level2_name`/`level2_code` 学科门类、`level3_name` 专业类、
  `xueke_rank_score` 学科评估等级（A+ 等）、`ruanke_level` 软科评级、`nation_feature` 国家级特色、
  `nation_first_class` 一流学科、`code` 专业类代码；
- `data.nation_feature`：国家级特色专业列表；`data.educational_strength`：学科实力指标
  （num_doctor 博士点数、num_master 硕士点数、a_subject 一流学科数、dualclass 双一流）；
- `data["1"]`：重点专业 TOP15；`data.special_detail`：按分组键的原始列表。
- 种子生成：`uv run python scripts/generate_school_special_seeds.py --out <json>`（`--limit N` 试采），
  院校 ID 来自 `school/list_v2.json`。接入：`JsonApiSpider` +
  `json_api_config={"pagination":"none","list_path":"data.special"}`（data 为对象时整包落库）。

### 通用 JSON API 采集（配置驱动，免写专用代码）

新数据源若为 JSON 接口，**优先评估 JsonApiConfig 声明式接入**，而非再写专用 Spider/Parser：

- 任务创建时声明 `json_api_config`（API `TaskCreateRequest` / 调度 `ScheduleTaskConfig` / CLI 均支持），
  字段：`pagination`（`page_param`|`none`）、`page_param`、`page_size_param`（空串则不传）、`page_size`、
  `list_path`（点分隔路径指向条目数组，如 `data.item`）、`total_path`（如 `data.numFound`，缺省以空列表页终止）、
  `detail_url_template`（条目字段占位符拼详情 URL，如 `.../detail/{id}.json`）、`ok_code`（业务码）。
- 实现：`JsonApiSpider`（`crawler/spiders/json_api_spider.py`，继承 `EolApiSpider`）+ `JsonApiParser`
  （`page_type=json_api`、`parser_version=json-api-v1`）；`cli.py::_select_spider_class` 优先按
  `json_api_config` 选 Spider。
- 分派链路：Spider 产 Item 带 `parse_hint=json_api` -> `pg_storage` -> `crawl_parse_task.parser_type`
  （非 auto 直通分派，不依赖 host 启发式）。
- 安全：`detail_url_template` 域名必须属于种子域名，API 创建层强制校验（否则 422），防跨域 SSRF 扩散。
- 兜底边界：仅覆盖常见分页 JSON 接口形态；复杂加密签名/鉴权流程仍需专用 Spider。

### 已修复的高危陷阱（不要回退）

- **`CLOSESPIDER_PAGECOUNT` 拼写**：`scrapy_settings.set` 的 key 拼错（如带空格）会静默失效并回落默认值
  1000，全量任务在千页处被提前截断。修改 `cli.py::cmd_run` 时必须逐字符核对 key。
- **asyncpg/LoopingCall 冲突**：在 Scrapy 扩展里用 Twisted `LoopingCall + defer.ensureDeferred` 调用
  SQLAlchemy 异步会话会报 `await wasn't used with future` / `got result for unknown protocol state 3`，
  周期性 DB 同步必须改用 `asyncio.create_task` 循环（见 `task_manager.py::_stats_loop`）。
- **NUL 字节入库**：部分网页正文含 `\x00`（PostgreSQL `invalid byte sequence for encoding UTF8: 0x00`），
  `parse_worker.py::_strip_nul` 在写入 `crawl_page_content` 前剥离（text 与 jsonb 元数据均需处理）。
```