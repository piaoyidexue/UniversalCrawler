# =============================================================================
# UniversalCrawler 应用镜像（多阶段构建）
#
# 阶段 1（builder）：安装 uv -> 同步依赖 -> 安装 Playwright Chromium 及系统依赖
# 阶段 2（runtime）：仅保留虚拟环境、浏览器二进制与项目源码的精简运行镜像
#
# 同一镜像支持两种运行角色（由启动命令区分）：
#   1. ParseWorker（默认 CMD）：离线解析常驻进程
#   2. Crawl Runner：一次性采集任务（docker compose --profile crawler run ...）
# =============================================================================

# ---- 阶段 1：依赖与浏览器构建 ----
FROM python:3.12-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_HTTP_TIMEOUT=300 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    UV_DEFAULT_INDEX=https://repo.huaweicloud.com/repository/pypi/simple/ \
    PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright

# 安装 uv（官方独立二进制）
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 先复制依赖清单（README 供项目元数据读取），最大化利用 Docker 构建缓存
COPY pyproject.toml uv.lock README.md ./
# 同步全部依赖（含 dev 组：pytest/ruff，容器内可跑质量门禁）
RUN uv sync --frozen --no-install-project

# 安装 Chromium 浏览器二进制及其系统运行依赖（libnss3、libgbm 等）。
# 注意：python:3.12-slim 缺 libatomic1，playwright 的 Node driver 加载即报错，必须先补装。
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && uv run playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

# ---- 阶段 2：精简运行镜像 ----
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# 复制虚拟环境与浏览器二进制
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /ms-playwright /ms-playwright

# 补充 Chromium 运行所需的系统库（浏览器二进制已复制，仅补系统依赖）；
# 同样需要 libatomic1 支撑 playwright Node driver。
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && /app/.venv/bin/playwright install-deps chromium \
    && rm -rf /var/lib/apt/lists/*

# 复制项目源码（.dockerignore 已排除 .venv/.git/.env/data 等）
COPY . .

# JOBDIR 断点续爬数据目录（crawler 角色需挂载卷持久化）
VOLUME ["/app/data"]

# 默认角色：离线解析 Worker（常驻）
CMD ["python", "-m", "crawler.workers.parse_worker"]
