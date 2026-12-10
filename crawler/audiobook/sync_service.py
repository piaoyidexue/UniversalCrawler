"""有声书采集同步服务：逐源采集编排、单飞保护、定期同步与到期巡检。

- 采集器走 httpx 直连官方 REST API（不进 Scrapy 管道），原始快照幂等 upsert 到
  ab_resource_source_item（content_hash 判重），再标准化落 book/author/audiobook；
- 红线：只采元数据；audiobook 入库一律 copyright_status='UNKNOWN'、publish_status=0，
  upsert 更新时绝不覆盖 copyright_status / publish_status（审核结果不被采集冲掉）；
- 单飞保护：asyncio.Lock + ab_sync_job 状态兜底（重启遗留 running 标 interrupted）；
- 定期同步与到期自动下架：API 进程内 daemon 循环调用 tick_schedule。
"""

import asyncio
import datetime as dt
import logging
import time

import httpx
from sqlalchemy import bindparam, func, literal_column, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from crawler.audiobook.constants import COLLECT_USER_AGENT
from crawler.audiobook.license_service import review_service
from crawler.audiobook.models import (
    AbAudiobook,
    AbAudioChapter,
    AbAuthor,
    AbBook,
    AbBookAuthor,
    AbBookEdition,
    AbPublisher,
    AbResourceSourceItem,
    AbSyncJob,
)
from crawler.audiobook.normalize import content_hash, make_book_code
from crawler.audiobook.sources import ADAPTERS
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

TICK_INTERVAL_SECONDS = 60  # 定期巡检间隔（到期下架每次 tick 都执行）


class SyncBusyError(Exception):
    """同步任务已在运行，拒绝并发触发。"""


def _sanitize(obj):
    """递归剔除 NUL 字符（PostgreSQL text/jsonb 不接受 \\u0000）。"""
    if isinstance(obj, str):
        return obj.replace("\x00", "")
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


