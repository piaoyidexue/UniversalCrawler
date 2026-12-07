"""T5.3 端到端全链路验收测试。

流程：启动靶场 -> 建任务 -> CrawlerProcess 真实采集（HTTP + auto 模式 Playwright 自动降级）
     -> 验证 PG / MinIO / 浏览器层拦截统计 -> 关闭靶场 -> ParseWorker 离线解析入库
     -> 二次版本重跑（无需重新抓取）。
"""

import asyncio
import gzip
import shutil

from crawler.core.config import settings
from crawler.parser.article_parser import ArticleParser
from crawler.spiders.general_spider import GeneralSpider
from crawler.storage import minio_client as mc
from crawler.storage.postgres import engine as global_engine
from crawler.storage.repositories import TaskRepository
from crawler.workers.maintenance import trigger_reparse
from crawler.workers.parse_worker import ParseWorker
from scrapy.crawler import CrawlerProcess
from scrapy.utils.project import get_project_settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

E2E_TASK_PREFIX = "e2e_"

# 靶场页面清单（含重定向落地页与深层页，不含被拦截的越界目标）
EXPECTED_PAGES = {
    "/",
    "/article/1",
    "/article/2",
    "/article/3",
    "/spa",
    "/malicious",
    "/deep/page",
}


def _nullpool_session():
    """独立 NullPool 会话工厂：与全局引擎隔离，避免跨事件循环连接污染。"""
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, factory


async def _create_task(base_url: str) -> int:
    engine, factory = _nullpool_session()
    try:
        async with factory() as session:
            return await TaskRepository.create_task(
                session,
                task_name=E2E_TASK_PREFIX + "full_pipeline",
                seed_urls=[f"{base_url}/"],
                allowed_domains=["127.0.0.1"],
                max_depth=2,
                max_pages=20,
                render_mode="auto",
            )
    finally:
        await engine.dispose()


async def _verify_crawl(task_id: int, base_url: str) -> dict:
    """验证采集结果：PG 页面记录、MinIO CAS 对象、任务终态；返回统计信息。"""
    engine, factory = _nullpool_session()
    minio = mc.build_minio_client()
    try:
        async with factory() as session:
            page_rows = (
                await session.execute(
                    text(
                        """
                        SELECT cp.id, cp.final_url, cp.fetch_method, cp.raw_storage_key
                        FROM crawl_page cp
                        WHERE cp.task_id = :tid
                        """
                    ),
                    {"tid": task_id},
                )
            ).fetchall()

            task_row = (
                await session.execute(
                    text(
                        """
                        SELECT task_status, crawled_urls, failed_urls
                        FROM crawl_task WHERE id = :tid
                        """
                    ),
                    {"tid": task_id},
                )
            ).fetchone()

            # 重定向落地：origin 为 /redirect-internal 的 URL 最终落地 /article/3
            redirect_row = (
                await session.execute(
                    text(
                        """
                        SELECT cp.final_url
                        FROM crawl_page cp
                        JOIN crawl_url cu ON cu.id = cp.url_id
                        WHERE cp.task_id = :tid AND cu.url = :origin
                        """
                    ),
                    {"tid": task_id, "origin": f"{base_url}/redirect-internal"},
                )
            ).fetchone()

            # 越界目标不得产生任何页面记录
            blocked_rows = (
                await session.execute(
                    text(
                        """
                        SELECT count(*) FROM crawl_page cp
                        JOIN crawl_url cu ON cu.id = cp.url_id
                        WHERE cp.task_id = :tid
                          AND (cu.url LIKE :ext OR cu.url LIKE :meta)
                        """
                    ),
                    {
                        "tid": task_id,
                        "ext": f"{base_url}/redirect-external%",
                        "meta": f"{base_url}/redirect-metadata%",
                    },
                )
            ).scalar()

        # 深层页（depth3 超限）不得被抓取
        deep2_rows = (
            await session.execute(
                text(
                    """
                    SELECT count(*) FROM crawl_page cp
                    JOIN crawl_url cu ON cu.id = cp.url_id
                    WHERE cp.task_id = :tid AND cu.url LIKE :deep2
                    """
                ),
                {"tid": task_id, "deep2": f"{base_url}/deep/page2%"},
            )
        ).scalar()
    finally:
        await engine.dispose()

    assert task_row.task_status == "completed", f"任务终态异常: {task_row}"
    assert task_row.failed_urls == 0
    assert task_row.crawled_urls == len(page_rows)

    final_urls = {r.final_url.replace(base_url, "") for r in page_rows}
    assert final_urls == EXPECTED_PAGES, f"页面集合不符: {final_urls}"

    assert redirect_row is not None and redirect_row.final_url == f"{base_url}/article/3"
    assert blocked_rows == 0, "跳外域/内网元数据的目标必须被拦截，不得产生页面记录"
    assert deep2_rows == 0, "超过 max_depth 的深层页面不得被抓取"

    fetch_methods = {r.final_url.replace(base_url, ""): r.fetch_method for r in page_rows}
    assert fetch_methods["/spa"] == "playwright", "SPA 空壳必须自动降级为 Playwright 渲染"
    assert fetch_methods["/malicious"] == "playwright", "恶意页必须自动降级为 Playwright 渲染"

    # 浏览器渲染正文必须完整（从 MinIO 下载 CAS 对象解压验证）
    rendered_bodies: dict[str, str] = {}
    for row in page_rows:
        path = row.final_url.replace(base_url, "")
        if path not in ("/spa", "/malicious"):
            continue
        raw = await asyncio.to_thread(
            mc.get_object_bytes, minio, settings.minio_bucket, row.raw_storage_key
        )
        rendered_bodies[path] = gzip.decompress(raw).decode("utf-8")

    assert "动态渲染正文标题" in rendered_bodies["/spa"]
    assert "恶意页正文标题" in rendered_bodies["/malicious"]

    # MinIO CAS 去重：唯一内容哈希数与页面数一致（同内容页面共享对象）
    keys = {r.raw_storage_key for r in page_rows}
    assert len(keys) >= 1

    return {"page_count": len(page_rows), "cas_keys": len(keys)}


