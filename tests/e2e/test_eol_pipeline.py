"""EOL JSON API 采集端到端测试。

流程：靶场 JSON 分页接口 -> EolApiSpider 自动翻页采集（独立子进程，隔离
     Twisted reactor）-> PG 落库 -> 离线 ParseWorker 按 content_type 分派
     EolJsonParser 结构化入库。
"""

import asyncio
import contextlib
import shutil
import subprocess
import sys
from pathlib import Path

from crawler.core.config import settings
from crawler.core.url_normalizer import normalize_url
from crawler.storage.repositories import TaskRepository
from crawler.workers.parse_worker import ParseWorker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.e2e.mock_site import EOL_API_NUM_FOUND

E2E_TASK_PREFIX = "e2e_eol_"
SPIDER_RUNNER = Path(__file__).parent / "_spider_runner.py"


def _nullpool_session():
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, factory


async def _create_task(seed_url: str) -> int:
    engine, factory = _nullpool_session()
    try:
        async with factory() as session:
            return await TaskRepository.create_task(
                session,
                task_name=E2E_TASK_PREFIX + "json_api",
                seed_urls=[seed_url],
                allowed_domains=["127.0.0.1"],
                max_depth=1,
                max_pages=20,
                render_mode="http",
            )
    finally:
        await engine.dispose()


async def _verify_and_parse(task_id: int) -> dict:
    """验证页面落库 + 离线解析结果（本地 worker 与容器常驻 worker 共享 DB，
    解析可能由任一方完成，断言只看最终状态：无失败解析且结构化内容正确）。"""
    engine, factory = _nullpool_session()
    try:
        worker = ParseWorker(session_factory=factory)
        parsed = 0
        while True:
            n = await worker.process_batch()
            if n == 0:
                break
            parsed += n

        async with factory() as session:
            pages = (
                await session.execute(
                    text(
                        """
                        SELECT id, content_type, status_code
                        FROM crawl_page WHERE task_id = :tid ORDER BY id
                        """
                    ),
                    {"tid": task_id},
                )
            ).fetchall()
            contents = (
                await session.execute(
                    text(
                        """
                        SELECT c.page_type, c.parser_version, c.title, c.metadata
                        FROM crawl_page_content c
                        JOIN crawl_page p ON p.id = c.page_id
                        WHERE p.task_id = :tid
                        """
                    ),
                    {"tid": task_id},
                )
            ).fetchall()
            parse_tasks = (
                await session.execute(
                    text(
                        """
                        SELECT t.status, t.error_message
                        FROM crawl_parse_task t
                        JOIN crawl_page p ON p.id = t.page_id
                        WHERE p.task_id = :tid
                        """
                    ),
                    {"tid": task_id},
                )
            ).fetchall()
    finally:
        await engine.dispose()

    # 45 条 / 20 每页 = 3 页（分页自动停止于末页）
    expected_pages = (EOL_API_NUM_FOUND + 20 - 1) // 20
    assert len(pages) == expected_pages, f"分页页数不符: {len(pages)}"
    assert all(p.content_type and "application/json" in p.content_type for p in pages)
    assert all(p.status_code == 200 for p in pages)

    assert len(contents) == expected_pages
    for c in contents:
        assert c.page_type == "eol_json"
        assert c.parser_version == "eol-json-v1"
        assert c.title == "院校库列表"
        assert c.metadata["num_found"] == EOL_API_NUM_FOUND
    # 所有解析任务必须终态成功（无论由本地还是容器 worker 完成）
    assert len(parse_tasks) == expected_pages
    for t in parse_tasks:
        assert t.status == "completed", f"解析任务未完成: {t.status} {t.error_message}"
    return {"page_count": len(pages)}


def test_eol_json_pipeline(mock_site):
    seed_url = normalize_url(
        f"{mock_site.base_url}/gkcx/api/?page=1&size=20&uri=apidata/api/gk/school/lists"
    )
    jobdir = None
    try:
        task_id = asyncio.run(_create_task(seed_url))
        jobdir = f"data/jobs/{E2E_TASK_PREFIX}{task_id}"

        # 独立子进程运行采集：两个 e2e 测试各自 start/stop CrawlerProcess 会
        # 触发 ReactorNotRestartable，且进程内重建 reactor 会与 Playwright 事件
        # 循环冲突，子进程天然隔离 reactor 生命周期。
        proc = subprocess.run(
            [sys.executable, str(SPIDER_RUNNER), str(task_id), seed_url, jobdir, "20"],
            capture_output=True,
            text=True,
            timeout=300,
            cwd=str(Path(__file__).resolve().parents[2]),
        )
        assert proc.returncode == 0, f"采集子进程失败: {proc.stdout[-3000:]} {proc.stderr[-3000:]}"

        # 关闭靶场：离线解析不依赖源站
        mock_site.stop()

        result = asyncio.run(_verify_and_parse(task_id))
        assert result["page_count"] == 3
    finally:
        # 清理任务数据与 JOBDIR
        with contextlib.suppress(Exception):
            asyncio.run(_cleanup(task_id))
        if jobdir:
            shutil.rmtree(jobdir, ignore_errors=True)


async def _cleanup(task_id: int) -> None:
    engine, factory = _nullpool_session()
    try:
        async with factory() as session:
            await session.execute(text("DELETE FROM crawl_task WHERE id = :tid"), {"tid": task_id})
            await session.commit()
    finally:
        await engine.dispose()
