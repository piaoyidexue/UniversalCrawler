"""T5.2 集成测试：ParseWorker 编解码一致性、全流程入库、多版本重跑与并发消费。

连接 Docker 中的真实 PostgreSQL 与 MinIO 运行。
"""

import asyncio
import gzip

from crawler.core.config import settings
from crawler.parser.article_parser import ArticleParser
from crawler.pipelines.raw_storage import build_cas_key
from crawler.storage import minio_client as mc
from crawler.storage.repositories import TaskRepository
from crawler.utils.hash_utils import sha256_bytes, sha256_text
from crawler.workers.maintenance import trigger_reparse
from crawler.workers.parse_worker import ParseWorker
from sqlalchemy import text

ARTICLE_HTML = (
    "<html><head><title>解析 Worker 集成测试文章</title></head>"
    "<body><article><h1>解析 Worker 集成测试文章</h1>"
    "<p>这是用于验证离线解析全链路的第一段正文，包含足够的文本内容供提取。</p>"
    "<p>这是第二段正文，用于确保 trafilatura 可以提取出有效的正文内容。</p>"
    "</article></body></html>"
)


async def _seed_page(
    session,
    *,
    task_id: int,
    url: str,
    body: bytes,
    encoding: str = "utf-8",
    compression: str = "gzip",
) -> int:
    """写入 crawl_url + crawl_page（跳过 pipeline，直接构造已抓取数据），返回 page_id。"""
    url_id = await TaskRepository._upsert_url(session, task_id=task_id, url=url, depth=0)
    if url_id is None:  # 种子 URL 已由 create_task 预写入：查询已有 id
        url_id = (
            await session.execute(
                text("SELECT id FROM crawl_url WHERE task_id = :tid AND url_hash = :h"),
                {"tid": task_id, "h": sha256_text(url)},
            )
        ).scalar()
    assert url_id is not None
    row = (
        await session.execute(
            text(
                """
                INSERT INTO crawl_page (
                    task_id, url_id, final_url, status_code, content_type,
                    encoding, content_length, content_hash, compression,
                    raw_storage_key, is_truncated, response_headers, fetch_method
                ) VALUES (
                    :task_id, :url_id, :final_url, 200, 'text/html; charset=utf-8',
                    :encoding, :content_length, :content_hash, :compression,
                    :raw_storage_key, false, '{}', 'scrapy_http'
                )
                RETURNING id
                """
            ),
            {
                "task_id": task_id,
                "url_id": url_id,
                "final_url": url,
                "encoding": encoding,
                "content_length": len(body),
                "content_hash": sha256_bytes(body),
                "compression": compression,
                "raw_storage_key": build_cas_key(sha256_bytes(body)),
            },
        )
    ).fetchone()
    return int(row.id)


async def _seed_task_with_page(
    pg_session, *, task_name: str, page_url: str, body: bytes
) -> tuple[int, int]:
    """创建任务 + 页面 + pending 解析任务，返回 (task_id, page_id)。"""
    task_id = await TaskRepository.create_task(
        pg_session,
        task_name=task_name,
        seed_urls=[page_url],
        allowed_domains=["worker.test"],
    )
    page_id = await _seed_page(pg_session, task_id=task_id, url=page_url, body=body)
    await pg_session.execute(
        text(
            "INSERT INTO crawl_parse_task (page_id, parser_type, parser_version) "
            "VALUES (:pid, 'auto', 'v1')"
        ),
        {"pid": page_id},
    )
    await pg_session.commit()
    return task_id, page_id


async def _put_raw_object(minio_client, cleanup_keys, body: bytes) -> str:
    """gzip 压缩后写入 MinIO，返回 CAS key（与 RawStoragePipeline 行为一致）。"""
    key = build_cas_key(sha256_bytes(body))
    cleanup_keys.append(key)
    await asyncio.to_thread(
        mc.put_object_bytes,
        minio_client,
        settings.minio_bucket,
        key,
        gzip.compress(body, 6),
    )
    return key


async def test_gzip_roundtrip_consistency(minio_client, cleanup_keys, pg_session, nullpool_factory):
    """HttpCompressionMiddleware 解压后的 HTML 写入 CAS，ParseWorker 读取解码一致。"""
    body = ARTICLE_HTML.encode("utf-8")
    key = await _put_raw_object(minio_client, cleanup_keys, body)

    task_id = await TaskRepository.create_task(
        pg_session,
        task_name="it_roundtrip",
        seed_urls=["http://worker.test/roundtrip"],
        allowed_domains=["worker.test"],
    )
    page_id = await _seed_page(
        pg_session,
        task_id=task_id,
        url="http://worker.test/roundtrip",
        body=body,
    )
    await pg_session.commit()
    assert key == build_cas_key(sha256_bytes(body))

    worker = ParseWorker(session_factory=nullpool_factory)
    html = await worker._fetch_raw_html(key, "gzip", "utf-8")
    assert html == ARTICLE_HTML, "压缩入库再解压解码后必须与原始 HTML 完全一致"
    assert page_id > 0


