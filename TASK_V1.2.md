为了给 `UniversalCrawler` 增加可视化后台管理功能，同时**不破坏 V1.2 已确立的异步隔离与安全铁律**，建议将后台系统作为 **阶段六（M6：后台管理控制台）** 纳入工程体系。

---

## 一、后台管理架构方案简述（与 V1.2 无缝衔接）

在开始拆解任务前，先明确 4 个关键架构决策，避免后续返工：

1. **后端接口层（FastAPI + 现有异步仓储复用）**：
   - 直接引入 `fastapi` + `uvicorn`，**复用**现有 `crawler/storage/postgres.py`（`asyncpg`）、`repositories.py`、`minio_client.py`、`ssrf_guard.py` 与 `Pydantic v2` 模型，零重复造轮子。
2. **爬虫进程隔离（新增 `CrawlDispatcher` 常驻调度器）**：
   - **严禁**在 FastAPI Web 进程内直接运行 Scrapy `CrawlerProcess`（Twisted Reactor 与多 Worker Web 服务会产生事件循环冲突且无法安全重启）。
   - 新增轻量级 `crawler/workers/crawl_dispatcher.py` 进程：轮询 `crawl_task` 中 `pending` 任务（使用 `FOR UPDATE SKIP LOCKED`），通过子进程拉起 `scrapy crawl general`；通过数据库信号字段控制 `pause`/`cancel`（向子进程发送 `SIGTERM` 让 Scrapy 优雅保存 `JOBDIR` 退出）。
3. **前端技术栈（React + TypeScript + Vite + Ant Design / Tailwind）**：
   - 放在独立 `web/` 目录，前后端通过 `/api/v1/*` 通信，开发期 Vite 代理转发，生产环境打包后由 Nginx 或 FastAPI 静态托管。
4. **安全红线（不可信 HTML 沙盒与接口鉴权）**：
   - 后台必须有登录鉴权（JWT / Session），防止未授权人员通过新建任务把爬虫当成 SSRF 代理。
   - 预览 MinIO 中的原始 HTML 时，**严禁**直接渲染到管理后台 DOM 中（防存储型 XSS），必须采用**源码高亮查看**或**严格沙盒 `<iframe sandbox="">`**（禁用脚本与同源权限）。

---

## 二、阶段六：后台管理页面详细任务清单（T6.1 ~ T6.15）

本阶段共拆分为 **3 个子模块、15 个可执行任务**：
- **6A：后端 API 与任务调度器（T6.1 ~ T6.6）**
- **6B：前端管理控制台 UI（T6.7 ~ T6.12）**
- **6C：联调安全加固与打包部署（T6.13 ~ T6.15）**

---

### 6A. 后端 API 与任务调度器

#### T6.1 后台工程初始化与鉴权模块
- **前置依赖**：阶段一（T1.4 数据库就绪）
- **交付产物**：`pyproject.toml`（新增 `fastapi`、`uvicorn`、`pyjwt`、`passlib`）、`crawler/api/app.py`、`crawler/api/auth.py`、`crawler/api/deps.py`
- **具体工作**：
  1. 通过 `uv add fastapi "uvicorn[standard]" pyjwt` 安装 API 依赖。
  2. 搭建 FastAPI 应用入口，配置生命周期（`lifespan`）复用并优雅关闭全局 PostgreSQL 连接池与 MinIO 客户端。
  3. 实现管理员登录接口（`POST /api/v1/auth/login`）与 JWT Bearer 鉴权依赖（V1 管理员账密可先通过 `.env` 配置初始化）。
  4. 配置统一异常处理器与标准分页响应体（`PageResponse[T]`）。
- **验收标准**：未携带有效 Token 请求业务接口均返回 `401 Unauthorized`；登录可正常签发 Token。

