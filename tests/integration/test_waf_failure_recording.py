"""WAF 失败记录集成测试：mark_url_failed 与 Pipeline 失败分支落库验证。

连接 Docker 中的真实 PostgreSQL 运行（不可达自动跳过）。
"""

from crawler.pipelines import pg_storage
from crawler.pipelines.pg_storage import PostgresStoragePipeline
from crawler.storage.repositories import TaskRepository
from sqlalchemy import text


class _Stats:
    """内存统计桩：记录 pipeline 的失败计数。"""

    def __init__(self) -> None:
        self.values: dict[str, int] = {}

    def inc_value(self, key: str, count: int = 1) -> None:
        self.values[key] = self.values.get(key, 0) + count


async def _create_task(pg_session, name: str, seed: str) -> int:
    task_id = await TaskRepository.create_task(
        pg_session, task_name=name, seed_urls=[seed], allowed_domains=["site.test"]
    )
    await pg_session.commit()
    return task_id


async def test_mark_url_failed_records_status_and_error(pg_session):
    """失败 URL 落库：crawl_url.status=failed 且 last_error 可见（供任务详情/重试消费）。"""
    seed = "https://site.test/blocked"
    task_id = await _create_task(pg_session, "it_waf_mark_failed", seed)

    await TaskRepository.mark_url_failed(
        pg_session,
        task_id=task_id,
        url=seed,
        normalized_url=seed,
        depth=0,
        last_error="HTTP 412",
    )
    await pg_session.commit()

    row = (
        await pg_session.execute(
            text("SELECT status, last_error FROM crawl_url WHERE task_id = :tid"),
            {"tid": task_id},
        )
    ).fetchone()
    assert row is not None
    assert row.status == "failed"
    assert row.last_error == "HTTP 412"


async def test_pipeline_failure_item_records_without_page(
    pg_session, nullpool_factory, monkeypatch
):
    """失败 Item 经 Pipeline：仅落失败记录并计 failed 数，不写 crawl_page。

    pipeline 内部使用全局 session_factory，此处注入 NullPool 工厂避免
    全量测试时全局连接池跨事件循环污染。
    """
    monkeypatch.setattr(pg_storage, "session_factory", nullpool_factory)
    seed = "https://site.test/"
    task_id = await _create_task(pg_session, "it_waf_pipeline", seed)

    stats = _Stats()
    pipeline = PostgresStoragePipeline(stats)
    await pipeline.process_item(
        {
            "task_id": task_id,
            "origin_url": "https://site.test/p/1",
            "normalized_url": "https://site.test/p/1",
            "depth": 1,
            "status_code": 412,
            "last_error": "HTTP 412",
        }
    )

    rows = (
        await pg_session.execute(
            text("SELECT status, last_error FROM crawl_url WHERE task_id = :tid ORDER BY id"),
            {"tid": task_id},
        )
    ).fetchall()
    failed = [r for r in rows if r.status == "failed"]
    assert len(failed) == 1
    assert failed[0].last_error == "HTTP 412"
    assert stats.values["universal_crawler/pages_failed"] == 1

    page_count = (
        await pg_session.execute(
            text("SELECT COUNT(*) FROM crawl_page WHERE task_id = :tid"), {"tid": task_id}
        )
    ).scalar()
    assert page_count == 0

    # 失败同时写入任务异常流水（crawl/http_error，含 url 与状态码上下文）
    err_row = (
        await pg_session.execute(
            text(
                """
                SELECT stage, error_type, message, context
                FROM crawl_task_error WHERE task_id = :tid
                """
            ),
            {"tid": task_id},
        )
    ).fetchone()
    assert err_row is not None
    assert err_row.stage == "crawl"
    assert err_row.error_type == "http_error"
    assert err_row.message == "HTTP 412"
    assert err_row.context == {"url": "https://site.test/p/1", "status_code": 412, "depth": 1}