async def test_worker_end_to_end_and_multiversion_rerun(
    minio_client, cleanup_keys, pg_session, nullpool_factory
):
    """ParseWorker 全流程：领取 -> 解析 -> 入库 -> completed；升级解析器后重跑多版本共存。"""
    body = ARTICLE_HTML.encode("utf-8")
    await _put_raw_object(minio_client, cleanup_keys, body)
    task_id, page_id = await _seed_task_with_page(
        pg_session,
        task_name="it_worker_e2e",
        page_url="http://worker.test/e2e",
        body=body,
    )

    # ---- 第一轮：默认解析器（article-v1） ----
    worker = ParseWorker(session_factory=nullpool_factory)
    processed = await worker.process_batch()
    assert processed == 1

    content_rows = (
        await pg_session.execute(
            text("SELECT * FROM crawl_page_content WHERE page_id = :pid"),
            {"pid": page_id},
        )
    ).fetchall()
    parse_task = (
        await pg_session.execute(
            text(
                "SELECT status FROM crawl_parse_task WHERE page_id = :pid AND parser_version = 'v1'"
            ),
            {"pid": page_id},
        )
    ).fetchone()
    assert len(content_rows) == 1
    assert content_rows[0].parser_version == "article-v1"
    assert content_rows[0].title == "解析 Worker 集成测试文章"
    assert parse_task.status == "completed"

    # ---- 第二轮：模拟升级后的解析器（article-v2），通过触发器重跑历史页面 ----
    class ArticleParserV2(ArticleParser):
        parser_version = "article-v2"

    worker.registry.register("article", ArticleParserV2())
    triggered = await trigger_reparse(
        task_id=task_id, parser_version="article-v2", session_factory=nullpool_factory
    )
    assert triggered == 1

    processed = await worker.process_batch()
    assert processed == 1

    versions = (
        await pg_session.execute(
            text("SELECT parser_version FROM crawl_page_content WHERE page_id = :pid ORDER BY id"),
            {"pid": page_id},
        )
    ).fetchall()
    pending_left = (
        await pg_session.execute(
            text(
                "SELECT count(*) FROM crawl_parse_task "
                "WHERE page_id = :pid AND status IN ('pending', 'retry')"
            ),
            {"pid": page_id},
        )
    ).scalar()
    assert {r[0] for r in versions} == {"article-v1", "article-v2"}, (
        "同一页面不同解析器版本必须共存"
    )
    assert pending_left == 0


async def test_concurrent_workers_no_duplicate_claim(
    minio_client, cleanup_keys, pg_session, nullpool_factory
):
    """两个 ParseWorker 并发消费 200 条任务：无重复领取、全部 completed、内容不重复。

    注意：测试环境与容器常驻 parse_worker 共享同一数据库，容器 worker 同样是合法
    消费者（SKIP LOCKED 抢占）。本地两个 worker 的合计消费量不得超出任务总数，
    最终状态断言轮询等待全部任务收敛（由任意 worker 完成）。
    """
    n_pages = 200
    body = ARTICLE_HTML.encode("utf-8")
    await _put_raw_object(minio_client, cleanup_keys, body)

    seed_urls = [f"http://worker.test/concurrent/{i}" for i in range(n_pages)]
    task_id = await TaskRepository.create_task(
        pg_session,
        task_name="it_concurrent",
        seed_urls=seed_urls,
        allowed_domains=["worker.test"],
    )
    for url in seed_urls:
        page_id = await _seed_page(pg_session, task_id=task_id, url=url, body=body)
        await pg_session.execute(
            text(
                "INSERT INTO crawl_parse_task (page_id, parser_type, parser_version) "
                "VALUES (:pid, 'auto', 'v1')"
            ),
            {"pid": page_id},
        )
    await pg_session.commit()

    async def consume_until_empty(worker: ParseWorker) -> int:
        total = 0
        while True:
            processed = await worker.process_batch()
            if processed == 0:
                return total
            total += processed

    worker_a = ParseWorker(session_factory=nullpool_factory)
    worker_b = ParseWorker(session_factory=nullpool_factory)
    total_a, total_b = await asyncio.gather(
        consume_until_empty(worker_a), consume_until_empty(worker_b)
    )
    assert total_a + total_b <= n_pages, "本地 Worker 合计不得超出任务总数（无重复领取）"
    assert total_a > 0 and total_b > 0, "两个本地 Worker 必须都实际消费到任务"

    # 最终一致性：等待全部任务收敛（容器常驻 worker 可能抢走剩余任务）
    unfinished = n_pages
    for _ in range(60):
        unfinished = (
            await pg_session.execute(
                text(
                    "SELECT count(*) FROM crawl_parse_task t "
                    "JOIN crawl_page p ON p.id = t.page_id "
                    "WHERE p.task_id = :tid AND t.status != 'completed'"
                ),
                {"tid": task_id},
            )
        ).scalar()
        if unfinished == 0:
            break
        await asyncio.sleep(0.5)
    content_count = (
        await pg_session.execute(
            text(
                "SELECT count(*) FROM crawl_page_content c "
                "JOIN crawl_page p ON p.id = c.page_id "
                "WHERE p.task_id = :tid"
            ),
            {"tid": task_id},
        )
    ).scalar()
    assert unfinished == 0, "所有解析任务必须完成，无滞留"
    assert content_count == n_pages, "每个页面恰好产出 1 条结构化内容，无重复领取"