#### T6.2 独立任务分发与进程管理守护器 (`CrawlDispatcher`)
- **前置依赖**：T3.5（CLI/Spider 可运行）
- **交付产物**：`crawler/workers/crawl_dispatcher.py`、Alembic 迁移（为 `crawl_task` 增加 `control_signal`、`worker_pid`、`heartbeat_at` 字段）
- **具体工作**：
  1. 编写常驻守护进程 `python -m crawler.workers.crawl_dispatcher`，限制单机同时运行的任务子进程数量（如最多 2 个）。
  2. 轮询 `crawl_task WHERE task_status = 'pending' FOR UPDATE SKIP LOCKED`，拉起 `uv run scrapy crawl general ...` 子进程并绑定独立 `JOBDIR=data/jobs/task_{id}` 与独立日志文件 `data/logs/task_{id}.log`。
  3. 每 3 秒巡检运行中任务的 `control_signal`（`pause` / `cancel`）：若收到信号则向子进程发送 `SIGTERM`（Scrapy 自动保存 `JOBDIR` 优雅退出），并将状态流转为 `paused` 或 `cancelled`。
  4. 处理进程异常退出兜底（标记 `failed` 并记录退出码）。
- **验收标准**：通过修改数据库 `task_status` 与 `control_signal`，即可自动拉起、优雅暂停、断点恢复爬虫任务，且不影响 FastAPI 进程稳定性。

#### T6.3 任务管理 API（CRUD、控制与日志流）
- **前置依赖**：T6.1、T6.2、T2.1、T2.2
- **交付产物**：`crawler/api/routers/tasks.py`、`crawler/api/schemas.py`
- **具体工作**：
  1. `GET /api/v1/tasks`：分页查询任务列表，支持按 `task_status`、关键词筛选，返回进度百分比与统计数。
  2. `POST /api/v1/tasks`：创建任务。**强制**对所有 `seed_urls` 执行 `normalize_url` 与 `is_safe_url_async`（SSRF 拦截），自动推导/校验 `allowed_domains`，写入 `crawl_task` 与初始 `crawl_url`。
  3. `GET /api/v1/tasks/{task_id}`：任务详情（含实时状态、配置、域名分布统计、失败错误 Top N 聚合）。
  4. `POST /api/v1/tasks/{task_id}/pause`、`/resume`、`/cancel`：发送控制信号或重置 `paused -> pending`（复用 `JOBDIR` 续爬）。
  5. `DELETE /api/v1/tasks/{task_id}`：软删除任务（设置 `deleted_at`，禁止删除运行中任务）。
  6. `GET /api/v1/tasks/{task_id}/logs`：按行/尾部偏移读取对应任务运行日志（支持增量拉取）。
- **验收标准**：提交含内网 IP 的 `seed_urls` 返回 `400/422`；创建合法任务后调度器自动开始采集，支持页面端暂停与续爬。

#### T6.4 URL 队列与抓取页面查询 API（含 MinIO 原始快照读取）
- **前置依赖**：T6.1、T3.2
- **交付产物**：`crawler/api/routers/pages.py`
- **具体工作**：
  1. `GET /api/v1/tasks/{task_id}/urls`：分页查看 `crawl_url`（支持按 `status`、`depth`、域名、URL 关键字筛选）。
  2. `POST /api/v1/tasks/{task_id}/urls/retry`：批量重置指定 `failed` URL 状态并触发增量补抓。
  3. `GET /api/v1/pages` & `GET /api/v1/pages/{page_id}`：查看 `crawl_page` 抓取详情（`origin_url` -> `final_url`、状态码、`fetch_method`、耗时、`response_headers`、外链与入链关系 `crawl_page_link`）。
  4. `GET /api/v1/pages/{page_id}/raw`：通过 `asyncio.to_thread` 从 MinIO 拉取 `.html.gz` 并按 `crawl_page.compression` 与 `encoding` 解压解码，返回纯文本源码（用于前端安全预览）及下载流接口。
- **验收标准**：能准确反查任意页面的重定向落地地址、响应头以及从 MinIO 实时解压出的原始 HTML。

