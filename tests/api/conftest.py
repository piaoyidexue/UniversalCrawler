"""后台 API 接口测试共享夹具：基础设施探测、ASGI 客户端与测试数据清理。

- 复用集成测试模式：PG/MinIO 不可达自动跳过；
- httpx.AsyncClient + ASGITransport 直接驱动 FastAPI 应用（无真实网络监听）；
- 测试数据统一使用 `it_` 前缀任务名，测试后自动级联清理；
- MinIO 测试对象由测试通过 `cleanup_keys` 登记，结束后统一删除。
"""

import asyncio
import contextlib

import pytest
from crawler.api.app import app
from crawler.core.config import settings
from crawler.storage import minio_client as mc
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

TEST_TASK_PREFIX = "it_"


def _nullpool_factory():
    """独立 NullPool 会话工厂：与全局引擎隔离，避免跨事件循环连接污染。"""
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, factory


async def _probe_infra() -> list[str]:
    """探测 PG 与 MinIO 可达性，返回问题列表（空列表表示就绪）。"""
    problems: list[str] = []

    probe_engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    try:
        async with probe_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        problems.append(f"PostgreSQL 不可达: {exc}")
    finally:
        await probe_engine.dispose()

    try:
        client = mc.build_minio_client()
        await asyncio.to_thread(client.list_buckets)
        if not await asyncio.to_thread(client.bucket_exists, settings.minio_bucket):
            await asyncio.to_thread(client.make_bucket, settings.minio_bucket)
    except Exception as exc:
        problems.append(f"MinIO 不可达: {exc}")

    return problems


@pytest.fixture(scope="session", autouse=True)
def require_infra() -> None:
    """会话级自动探测：任一依赖不可达则跳过整个 API 测试目录。"""
    problems = asyncio.run(_probe_infra())
    if problems:
        pytest.skip("api infra unavailable: " + "; ".join(problems))


@pytest.fixture
async def client():
    """ASGI 直驱客户端：app 生命周期不启动（DbSession 按请求开连接即可）。"""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture
async def auth_headers(client: AsyncClient):
    """登录并返回携带 Bearer Token 的请求头。"""
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
async def nullpool_factory():
    """独立 NullPool 会话工厂（供测试直接操作数据库）。"""
    engine, factory = _nullpool_factory()
    yield factory
    await engine.dispose()


@pytest.fixture
async def pg_session(nullpool_factory):
    """供测试直接使用的 PG 会话（未提交变更由测试自行 commit）。"""
    async with nullpool_factory() as session:
        yield session


@pytest.fixture
async def cleanup_keys():
    """登记测试写入的 MinIO 对象键，测试结束后自动删除。"""
    minio = mc.build_minio_client()
    keys: list[str] = []
    yield keys
    for key in keys:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(minio.remove_object, settings.minio_bucket, key)


@pytest.fixture(autouse=True)
async def _pg_cleanup():
    """每个测试后清理 `it_` 前缀任务（FK 级联删除页面/URL/解析任务/内容）。"""
    yield
    engine, factory = _nullpool_factory()
    try:
        async with factory() as session:
            await session.execute(
                text("DELETE FROM crawl_task WHERE task_name LIKE :p"),
                {"p": TEST_TASK_PREFIX + "%"},
            )
            await session.commit()
    finally:
        await engine.dispose()
