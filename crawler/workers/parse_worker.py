"""独立常驻离线解析 Worker（FOR UPDATE SKIP LOCKED 消费 crawl_parse_task）。

- 完全离线：从 MinIO 读取原始网页，绝不访问目标网站；
- 按 `compression` 字段（而非 HTTP 响应头）解压，按 `encoding` 解码；
- 分类 -> 专用解析器 -> 失败降级 GenericParser -> Pydantic 校验 -> 幂等写入；
- 异常重试至多 3 次后转 failed，并记录截断后的 error_message；
- 内存保护：每处理 500 条调用一次 `trafilatura.meta.reset_caches()`。

运行：`uv run python -m crawler.workers.parse_worker`
"""

import asyncio
import contextlib
import gzip
import logging
import signal
from urllib.parse import urlsplit

from sqlalchemy import text
from trafilatura.meta import reset_caches

from crawler.core.config import settings
from crawler.intel.constants import is_intel_page
from crawler.models.schemas import ParsedPageContent
from crawler.parser.classifier import classify_page
from crawler.parser.registry import build_default_registry
from crawler.storage import minio_client as mc
from crawler.storage import repositories
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

MAX_ERROR_MESSAGE_LEN = 1000


def _strip_nul(value: str | None) -> str | None:
    """PostgreSQL text/jsonb 不接受 NUL（\x00）字节，写入前剥离。

    部分网页 HTML 正文混入 NUL 字节（如 \u0000 转义残留），直接入库会报
    "invalid byte sequence for encoding UTF8: 0x00"，此处做全局防护。
    """
    if value is None:
        return None
    return value.replace("\x00", "")