#### T6.5 结构化内容检索、版本对比与离线重解析 API
- **前置依赖**：T6.1、T4.4、T4.5
- **交付产物**：`crawler/api/routers/contents.py`
- **具体工作**：
  1. `GET /api/v1/contents`：基于 `pg_trgm` 对 `title` 做模糊搜索，支持按 `page_type`、`task_id`、`parser_version`、`confidence` 区间筛选。
  2. `GET /api/v1/contents/{page_id}/versions`：获取同一 `page_id` 下所有 `parser_version`（如 `article-v1` vs `article-v2` vs `generic-v1`）的结构化结果用于对比。
  3. `GET /api/v1/parse-tasks`：查看离线解析队列状态（`pending` / `running` / `failed` / `completed`）与失败堆栈信息。
  4. `POST /api/v1/parse-tasks/reparse`：批量触发离线重解析（支持按 `task_id`、筛选条件或指定 `page_ids` 插入新 `parser_version` 解析任务）。
  5. `GET /api/v1/contents/export`：支持将筛选后的结构化内容流式导出为 `JSONL` 或 `CSV`。
- **验收标准**：在目标网站断网状态下，通过 API 触发重解析后，`ParseWorker` 自动完成消费并产生新版本数据。

#### T6.6 仪表盘统计与系统运维 API
- **前置依赖**：T6.1、T4.5
- **交付产物**：`crawler/api/routers/system.py`
- **具体工作**：
  1. `GET /api/v1/dashboard/stats`：聚合任务状态分布、总抓取页数、今日采集趋势、解析队列积压数、MinIO CAS 去重效果（原始总字节 `SUM(content_length)` vs 唯一哈希去重后估计大小）。
  2. `GET /api/v1/system/workers`：展示 `CrawlDispatcher` 与 `ParseWorker` 运行状态、近期处理速率与僵尸任务数。
  3. `POST /api/v1/system/maintenance/recover-zombies`：一键调用 T4.5 僵尸任务回收逻辑。
  4. `POST /api/v1/system/maintenance/gc-preview` & `/gc-run`：预览及清理 MinIO 孤儿 CAS 对象。
- **验收标准**：仪表盘所有统计查询响应时间 `< 300ms`，无全表慢扫描。

---

### 6B. 前端管理控制台 UI（`web/`）

#### T6.7 前端项目初始化与统一布局骨架
- **前置依赖**：T6.1（API 契约确认）
- **交付产物**：`web/package.json`、`web/vite.config.ts`、`web/src/layouts/MainLayout.tsx`、`web/src/api/client.ts`
- **具体工作**：
  1. 初始化 Vite + React + TypeScript 项目，接入 UI 组件库（推荐 **Ant Design 5** 或 **shadcn/ui + Tailwind CSS**，后台表格/JSON/表单场景 AntD 开发效率最高）。
  2. 封装统一 HTTP Client（自动附加 JWT Token、401 跳转登录页、统一错误 Toast）。
  3. 搭建登录页与后台主框架（侧边栏菜单：仪表盘、任务管理、页面快照、解析与内容库、系统运维）。
- **验收标准**：`npm run build` 无 TypeScript 报错，登录态流转正常。

#### T6.8 仪表盘总览页（Dashboard）
- **前置依赖**：T6.6、T6.7
- **交付产物**：`web/src/pages/DashboardPage.tsx`
- **具体工作**：
  1. 核心指标卡片：运行中任务数、累计采集网页数、CAS 内容去重率、待解析队列积压量。
  2. 近 7 日采集/解析量趋势折线图与页面类型（`article`/`product`/`list`/`generic`）分布饼图。
  3. 活跃任务实时进度列表与 Worker 在线状态指示灯。
- **验收标准**：页面每 10 秒自动静默刷新指标，图表展示准确。

