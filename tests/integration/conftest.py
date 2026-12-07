"""集成测试共享夹具：探测 Docker PG/MinIO 可达性，不可达自动跳过。

- PG 探测使用 NullPool 临时引擎，避免连接池绑定到探测用的事件循环；
- 测试数据统一使用 `it_` 前缀任务名，自动级联清理；
- MinIO 测试对象由测试通过 `cleanup_keys` 登记，结束后统一删除。
"""

import asyncio
import contextlib

import pytest
from crawler.core.config import settings
from crawler.storage import minio_client as mc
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
    """会话级自动探测：任一依赖不可达则跳过整个集成测试目录。"""
    problems = asyncio.run(_probe_infra())
    if problems:
        pytest.skip("integration infra unavailable: " + "; ".join(problems))


@pytest.fixture(scope="session", autouse=True)
async def _dispose_global_engine():
    """清空全局引擎连接池，避免跨事件循环连接复用。

    e2e 用例用 asyncio.run（独立临时事件循环）执行默认工厂的 DB 操作，连接归还全局池
    后绑定其临时循环；本阶段（session 循环）再 checkout 时 pool_pre_ping 会报
    "Future attached to a different loop"。dispose 关闭池中全部连接（同步 close 不涉
    循环切换），后续请求在测试循环内新建连接。
    """
    from crawler.storage.postgres import engine as global_engine

    await global_engine.dispose()
    yield


@pytest.fixture
def minio_client():
    return mc.build_minio_client()


@pytest.fixture
async def nullpool_factory():
    """独立 NullPool 会话工厂（与 pg_session 共享同一引擎，供 Worker/触发器注入）。"""
    engine, factory = _nullpool_factory()
    yield factory
    await engine.dispose()


@pytest.fixture
async def pg_session(nullpool_factory):
    """供测试直接使用的 PG 会话（未提交变更由测试自行 commit）。"""
    async with nullpool_factory() as session:
        yield session


@pytest.fixture
async def cleanup_keys(minio_client):
    """登记测试写入的 MinIO 对象键，测试结束后自动删除。"""
    keys: list[str] = []
    yield keys
    for key in keys:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(minio_client.remove_object, settings.minio_bucket, key)


@pytest.fixture(autouse=True)
async def _pg_cleanup():
    """每个测试后清理 `it_` 前缀任务（FK 级联删除页面/URL/解析任务）。"""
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