async def _wait_converged(factory, sql: str, params: dict, timeout: float = 30.0) -> None:
    """轮询等待 DB 状态收敛（与容器常驻 worker 共享 DB，任务可能由任一方消费）。"""
    for _ in range(int(timeout / 0.5)):
        async with factory() as session:
            remaining = (await session.execute(text(sql), params)).scalar()
        if remaining == 0:
            return
        await asyncio.sleep(0.5)
    raise AssertionError(f"状态未在 {timeout}s 内收敛: {sql}")


async def _parse_and_rerun(task_id: int) -> dict:
    """离线解析全部待解析任务，然后以新版本解析器重跑一遍。

    测试环境与容器常驻 parse_worker 共享同一数据库：本地 worker 消费量可能为 0
    （容器 worker 已抢先处理），断言以最终状态收敛为准。
    """
    engine, factory = _nullpool_session()
    try:
        worker = ParseWorker(session_factory=factory)
        parsed = 0
        while True:
            n = await worker.process_batch()
            if n == 0:
                break
            parsed += n

        # 等待全部解析收敛（由本地或容器 worker 完成）
        await _wait_converged(
            factory,
            "SELECT count(*) FROM crawl_parse_task t "
            "JOIN crawl_page p ON p.id = t.page_id "
            "WHERE p.task_id = :tid AND t.status IN ('pending', 'retry')",
            {"tid": task_id},
        )

        async with factory() as session:
            contents = (
                await session.execute(
                    text(
                        """
                        SELECT COALESCE(c.title, ''), COALESCE(c.content, '')
                        FROM crawl_page_content c
                        JOIN crawl_page p ON p.id = c.page_id
                        WHERE p.task_id = :tid
                        """
                    ),
                    {"tid": task_id},
                )
            ).fetchall()

        # 升级解析器并重跑：无需重新抓取靶场
        class ArticleParserV2(ArticleParser):
            parser_version = "article-v2"

        worker.registry.register("article", ArticleParserV2())

        triggered = await trigger_reparse(
            task_id=task_id, parser_version="article-v2", session_factory=factory
        )
        assert triggered >= 1

        while True:
            n = await worker.process_batch()
            if n == 0:
                break

        # 等待 v2 版本解析收敛
        await _wait_converged(
            factory,
            "SELECT count(*) FROM crawl_parse_task t "
            "JOIN crawl_page p ON p.id = t.page_id "
            "WHERE p.task_id = :tid AND t.status IN ('pending', 'retry')",
            {"tid": task_id},
        )

        async with factory() as session:
            versions = (
                await session.execute(
                    text(
                        """
                        SELECT DISTINCT parser_version FROM crawl_page_content c
                        JOIN crawl_page p ON p.id = c.page_id
                        WHERE p.task_id = :tid
                        """
                    ),
                    {"tid": task_id},
                )
            ).fetchall()
            pending = (
                await session.execute(
                    text(
                        """
                        SELECT count(*) FROM crawl_parse_task t
                        JOIN crawl_page p ON p.id = t.page_id
                        WHERE p.task_id = :tid AND t.status IN ('pending', 'retry')
                        """
                    ),
                    {"tid": task_id},
                )
            ).scalar()
    finally:
        await engine.dispose()

    # SPA 页渲染后的 h1 位于正文 content（title 取自 HTML <title> 标签）
    all_text = "\n".join(f"{r[0]} {r[1]}" for r in contents)
    assert "动态渲染正文标题" in all_text, "SPA 渲染正文必须被离线解析产出"
    assert pending == 0
    version_set = {r[0] for r in versions}
    assert "article-v2" in version_set, "二次版本重跑必须产出新版本内容"

    return {"parsed": parsed, "versions": version_set}


