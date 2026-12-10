"""失败 URL 重试成功后的记录修复集成测试。

验证补抓成功落库时 crawl_url 从 failed 恢复为 completed 且清除历史失败信息，
覆盖"手动重试 -> 成功 -> 记录修复"闭环的后半段（前半段重置逻辑见 API 测试）。
"""

from crawler.storage.repositories import PageRepository, TaskRepository
from sqlalchemy import text


async def _create_task(pg_session, name: str, seed: str) -> int:
    task_id = await TaskRepository.create_task(
        pg_session, task_name=name, seed_urls=[seed], allowed_domains=["site.test"]
    )
    await pg_session.commit()
    return task_id


async def _get_seed_url_id(pg_session, task_id: int, seed: str) -> int:
    return (
        await pg_session.execute(
            text("SELECT id FROM crawl_url WHERE task_id = :tid AND url = :u"),
            {"tid": task_id, "u": seed},
        )
    ).scalar_one()


async def test_retry_success_clears_last_error_and_status(pg_session):
    """补抓成功落库：crawl_url failed -> completed 且 last_error 被清除。"""
    seed = "https://site.test/blocked"
    task_id = await _create_task(pg_session, "it_retry_repair", seed)
    url_id = await _get_seed_url_id(pg_session, task_id, seed)

    # 前置状态：该 URL 曾抓取失败（模拟首轮 WAF 拦截）
    await TaskRepository.mark_url_failed(
        pg_session,
        task_id=task_id,
        url=seed,
        normalized_url=seed,
        depth=0,
        last_error="HTTP 412",
    )
    await pg_session.commit()

    # 补抓成功：写入页面结果并置 completed（retry 流程中 pg_storage 的真实调用）
    await PageRepository.save_crawled_page_bundle(
        pg_session,
        task_id=task_id,
        url_id=url_id,
        final_url=seed,
        status_code=200,
        content_type="text/html",
        encoding="utf-8",
        content_length=128,
        content_hash="rh",
        compression="gzip",
        raw_storage_key=None,
        is_truncated=False,
        response_headers={},
        fetch_method="scrapy_http",
        fetch_duration=50,
        discovered_links=[],
    )
    await pg_session.commit()

    row = (
        await pg_session.execute(
            text(
                """
                SELECT status, last_error FROM crawl_url WHERE id = :uid
                """
            ),
            {"uid": url_id},
        )
    ).fetchone()
    assert row is not None
    assert row.status == "completed"
    assert row.last_error is None
