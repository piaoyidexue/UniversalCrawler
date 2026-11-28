"""FastAPI 后台管理 API 应用入口。

- lifespan 复用全局 PostgreSQL 连接池并在关闭时优雅释放；
- 统一异常处理器：HTTP 错误 / Pydantic 校验错误 / 未捕获异常统一 JSON 错误体；
- 业务接口全部挂载在 /api/v1 前缀下。

启动：`uv run uvicorn crawler.api.app:app --host 0.0.0.0 --port 8000`
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from crawler.api.auth import router as auth_router
from crawler.api.routers.contents import router as contents_router
from crawler.api.routers.pages import router as pages_router
from crawler.api.routers.system import router as system_router
from crawler.api.routers.tasks import router as tasks_router
from crawler.api.schemas import ErrorResponse
from crawler.core.config import settings
from crawler.storage.postgres import engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：复用全局连接池，关闭时优雅释放（杜绝连接泄漏）。"""
    logger.info("api starting (pg=%s)", settings.pg_dsn)
    yield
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
