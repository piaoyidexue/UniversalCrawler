"""FastAPI 后台管理 API 应用入口。

- lifespan 复用全局 PostgreSQL 连接池并在关闭时优雅释放；
- 统一异常处理器：HTTP 错误 / Pydantic 校验错误 / 未捕获异常统一 JSON 错误体；
- 业务接口全部挂载在 /api/v1 前缀下。

启动：`uv run uvicorn crawler.api.app:app --host 0.0.0.0 --port 8000`
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from crawler.advisor.plans import PlanNotFoundError, PlanValidationError
from crawler.api.auth import router as auth_router
from crawler.api.routers.advisor import router as advisor_router
from crawler.api.routers.advisor import share_router as advisor_share_router
from crawler.api.routers.audiobook import router as audiobook_router
from crawler.api.routers.bt import router as bt_router
from crawler.api.routers.bt_dht import router as bt_dht_router
from crawler.api.routers.contents import router as contents_router
from crawler.api.routers.gaokao import router as gaokao_router
from crawler.api.routers.internal import router as internal_router
from crawler.api.routers.library import router as library_router
from crawler.api.routers.pages import router as pages_router
from crawler.api.routers.pan import router as pan_router
from crawler.api.routers.resfinder import router as resfinder_router
from crawler.api.routers.schedules import router as schedules_router
from crawler.api.routers.sources import router as sources_router
from crawler.api.routers.system import router as system_router
from crawler.api.routers.tasks import router as tasks_router
from crawler.api.schemas import ErrorResponse
from crawler.audiobook.sync_service import TICK_INTERVAL_SECONDS as AB_TICK_INTERVAL_SECONDS
from crawler.audiobook.sync_service import service as audiobook_service
from crawler.bt.collect_service import TICK_INTERVAL_SECONDS as BT_TICK_INTERVAL_SECONDS
from crawler.bt.collect_service import service as bt_service
from crawler.core.config import settings
from crawler.gaokao.service import TICK_INTERVAL_SECONDS
from crawler.gaokao.service import service as gaokao_service
from crawler.storage.postgres import engine

logger = logging.getLogger(__name__)


async def _gaokao_sync_loop() -> None:
    """定期同步 daemon：按配置间隔自动刷新志愿填报业务表。"""
    while True:
        await asyncio.sleep(TICK_INTERVAL_SECONDS)
        try:
            await gaokao_service.tick_schedule()
        except Exception:
            logger.exception("gaokao periodic sync tick failed")


async def _audiobook_sync_loop() -> None:
    """有声书 daemon：每次 tick 先做到期自动下架，再按配置触发采集。"""
    while True:
        await asyncio.sleep(AB_TICK_INTERVAL_SECONDS)
        try:
            await audiobook_service.tick_schedule()
        except Exception:
            logger.exception("audiobook periodic sync tick failed")


async def _bt_collect_loop() -> None:
    """BT 资源发现 daemon：按 bt_config 单行配置定期触发多源采集。"""
    while True:
        await asyncio.sleep(BT_TICK_INTERVAL_SECONDS)
        try:
            await bt_service.tick_schedule()
        except Exception:
            logger.exception("bt periodic collect tick failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：复用全局连接池，关闭时优雅释放（杜绝连接泄漏）。"""
    logger.info("api starting (pg=%s)", settings.pg_dsn)
    sync_task = asyncio.create_task(_gaokao_sync_loop())
    ab_sync_task = asyncio.create_task(_audiobook_sync_loop())
    bt_collect_task = asyncio.create_task(_bt_collect_loop())
    yield
    sync_task.cancel()
    ab_sync_task.cancel()
    bt_collect_task.cancel()
    await engine.dispose()
    logger.info("api stopped, engine disposed")


app = FastAPI(
    title="UniversalCrawler Admin API",
    version="1.2.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.api_cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(tasks_router)
app.include_router(pages_router)
app.include_router(contents_router)
app.include_router(system_router)
app.include_router(schedules_router)
app.include_router(gaokao_router)
app.include_router(library_router)
app.include_router(advisor_share_router)  # 公开分享（不鉴权）
app.include_router(advisor_router)
app.include_router(internal_router)  # Java SaaS 内部服务（X-Service-Token）
app.include_router(sources_router)
app.include_router(audiobook_router)  # 有声书平台（ab_*）
app.include_router(bt_router)  # BT 资源发现（bt_*）
app.include_router(bt_dht_router)  # DHT 网络观测（bt_dht_*）
app.include_router(resfinder_router)  # 资源发现管理（res_*）
app.include_router(pan_router)  # 公开网盘搜索（不鉴权，限流）


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """统一 HTTP 异常响应体。"""
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(
            code=f"HTTP_{exc.status_code}", message=str(exc.detail), detail=None
        ).model_dump(),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """请求体/参数校验失败：422。"""
    return JSONResponse(
        status_code=422,
        content=ErrorResponse(
            code="VALIDATION_ERROR",
            message="request validation failed",
            detail=exc.errors(),
        ).model_dump(),
    )


@app.exception_handler(PlanNotFoundError)
async def plan_not_found_handler(request: Request, exc: PlanNotFoundError) -> JSONResponse:
    """方案/志愿项不存在：404。"""
    return JSONResponse(
        status_code=404,
        content=ErrorResponse(code="NOT_FOUND", message=str(exc)).model_dump(),
    )


@app.exception_handler(PlanValidationError)
async def plan_validation_handler(request: Request, exc: PlanValidationError) -> JSONResponse:
    """方案/志愿项参数不合法：400。"""
    return JSONResponse(
        status_code=400,
        content=ErrorResponse(code="BAD_REQUEST", message=str(exc)).model_dump(),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """未捕获异常兜底：500 + 日志（不向客户端泄漏堆栈）。"""
    logger.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content=ErrorResponse(code="INTERNAL_ERROR", message="internal server error").model_dump(),
    )


@app.get("/api/v1/health", tags=["system"])
async def health() -> dict:
    """存活探针（无需鉴权）。"""
    return {"status": "ok"}
