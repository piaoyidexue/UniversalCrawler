"""E2E 测试共享夹具：基础设施探测与靶场站点管理。"""

import asyncio

import pytest
from crawler.core.config import settings
from crawler.storage import minio_client as mc
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.e2e.mock_site import MockSite


@pytest.fixture(scope="session", autouse=True)
def require_infra() -> None:
    """E2E 依赖 Docker PG/MinIO 与 Chromium；任一不可达则跳过。"""
    problems: list[str] = []

    async def _probe() -> None:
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
        except Exception as exc:
            problems.append(f"MinIO 不可达: {exc}")

    asyncio.run(_probe())

    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception as exc:
        problems.append(f"Playwright 不可用: {exc}")

    if problems:
        pytest.skip("e2e infra unavailable: " + "; ".join(problems))


@pytest.fixture(scope="module")
def mock_site():
    site = MockSite()
    site.start()
    yield site
    site.stop()