#### T6.9 抓取任务列表与新建任务弹窗/抽屉
- **前置依赖**：T6.3、T6.7
- **交付产物**：`web/src/pages/TasksPage.tsx`、`web/src/components/CreateTaskModal.tsx`
- **具体工作**：
  1. 任务表格：展示任务名称、状态徽标、渲染模式（`auto`/`http`/`browser`）、进度条（`crawled_urls / max_pages`）、失败数、创建时间及操作列（暂停/恢复/取消/详情/删除）。
  2. 新建任务表单：支持批量粘贴多行 `seed_urls`、选择采集范围（`domain`/`subdomain`）、`max_depth`、`max_pages`、`render_mode`、高级 JSON 配置（如自定义忽略查询参数）。
  3. 表单前端基础校验 + 后端 SSRF 错误友好提示。
- **验收标准**：可在页面上完成“创建 -> 自动运行 -> 暂停 -> 恢复 -> 取消”完整闭环操作。

#### T6.10 任务详情页（URL 队列监控与日志终端）
- **前置依赖**：T6.3、T6.4、T6.7
- **交付产物**：`web/src/pages/TaskDetailPage.tsx`
- **具体工作**：
  1. 顶部任务概览卡片与控制按钮。
  2. Tab 1 - **URL 队列 (`crawl_url`)**：支持按状态（`pending`/`completed`/`failed`）筛选，查看失败原因 `last_error`，支持勾选或一键重试失败 URL。
  3. Tab 2 - **已抓取页面 (`crawl_page`)**：展示状态码、HTTP vs Playwright 占比、`fetch_duration` 耗时与跳转信息。
  4. Tab 3 - **实时日志面板**：类终端黑色背景日志流，支持自动滚屏与定时轮询尾部日志。
- **验收标准**：可清晰定位任务中哪些 URL 失败及具体报错原因，日志刷新无卡顿。

#### T6.11 网页快照与安全沙盒预览页（Page Inspector）
- **前置依赖**：T6.4、T6.7
- **交付产物**：`web/src/pages/PageDetailModal.tsx`（或独立详情页）
- **具体工作**：
  1. 展示基础元信息：`origin_url`、`final_url`、SHA-256 哈希、MinIO CAS Object Key、压缩前后体积、HTTP `response_headers` 格式化 JSON 树。
  2. 展示链接图谱列表（该页发现的外链 `crawl_page_link` 及锚文本）。
  3. **原始 HTML 双模式安全预览**：
     - **源码视图**：带行号的 HTML 代码高亮展示；
     - **沙盒视图**：使用 `<iframe sandbox="" srcDoc={rawHtml} />` 隔离预览（禁止执行任何 JS 脚本、禁止访问父页面 Cookie/Storage）。
  4. 提供“下载原始 `.html`”与“立即触发重解析”快捷按钮。
- **验收标准**：包含恶意 `<script>alert(document.cookie)</script>` 的抓取网页在沙盒预览时脚本被完全阻断。

#### T6.12 结构化内容库、多版本对比与重解析台
- **前置依赖**：T6.5、T6.7
- **交付产物**：`web/src/pages/ContentsPage.tsx`、`web/src/pages/ParseQueuePage.tsx`
- **具体工作**：
  1. **内容库页 (`ContentsPage`)**：支持按标题关键词（`pg_trgm`）、`page_type`、任务 ID 检索；侧滑抽屉展示提取出的标题、作者、发布时间、正文纯文本与 JSON-LD `metadata`。
  2. **解析版本 Diff 对比视图**：当同一网页存在多个 `parser_version` 时，支持左右并排对比字段提取差异。
  3. **解析队列管理页 (`ParseQueuePage`)**：展示 `crawl_parse_task` 状态监控、失败原因列表、以及“按任务/条件发起批量重解析”向导弹窗（指定目标 `parser_type` 与新 `parser_version`）。
  4. 接入一键导出按钮（导出筛选结果为 JSONL / CSV）。
- **验收标准**：支持检索已提取正文、并排对比不同解析版本差异、一键触发离线重解析并下载结构化数据集。

---