class AudiobookSyncService:
    """采集编排：run_sync 逐源采集，overview 汇总统计。

    session_factory / transport 可注入（测试用 NullPool 工厂 + MockTransport 隔离）。
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._lock = asyncio.Lock()
        self._current_job_id: int | None = None
        self._session_factory = session_factory or default_session_factory
        self._transport = transport

    @property
    def is_running(self) -> bool:
        return self._current_job_id is not None

    async def run_sync(
        self,
        trigger: str = "manual",
        source_codes: list[str] | None = None,
        max_pages: int | None = None,
    ) -> int:
        """执行一次采集（逐源独立事务，单源失败不中断其余源），返回作业 id。"""
        if self.is_running:
            raise SyncBusyError(f"sync already running (job {self._current_job_id})")
        async with self._lock:
            if self._current_job_id is not None:
                raise SyncBusyError("sync already running")
            job_id = await self._create_job(trigger)
            self._current_job_id = job_id
        try:
            stats = await self._execute(source_codes, max_pages)
            source_stats = {k: v for k, v in stats.items() if k != "total_seconds"}
            failed = bool(source_stats) and all("error" in v for v in source_stats.values())
            await self._finish_job(job_id, status="failed" if failed else "success", stats=stats)
        except Exception as exc:
            logger.exception("audiobook sync job %s failed", job_id)
            await self._finish_job(job_id, status="failed", error=str(exc))
            raise
        finally:
            self._current_job_id = None
        return job_id

    async def tick_schedule(self) -> int | None:
        """定期巡检：先做到期下架，再按配置判断是否触发采集。"""
        async with self._session_factory() as session:
            await review_service.expire_check(session)
            await session.commit()
        if self.is_running:
            return None
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT enabled, interval_hours, last_run_at "
                        "FROM ab_sync_config WHERE id = 1"
                    )
                )
            ).fetchone()
            if row is None:
                return None
            enabled, interval_hours, last_run_at = row
            if not enabled or interval_hours is None:
                return None
            now = dt.datetime.now(dt.UTC)
            if last_run_at is not None and now < last_run_at + dt.timedelta(hours=interval_hours):
                return None
        logger.info("audiobook periodic sync due, triggering")
        return await self.run_sync("schedule")

    async def _create_job(self, trigger: str) -> int:
        async with self._session_factory() as session:
            await session.execute(
                text(
                    "UPDATE ab_sync_job SET status = 'failed', "
                    "error_message = 'interrupted by restart', finished_at = now() "
                    "WHERE status = 'running'"
                )
            )
            job = AbSyncJob(status="running", trigger=trigger)
            session.add(job)
            await session.commit()
            return job.id

    async def _execute(self, source_codes: list[str] | None, max_pages: int | None) -> dict:
        stats: dict = {}
        started = time.monotonic()
        async with self._session_factory() as session:
            sql = (
                "SELECT id, source_code, adapter_type, collection_policy, last_crawl_at "
                "FROM ab_resource_source WHERE enabled = TRUE AND adapter_type IN :adapters"
            )
            params: dict = {"adapters": list(ADAPTERS)}
            if source_codes:
                sql += " AND source_code IN :codes"
                params["codes"] = source_codes
            stmt = text(sql).bindparams(
                bindparam("adapters", expanding=True),
                *([bindparam("codes", expanding=True)] if source_codes else []),
            )
            sources = [dict(r._mapping) for r in (await session.execute(stmt, params))]
        for source in sources:
            code = source["source_code"]
            source_start = time.monotonic()
            try:
                async with self._session_factory() as session:
                    result = await self._collect_source(session, source, max_pages)
                    await session.commit()
                result["seconds"] = round(time.monotonic() - source_start, 2)
                stats[code] = result
                logger.info("audiobook sync source=%s %s", code, result)
            except Exception as exc:
                logger.exception("audiobook sync source=%s failed", code)
                stats[code] = {"error": str(exc)}
        stats["total_seconds"] = round(time.monotonic() - started, 2)
        return stats

    async def _collect_source(
        self, session: AsyncSession, source: dict, max_pages: int | None
    ) -> dict:
        policy = dict(source["collection_policy"] or {})
        if max_pages is not None:
            policy["max_pages"] = max_pages
        adapter_cls = ADAPTERS[source["adapter_type"]]
        counters = {
            "items": 0,
            "new": 0,
            "updated": 0,
            "unchanged": 0,
            "skipped": 0,
            "audiobooks": 0,
        }
        async with httpx.AsyncClient(
            timeout=30,
            headers={"User-Agent": COLLECT_USER_AGENT},
            transport=self._transport,
        ) as client:
            adapter = adapter_cls(client, policy)
            async for raw in adapter.fetch_books(since=source["last_crawl_at"]):
                raw = _sanitize(raw)
                unified = adapter.normalize(raw)
                if unified is None:
                    counters["skipped"] += 1
                    continue
                counters["items"] += 1
                changed = await self._upsert_item(session, source["id"], unified, raw)
                if changed is None:
                    counters["unchanged"] += 1
                    continue
                counters["new" if changed else "updated"] += 1
                if await self._store_unified(session, source["id"], unified):
                    counters["audiobooks"] += 1
        await session.execute(
            text(
                "UPDATE ab_resource_source SET last_crawl_at = NOW(), updated_at = NOW() "
                "WHERE id = :sid"
            ),
            {"sid": source["id"]},
        )
        return counters

    async def _upsert_item(
        self, session: AsyncSession, source_id: int, unified: dict, raw: dict
    ) -> bool | None:
        """幂等写入原始快照：返回 True 新增 / False 更新 / None 内容未变。"""
        digest = content_hash(raw)
        stmt = pg_insert(AbResourceSourceItem).values(
            source_id=source_id,
            external_id=unified["external_id"][:255],
            external_url=unified["source_url"] or f"source:{source_id}",
            raw_data=raw,
            content_hash=digest,
            process_status=1,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["source_id", "external_id"],
            set_={
                "raw_data": stmt.excluded.raw_data,
                "content_hash": stmt.excluded.content_hash,
                "external_url": stmt.excluded.external_url,
                "process_status": 1,
                "collected_at": func.now(),
            },
            where=(AbResourceSourceItem.content_hash != stmt.excluded.content_hash),
        ).returning(AbResourceSourceItem.id, literal_column("(xmax = 0)").label("inserted"))
        row = (await session.execute(stmt)).fetchone()
        if row is None:
            return None
        return bool(dict(row._mapping)["inserted"])

    async def _store_unified(self, session: AsyncSession, source_id: int, u: dict) -> bool:
        """统一结构落业务表：book/author/edition/audiobook/chapter（返回是否建有声书行）。"""
        book_code = make_book_code(u["title"], u["authors"], u["isbn13"])
        book_stmt = pg_insert(AbBook).values(
            book_code=book_code,
            title=u["title"][:500],
            subtitle=(u["subtitle"] or "")[:500] or None,
            description=u["description"],
            language=u["language"],
            cover_url=u["cover_url"],
            publication_year=u["publication_year"],
            metadata_json={"categories": u["categories"]},
        )
        book_stmt = book_stmt.on_conflict_do_update(
            index_elements=["book_code"],
            set_={
                "title": book_stmt.excluded.title,
                "subtitle": book_stmt.excluded.subtitle,
                "description": book_stmt.excluded.description,
                "language": book_stmt.excluded.language,
                "cover_url": book_stmt.excluded.cover_url,
                "publication_year": book_stmt.excluded.publication_year,
                "updated_at": func.now(),
            },
        ).returning(AbBook.id)
        book_id = (await session.execute(book_stmt)).scalar_one()

        for idx, name in enumerate(u["authors"]):
            author_id = await self._upsert_author(session, name, "author")
            rel = pg_insert(AbBookAuthor).values(
                book_id=book_id, author_id=author_id, role="author", sort_order=idx
            )
            await session.execute(rel.on_conflict_do_nothing(constraint="uk_ab_book_author"))

        edition_id = None
        isbn = u["isbn13"] or u["isbn10"]
        publisher_id = None
        if u["publisher"]:
            pub_stmt = pg_insert(AbPublisher).values(name=u["publisher"][:255])
            pub_stmt = pub_stmt.on_conflict_do_update(
                index_elements=["name"], set_={"name": pub_stmt.excluded.name}
            ).returning(AbPublisher.id)
            publisher_id = (await session.execute(pub_stmt)).scalar_one()
        if isbn:
            existing = (
                await session.execute(
                    text("SELECT id FROM ab_book_edition WHERE book_id = :bid AND isbn = :isbn"),
                    {"bid": book_id, "isbn": isbn},
                )
            ).fetchone()
            if existing is not None:
                edition_id = dict(existing._mapping)["id"]
            else:
                ed_stmt = pg_insert(AbBookEdition).values(
                    book_id=book_id,
                    isbn=isbn,
                    publisher_id=publisher_id,
                    language=u["language"],
                    format="audiobook" if u["is_audiobook"] else "book",
                    metadata_json={"source": u["source"]},
                )
                edition_id = (
                    await session.execute(ed_stmt.returning(AbBookEdition.id))
                ).scalar_one()

        if not u["is_audiobook"]:
            return False

        narrator_id = None
        if u["narrators"]:
            narrator_id = await self._upsert_author(session, u["narrators"][0], "narrator")
        ab_stmt = pg_insert(AbAudiobook).values(
            book_id=book_id,
            edition_id=edition_id,
            title=u["title"][:500],
            narrator_id=narrator_id,
            audio_type=u["audio_type"],
            language=u["language"],
            duration_seconds=u["duration_seconds"],
            chapter_count=u["chapter_count"],
            cover_url=u["cover_url"],
            source_id=source_id,
            external_id=u["external_id"][:255],
            metadata_json={
                "source_code": u["source"],
                "source_url": u["source_url"],
                "license_status": u["license_status"],
                "audio_download_allowed": u["audio_download_allowed"],
            },
        )
        # 采集更新绝不覆盖 copyright_status / publish_status（审核结果不被冲掉）
        ab_stmt = ab_stmt.on_conflict_do_update(
            index_elements=["source_id", "external_id"],
            set_={
                "book_id": ab_stmt.excluded.book_id,
                "edition_id": ab_stmt.excluded.edition_id,
                "title": ab_stmt.excluded.title,
                "narrator_id": ab_stmt.excluded.narrator_id,
                "language": ab_stmt.excluded.language,
                "duration_seconds": ab_stmt.excluded.duration_seconds,
                "chapter_count": ab_stmt.excluded.chapter_count,
                "cover_url": ab_stmt.excluded.cover_url,
                "updated_at": func.now(),
            },
        ).returning(AbAudiobook.id)
        audiobook_id = (await session.execute(ab_stmt)).scalar_one()

        for idx, ch in enumerate(u["chapters"]):
            ch_stmt = pg_insert(AbAudioChapter).values(
                audiobook_id=audiobook_id,
                chapter_no=ch["chapter_no"],
                title=ch["title"][:500],
                duration_seconds=ch["duration_seconds"],
                sort_order=idx,
            )
            await session.execute(
                ch_stmt.on_conflict_do_update(
                    constraint="uk_ab_chapter_no",
                    set_={
                        "title": ch_stmt.excluded.title,
                        "duration_seconds": ch_stmt.excluded.duration_seconds,
                        "sort_order": ch_stmt.excluded.sort_order,
                    },
                )
            )
        return True

    async def _upsert_author(self, session: AsyncSession, name: str, author_type: str) -> int:
        name = name.strip()[:255]
        stmt = pg_insert(AbAuthor).values(name=name, author_type=author_type)
        # no-op 更新：冲突时也返回 id（DO NOTHING 无返回行）
        stmt = stmt.on_conflict_do_update(
            index_elements=["name"], set_={"name": stmt.excluded.name}
        ).returning(AbAuthor.id)
        return (await session.execute(stmt)).scalar_one()

    async def _finish_job(
        self, job_id: int, status: str, stats: dict | None = None, error: str | None = None
    ) -> None:
        async with self._session_factory() as session:
            job = await session.get(AbSyncJob, job_id)
            if job is None:
                return
            job.status = status
            job.finished_at = dt.datetime.now(dt.UTC)
            job.error_message = error
            if stats is not None:
                job.stats = stats
            await session.execute(
                text(
                    "UPDATE ab_sync_config SET last_run_at = now(), "
                    "last_run_status = :status, updated_at = now() WHERE id = 1"
                ),
                {"status": status},
            )
            await session.commit()

    async def overview(self) -> dict:
        """汇总：各表行数、最近作业、运行状态、定期同步配置。"""
        counts: dict[str, int] = {}
        tables = {
            "sources": "ab_resource_source",
            "items": "ab_resource_source_item",
            "books": "ab_book",
            "audiobooks": "ab_audiobook",
            "contracts": "ab_license_contract",
            "scopes": "ab_license_scope",
        }
        async with self._session_factory() as session:
            for key, table in tables.items():
                counts[key] = (
                    await session.execute(text(f"SELECT COUNT(*) FROM {table}"))
                ).scalar_one()
            counts["published"] = (
                await session.execute(
                    text("SELECT COUNT(*) FROM ab_audiobook WHERE publish_status = 1")
                )
            ).scalar_one()
            job = (
                await session.execute(
                    text(
                        "SELECT id, status, trigger, started_at, finished_at, "
                        "error_message, stats FROM ab_sync_job ORDER BY id DESC LIMIT 1"
                    )
                )
            ).fetchone()
            config = (
                await session.execute(
                    text(
                        "SELECT enabled, interval_hours, last_run_at, last_run_status "
                        "FROM ab_sync_config WHERE id = 1"
                    )
                )
            ).fetchone()
        return {
            "counts": counts,
            "running": self.is_running,
            "running_job_id": self._current_job_id,
            "last_job": dict(job._mapping) if job is not None else None,
            "config": dict(config._mapping) if config is not None else None,
        }

    async def get_sync_jobs(self, page: int, page_size: int) -> dict:
        """同步历史分页。"""
        async with self._session_factory() as session:
            total = (await session.execute(text("SELECT COUNT(*) FROM ab_sync_job"))).scalar_one()
            rows = (
                await session.execute(
                    text(
                        "SELECT id, status, trigger, started_at, finished_at, "
                        "error_message, stats FROM ab_sync_job "
                        "ORDER BY id DESC LIMIT :limit OFFSET :offset"
                    ),
                    {"limit": page_size, "offset": (page - 1) * page_size},
                )
            ).fetchall()
        return {
            "items": [dict(r._mapping) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


# 模块级单例（API daemon 与路由共用）
service = AudiobookSyncService()