class ParseWorker:
    """常驻解析 Worker，支持多实例安全并发。"""

    def __init__(self, batch_size: int | None = None, session_factory=None) -> None:
        self.batch_size = batch_size or settings.parse_worker_batch_size
        self.max_retries = settings.parse_worker_max_retries
        self.cache_reset_interval = settings.parse_worker_cache_reset_interval
        self.bucket = settings.minio_bucket
        self.minio = mc.build_minio_client()
        self.registry = build_default_registry()
        self.session_factory = session_factory or default_session_factory
        self._processed_count = 0

    # ---- MinIO 拉取与解码 ----

    async def _fetch_raw_html(
        self, storage_key: str, compression: str, encoding: str | None
    ) -> str:
        """按 compression 字段解压、按 encoding 解码（不依赖 HTTP 响应头）。"""
        raw_bytes = await asyncio.to_thread(
            mc.get_object_bytes, self.minio, self.bucket, storage_key
        )
        if compression == "gzip":
            raw_bytes = await asyncio.to_thread(gzip.decompress, raw_bytes)
        enc = encoding or "utf-8"
        return raw_bytes.decode(enc, errors="replace")

    # ---- 任务领取（原子、防重复） ----

    async def _claim_batch(self, session) -> list:
        rows = (
            await session.execute(
                text(
                    """
                    WITH picked AS (
                        SELECT id, page_id, parser_type, parser_version
                        FROM crawl_parse_task
                        WHERE status IN ('pending', 'retry')
                        ORDER BY id
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                    )
                    UPDATE crawl_parse_task t
                    SET status = 'running', started_at = NOW()
                    FROM picked
                    WHERE t.id = picked.id
                    RETURNING t.id, t.page_id, t.parser_type, t.parser_version
                    """
                ),
                {"limit": self.batch_size},
            )
        ).fetchall()
        await session.commit()
        return rows

    # ---- 单条处理 ----

    async def _handle_one(
        self,
        task_id: int,
        page_id: int,
        req_parser_type: str,
        req_parser_version: str,
    ) -> None:
        async with self.session_factory() as session:
            page = (
                await session.execute(
                    text(
                        """
                        SELECT task_id, final_url, raw_storage_key, compression, encoding,
                               content_type
                        FROM crawl_page WHERE id = :pid
                        """
                    ),
                    {"pid": page_id},
                )
            ).fetchone()

            if not page or not page.raw_storage_key:
                await session.execute(
                    text(
                        "UPDATE crawl_parse_task SET status='failed', "
                        "error_message='missing raw object', completed_at=NOW() WHERE id=:id"
                    ),
                    {"id": task_id},
                )
                if page is not None:
                    await repositories.ErrorRepository.record_task_error(
                        session,
                        task_id=page.task_id,
                        stage="parse",
                        error_type="parse_error",
                        message="missing raw object",
                        context={"parse_task_id": task_id, "page_id": page_id},
                    )
                await session.commit()
                return

            owner_task_id = page.task_id
            try:
                html = await self._fetch_raw_html(
                    page.raw_storage_key, page.compression, page.encoding
                )
                content_type = (page.content_type or "").lower()
                if req_parser_type != "auto":
                    page_type, confidence = req_parser_type, 1.0
                elif "application/json" in content_type:
                    # JSON 响应：按来源域名分派解析器，不做 HTML 启发式分类
                    # - 掌上高考静态数据（static-data.gaokao.cn）-> GkNewsJsonParser
                    # - 其余 JSON 接口（如 api.eol.cn）-> EolJsonParser
                    host = (urlsplit(page.final_url).hostname or "").lower()
                    if host == "static-data.gaokao.cn":
                        page_type, confidence = "gk_news", 1.0
                    else:
                        page_type, confidence = "eol_json", 1.0
                else:
                    page_type, confidence = classify_page(html, page.final_url)

                parser = self.registry.get_parser(page_type)
                parsed = parser.parse(html, page.final_url)
                if not parsed:
                    # 专用解析失败 -> GenericParser 兜底
                    parsed = self.registry.get_parser("unknown").parse(html, page.final_url)
                    page_type, confidence = "generic", max(confidence, 0.3)

                # parser_version 语义：
                # - 'auto'（或历史占位 'v1'）：以解析器自身版本为准（生产默认）；
                # - 显式版本（如 article-v2）：以任务声明为准，
                #   离线重解析由此产出可对比的新版本快照。
                auto_markers = ("auto", "v1")
                declared_version = (
                    req_parser_version if req_parser_version not in auto_markers else None
                )
                parsed_version = parsed.pop("parser_version", None)

                # Pydantic 强校验：非法结构不入库
                model = ParsedPageContent(
                    page_type=page_type,
                    confidence=confidence,
                    parser_version=declared_version or parsed_version or "v1",
                    **{k: v for k, v in parsed.items() if k not in ("page_type", "confidence")},
                )
                await self._save_content_and_complete(session, task_id, page_id, model)
                # 情报类页面：同事务入队 intel extract 任务（幂等，供 intel_worker 消费）
                if is_intel_page(model.page_type, page.final_url):
                    await session.execute(
                        text(
                            """
                            INSERT INTO intel_process_task (job_type, page_id, status)
                            VALUES ('extract', :pid, 'pending')
                            ON CONFLICT (job_type, page_id) DO NOTHING
                            """
                        ),
                        {"pid": page_id},
                    )
                await session.commit()
            except Exception as exc:
                await session.rollback()
                logger.exception("Parse failed for parse_task=%s page=%s", task_id, page_id)
                await session.execute(
                    text(
                        """
                        UPDATE crawl_parse_task
                        SET status = CASE WHEN retry_count < :max_retries
                                          THEN 'retry' ELSE 'failed' END,
                            retry_count = retry_count + 1,
                            error_message = :err,
                            completed_at = CASE WHEN retry_count >= :max_retries
                                                THEN NOW() ELSE NULL END
                        WHERE id = :id
                        """
                    ),
                    {
                        "id": task_id,
                        "max_retries": self.max_retries,
                        "err": str(exc)[:MAX_ERROR_MESSAGE_LEN],
                    },
                )
                # 解析异常写入任务异常流水（与 parse_task 状态同事务，失败回滚）
                await repositories.ErrorRepository.record_task_error(
                    session,
                    task_id=owner_task_id,
                    stage="parse",
                    error_type="parse_error",
                    message=str(exc),
                    context={"parse_task_id": task_id, "page_id": page_id},
                )
                await session.commit()

    async def _save_content_and_complete(
        self, session, parse_task_id: int, page_id: int, model: ParsedPageContent
    ) -> None:
        import json

        await session.execute(
            text(
                """
                INSERT INTO crawl_page_content (
                    page_id, page_type, confidence, title, description,
                    content, author, publish_time, language, metadata, parser_version
                ) VALUES (
                    :page_id, :page_type, :confidence, :title, :description,
                    :content, :author, :publish_time, :language,
                    CAST(:metadata AS jsonb), :parser_version
                )
                ON CONFLICT (page_id, parser_version) DO UPDATE SET
                    page_type = EXCLUDED.page_type,
                    confidence = EXCLUDED.confidence,
                    title = EXCLUDED.title,
                    description = EXCLUDED.description,
                    content = EXCLUDED.content,
                    author = EXCLUDED.author,
                    publish_time = EXCLUDED.publish_time,
                    language = EXCLUDED.language,
                    metadata = EXCLUDED.metadata,
                    parsed_at = NOW()
                """
            ),
            {
                "page_id": page_id,
                "page_type": model.page_type,
                "confidence": model.confidence,
                "title": _strip_nul(model.title),
                "description": _strip_nul(model.description),
                "content": _strip_nul(model.content),
                "author": _strip_nul(model.author),
                "publish_time": model.publish_time,
                "language": model.language,
                "metadata": _strip_nul(json.dumps(model.metadata, ensure_ascii=False, default=str)),
                "parser_version": model.parser_version,
            },
        )
        await session.execute(
            text(
                "UPDATE crawl_parse_task SET status = 'completed', "
                "completed_at = NOW() WHERE id = :id"
            ),
            {"id": parse_task_id},
        )

    # ---- 批处理循环 ----

    async def process_batch(self) -> int:
        async with self.session_factory() as session:
            rows = await self._claim_batch(session)
        if not rows:
            return 0

        for parse_task_id, page_id, req_parser_type, req_parser_version in rows:
            await self._handle_one(parse_task_id, page_id, req_parser_type, req_parser_version)
            self._processed_count += 1
            if self._processed_count % self.cache_reset_interval == 0:
                # 内存保护：定期重置 trafilatura 内部缓存
                reset_caches()
                logger.info("trafilatura caches reset (processed=%s)", self._processed_count)

        return len(rows)

    async def run_forever(self) -> None:
        logger.info(
            "ParseWorker started: batch=%s poll=%.1fs",
            self.batch_size,
            settings.parse_worker_poll_interval,
        )
        while True:
            processed = await self.process_batch()
            if processed == 0:
                await asyncio.sleep(settings.parse_worker_poll_interval)


async def _main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    worker = ParseWorker()
    stop = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows 不支持 SIGTERM
            loop.add_signal_handler(sig, stop.set)

    run_task = asyncio.create_task(worker.run_forever())
    await stop.wait()
    run_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await run_task
    logger.info("ParseWorker stopped")


if __name__ == "__main__":
    asyncio.run(_main())