async def test_parse_failure_records_task_error(
    minio_client, cleanup_keys, pg_session, nullpool_factory
):
    """解析异常写入 crawl_task_error 流水：缺失原始对象与 MinIO 读取失败两种场景。"""
    task_id = await TaskRepository.create_task(
        pg_session,
        task_name="it_parse_failure",
        seed_urls=["http://worker.test/parsefail"],
        allowed_domains=["worker.test"],
    )

    # ---- 场景 1：raw_storage_key 缺失（页面未保存原始内容）----
    url_id = (
        await pg_session.execute(
            text("SELECT id FROM crawl_url WHERE task_id = :tid LIMIT 1"),
            {"tid": task_id},
        )
    ).scalar_one()
    page_row = (
        await pg_session.execute(
            text(
                """
                INSERT INTO crawl_page (
                    task_id, url_id, final_url, status_code, content_type,
                    encoding, content_length, content_hash, compression,
                    raw_storage_key, is_truncated, response_headers, fetch_method
                ) VALUES (
                    :task_id, :url_id, 'http://worker.test/parsefail', 200,
                    'text/html; charset=utf-8', 'utf-8', 0, 'h', 'gzip',
                    NULL, false, '{}', 'scrapy_http'
                )
                RETURNING id
                """
            ),
            {"task_id": task_id, "url_id": url_id},
        )
    ).fetchone()
    page_id = int(page_row.id)
    await pg_session.execute(
        text(
            "INSERT INTO crawl_parse_task (page_id, parser_type, parser_version) "
            "VALUES (:pid, 'auto', 'v1')"
        ),
        {"pid": page_id},
    )

    # ---- 场景 2：raw_storage_key 存在但 MinIO 无对象（读取异常）----
    body = ARTICLE_HTML.encode("utf-8")
    page_id_2 = await _seed_page(
        pg_session, task_id=task_id, url="http://worker.test/parsefail2", body=body
    )
    await pg_session.execute(
        text(
            "INSERT INTO crawl_parse_task (page_id, parser_type, parser_version) "
            "VALUES (:pid, 'auto', 'v1')"
        ),
        {"pid": page_id_2},
    )
    await pg_session.commit()
    # 不写入 MinIO 对象，_fetch_raw_html 将抛 S3Error

    worker = ParseWorker(session_factory=nullpool_factory)
    processed = await worker.process_batch()
    assert processed == 2

    error_rows = (
        await pg_session.execute(
            text(
                """
                SELECT stage, error_type, message, context
                FROM crawl_task_error
                WHERE task_id = :tid
                ORDER BY id
                """
            ),
            {"tid": task_id},
        )
    ).fetchall()
    assert len(error_rows) == 2, "两种解析异常各写一条流水"
    assert all(r.stage == "parse" and r.error_type == "parse_error" for r in error_rows)
    assert error_rows[0].message == "missing raw object"
    assert "NoSuchKey" in error_rows[1].message or "object" in error_rows[1].message.lower()
    assert all("page_id" in r.context and "parse_task_id" in r.context for r in error_rows)

    # 解析任务状态：missing raw 直接 failed；MinIO 异常首次 retry
    statuses = (
        (
            await pg_session.execute(
                text(
                    """
                SELECT status FROM crawl_parse_task
                WHERE page_id IN (:p1, :p2)
                """
                ),
                {"p1": page_id, "p2": page_id_2},
            )
        )
        .scalars()
        .all()
    )
    assert set(statuses) == {"failed", "retry"}