### 6C. 系统运维页面、容器编排与安全验收

#### T6.13 系统运维与安全配置页
- **前置依赖**：T6.6、T6.7
- **交付产物**：`web/src/pages/SystemPage.tsx`
- **具体工作**：
  1. 展示 `CrawlDispatcher` 与 `ParseWorker` 运行状态监控卡片。
  2. 提供运维操作按钮（带二次确认弹窗）：回收僵尸解析任务、MinIO CAS 孤儿对象扫描预览与安全清理。
  3. 展示当前生效的安全策略只读视图（SSRF 防护网段、单页最大限制 5MB、Robots 遵循状态、Playwright 上下文上限）。
- **验收标准**：可从页面触发一次僵尸任务恢复和孤儿对象扫描预览，返回真实数量。

#### T6.14 后台服务容器化与 Docker Compose 全栈整合
- **前置依赖**：T6.1~T6.13、T5.4
- **交付产物**：更新 `Dockerfile`、`web/Dockerfile`、`nginx.conf`、`docker-compose.yml`、`.env.example`
- **具体工作**：
  1. 编写前端多阶段构建（Node Build -> Nginx 静态托管 + `/api` 反向代理至 FastAPI）。
  2. 在 `docker-compose.yml` 中编排完整服务拓扑：`postgres`、`minio`、`minio-init`、`api`（FastAPI）、`crawl-dispatcher`（含 Chromium 依赖与 `--disable-dev-shm-usage`）、`parse-worker`、`web`（Nginx 统一入口）。
  3. 确保 `crawl-dispatcher` 容器具备独立的出站网络策略说明，禁止访问内网敏感网段。
- **验收标准**：执行 `docker compose up -d --build` 后，浏览器访问单一入口（如 `http://localhost:8080`）即可使用完整后台系统。

#### T6.15 后台端到端测试与安全验收
- **前置依赖**：T6.14
- **交付产物**：`tests/api/test_tasks_api.py`、`tests/api/test_contents_api.py`、`tests/api/test_auth_ssrf.py`
- **具体工作**：
  1. 编写 FastAPI `AsyncClient` 接口测试：覆盖鉴权拦截、SSRF 种子拦截、任务暂停/恢复状态机、MinIO 快照解压返回、离线重解析触发。
  2. 人工/自动化 E2E 走查：登录后台 -> 新建测试靶场抓取任务 -> 观察实时进度与日志 -> 暂停并恢复任务 -> 沙盒预览原始 HTML -> 在内容库搜索正文并导出 JSONL。
- **验收标准**：`uv run ruff check .` 与 `uv run pytest` 全量绿灯，所有页面无 Console 报错与权限绕过漏洞。

---

## 三、阶段六里程碑交付标准（M6 Definition of Done）

| 子阶段 | 包含任务 | 核心验收成果 |
|---|---|---|
| **6A：后端与调度** | T6.1 ~ T6.6 | FastAPI 异步接口与 `CrawlDispatcher` 跑通，支持创建、暂停/断点续爬、日志流、MinIO 原始 HTML 解压与重解析触发。 |
| **6B：管理后台 UI** | T6.7 ~ T6.12 | 完整可视化控制台上线，支持仪表盘、任务管理、URL 排错、沙盒快照预览、正文搜索、版本 Diff 对比与数据导出。 |
| **6C：全栈打包验收** | T6.13 ~ T6.15 | 全服务 `docker compose` 一键启动，API 鉴权、SSRF 拦截与 HTML 沙盒防 XSS 验收全部通过。 |

> **协作建议**：若由 AI Agent 分批实现，建议先完成 **T6.1 -> T6.2 -> T6.3**（打通后端建任务与调度器拉起 Scrapy），再并发推进 **T6.4~T6.6** 与 **T6.7~T6.12**，最后用 **T6.14~T6.15** 收口集成测试。需要的话我可以继续为你补充 `crawler/api/` 的核心接口代码设计或同步更新到 `agent.md`。