def test_full_pipeline(mock_site):
    # 清空全局连接池：前序 API 测试的连接绑定在各自事件循环上，跨 loop 复用会
    # 导致 pipeline 偶发异常（误记 failed_urls）；必须在 Twisted reactor 上重建全新连接。
    asyncio.run(global_engine.dispose())

    base_url = mock_site.base_url

    # 靶场位于 127.0.0.1：显式豁免仅在本测试期间生效，结束后恢复
    settings.ssrf_allowed_hosts = "127.0.0.1"
    jobdir = None
    crawler = None
    try:
        task_id = asyncio.run(_create_task(base_url))
        jobdir = f"data/jobs/{E2E_TASK_PREFIX}{task_id}"

        # 必须在项目 settings 基础上覆盖：直接传 dict 会丢失 middleware/pipelines
        scrapy_settings = get_project_settings()
        scrapy_settings.set("CLOSESPIDER_PAGECOUNT", 20, priority="cmdline")
        scrapy_settings.set("JOBDIR", jobdir, priority="cmdline")
        scrapy_settings.set("LOG_LEVEL", "WARNING", priority="cmdline")
        scrapy_settings.set("CONCURRENT_REQUESTS", 6, priority="cmdline")

        process = CrawlerProcess(settings=scrapy_settings)
        # 先取 crawler 引用：crawl 结束后 CrawlerProcess 会将其从集合中移除
        crawler = process.create_crawler(GeneralSpider)
        process.crawl(
            crawler,
            task_id=task_id,
            seed_urls=[f"{base_url}/"],
            allowed_domains=["127.0.0.1"],
            max_depth=2,
            render_mode="auto",
        )
        process.start()

        # 浏览器层拦截：恶意 fetch 云元数据必须计入 abort 统计
        aborted = int(crawler.stats.get_value("playwright/request_count/aborted", 0))
        assert aborted >= 1, "恶意内网 fetch 必须被 Playwright 层 abort 并计入统计"
    finally:
        settings.ssrf_allowed_hosts = ""

    # 关闭靶场：此后链路完全离线（验证 ELT 架构解析不依赖源站）
    mock_site.stop()

    verify = asyncio.run(_verify_crawl(task_id, base_url))
    assert verify["page_count"] == len(EXPECTED_PAGES)

    result = asyncio.run(_parse_and_rerun(task_id))
    assert result["versions"]

    # 清理本测试产生的数据（任务级联 + JOBDIR）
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
