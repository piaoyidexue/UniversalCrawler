"""招生政策存量解析管道：gk_news 章程/简章/政策/计划 → 文档 → 规则 → 版本流水。

数据流：
1. 从 crawl_page_content（page_type='gk_news'，metadata.news_type ∈ 四类政策类型）keyset 分批抽取；
2. HTML 剥离纯文本 → sha256 去重 upsert gaokao_policy_document（school_id/effective_year
   取 metadata，origin_page_id 溯源 crawl_page_content.id）；
3. 逐文档跑 parse_policy_document → upsert gaokao_policy_rule：
   同 (school_id, province_id, policy_type, rule_key, effective_year) 已存在时比对
   业务内容（strip quote 后），有差异写 gaokao_policy_rule_version(modify)，相同跳过；
4. 幂等可重跑；统计 {pages, documents, rules, versions} 落 gaokao_sync_job（复用现有作业表）。

范围：仅 gk_news HTML 存量（B 级来源，source_id 挂"掌上高考"）；PDF/docx 解析、
31 省考试院 A 级采集、增量发现均留 P2。
"""

import asyncio
import datetime as dt
import hashlib
import logging
import time

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from crawler.advisor.policy_parsers import parse_policy_document
from crawler.gaokao.models import (
    GaokaoPolicyDocument,
    GaokaoPolicyRule,
    GaokaoPolicyRuleVersion,
    GaokaoSyncJob,
)
from crawler.gaokao.service import SyncBusyError
from crawler.parser.gk_news_json_parser import GkNewsJsonParser
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

FETCH_BATCH = 500  # 单批抽取页数

_POLICY_NEWS_TYPES = ("68002", "68000", "68016", "68009")  # 章程/简章/政策/计划

_FETCH_SQL = """
SELECT c.id, c.title, c.content, c.publish_time, c.metadata
FROM crawl_page_content c
WHERE c.page_type = 'gk_news'
  AND c.parser_version LIKE 'gk-news%'
  AND c.content IS NOT NULL
  AND c.metadata ->> 'news_type' IN ('68002', '68000', '68016', '68009')
  AND c.id > :last_id
ORDER BY c.id
LIMIT :limit
"""


def strip_policy_html(html: str) -> str:
    """HTML 剥离为纯文本（复用 gk_news 解析器口径：块级标签边界先换空格）。"""
    return GkNewsJsonParser._strip_tags(html or "")


def policy_file_hash(content_text: str) -> str:
    """sha256(content_text) 幂等去重指纹。"""
    return hashlib.sha256(content_text.encode("utf-8")).hexdigest()


def _to_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _business_content(content: dict) -> dict:
    """strip quote 后的业务内容（quote 为展示原文，不参与变更比对与版本流水）。"""
    return {k: v for k, v in content.items() if k != "quote"}


class PolicySyncService:
    """政策存量解析编排：run_sync 分批抽取 → 文档入库 → 规则提取 → 版本比对。

    session_factory 可注入（测试用 NullPool 工厂隔离事件循环），同 GaokaoSyncService。
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._lock = asyncio.Lock()
        self._job_id: int | None = None
        self._session_factory = session_factory or default_session_factory

    @property
    def is_running(self) -> bool:
        return self._job_id is not None

    async def run_sync(self, trigger: str = "policy_manual", max_pages: int | None = None) -> int:
        """执行一次存量政策解析（后台任务中调用），返回作业 id。

        max_pages：仅处理前 N 页（集成测试小批量验证用，None 为全量）。
        """
        if self.is_running:
            raise SyncBusyError(f"policy sync already running (job {self._job_id})")
        async with self._lock:
            if self._job_id is not None:
                raise SyncBusyError("policy sync already running")
            job_id = await self._create_job(trigger)
            self._job_id = job_id
        try:
            stats = await self._execute(max_pages)
            await self._finish_job(job_id, status="success", stats=stats)
        except Exception as exc:
            logger.exception("policy sync job %s failed", job_id)
            await self._finish_job(job_id, status="failed", error=str(exc))
            raise
        finally:
            self._job_id = None
        return job_id

    async def _create_job(self, trigger: str) -> int:
        async with self._session_factory() as session:
            # 重启后遗留的 running 作业标记为 interrupted
            await session.execute(
                text(
                    "UPDATE gaokao_sync_job SET status = 'failed', "
                    "error_message = 'interrupted by restart', finished_at = now() "
                    "WHERE status = 'running'"
                )
            )
            job = GaokaoSyncJob(status="running", trigger=trigger)
            session.add(job)
            await session.commit()
            return job.id

    async def _finish_job(
        self, job_id: int, status: str, stats: dict | None = None, error: str | None = None
    ) -> None:
        async with self._session_factory() as session:
            job = await session.get(GaokaoSyncJob, job_id)
            if job is None:
                return
            job.status = status
            job.finished_at = dt.datetime.now(dt.UTC)
            job.error_message = error
            if stats is not None:
                job.stats = stats
            await session.commit()

    async def _execute(self, max_pages: int | None) -> dict:
        started = time.monotonic()
        stats = {"pages": 0, "documents": 0, "rules": 0, "versions": 0}
        async with self._session_factory() as session:
            source_id = await self._get_gkcx_source_id(session)
            last_id = 0
            while True:
                rows = (
                    await session.execute(
                        text(_FETCH_SQL), {"last_id": last_id, "limit": FETCH_BATCH}
                    )
                ).fetchall()
                if not rows:
                    break
                batch_stats = await self._process_batch(session, source_id, rows)
                await session.commit()
                for key in ("documents", "rules", "versions"):
                    stats[key] += batch_stats[key]
                stats["pages"] += len(rows)
                last_id = rows[-1][0]
                logger.info(
                    "policy sync pages=%d docs=%d rules=%d versions=%d",
                    stats["pages"],
                    stats["documents"],
                    stats["rules"],
                    stats["versions"],
                )
                if max_pages is not None and stats["pages"] >= max_pages:
                    break
        stats["seconds"] = round(time.monotonic() - started, 2)
        return stats

    async def _get_gkcx_source_id(self, session: AsyncSession) -> int | None:
        row = (
            await session.execute(
                text("SELECT id FROM gaokao_policy_source WHERE name = '掌上高考'")
            )
        ).fetchone()
        return row[0] if row else None

    async def _process_batch(self, session: AsyncSession, source_id: int | None, rows) -> dict:
        """一批 crawl_page_content 行 → 文档 upsert → 规则提取 → 版本比对。"""
        batch_stats = {"documents": 0, "rules": 0, "versions": 0}
        docs: list[dict] = []
        hashes: list[str] = []
        for page_id, title, content, publish_time, metadata in rows:
            content_text = strip_policy_html(content)
            if not content_text:
                continue
            file_hash = policy_file_hash(content_text)
            hashes.append(file_hash)
            publish_date = publish_time.date() if publish_time is not None else None
            docs.append(
                {
                    "file_hash": file_hash,
                    "source_id": source_id,
                    "url": "",
                    "title": title or "",
                    "doc_type": "gk_news",
                    "school_id": _to_int((metadata or {}).get("school_id")),
                    "news_type": str((metadata or {}).get("news_type") or "") or None,
                    "effective_year": _to_int((metadata or {}).get("year")),
                    "publish_date": publish_date,
                    "content_text": content_text,
                    "origin_page_id": page_id,
                }
            )
        if not docs:
            return batch_stats

        # ---- 文档去重入库（file_hash 冲突则跳过，已有行保留原溯源）----
        existing_hashes = {
            h
            for (h,) in (
                await session.execute(
                    text(
                        "SELECT file_hash FROM gaokao_policy_document "
                        f"WHERE file_hash IN ({','.join(f':h{i}' for i in range(len(hashes)))})"
                    ),
                    {f"h{i}": h for i, h in enumerate(hashes)},
                )
            ).fetchall()
        }
        new_docs = [d for d in docs if d["file_hash"] not in existing_hashes]
        if new_docs:
            await session.execute(
                pg_insert(GaokaoPolicyDocument.__table__)
                .values(new_docs)
                .on_conflict_do_nothing(index_elements=["file_hash"])
            )
            batch_stats["documents"] += len(new_docs)
        doc_ids = {
            d._mapping["file_hash"]: d._mapping["id"]
            for d in (
                await session.execute(
                    select(GaokaoPolicyDocument.id, GaokaoPolicyDocument.file_hash).where(
                        GaokaoPolicyDocument.file_hash.in_(hashes)
                    )
                )
            ).all()
        }

        # ---- 逐文档解析并 upsert 规则 ----
        for doc in docs:
            document_id = doc_ids.get(doc["file_hash"])
            if document_id is None:
                continue
            drafts = parse_policy_document(
                doc["title"],
                doc["content_text"],
                doc["school_id"],
                doc["effective_year"],
                doc["news_type"],
            )
            for draft in drafts:
                content_with_quote = {**draft.rule_content, "quote": draft.quote}
                existing = (
                    (
                        await session.execute(
                            select(GaokaoPolicyRule).where(
                                GaokaoPolicyRule.school_id.is_not_distinct_from(doc["school_id"]),
                                GaokaoPolicyRule.province_id.is_(None),
                                GaokaoPolicyRule.policy_type == draft.policy_type,
                                GaokaoPolicyRule.rule_key == draft.rule_key,
                                GaokaoPolicyRule.effective_year.is_not_distinct_from(
                                    doc["effective_year"]
                                ),
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if existing is None:
                    rule = GaokaoPolicyRule(
                        school_id=doc["school_id"],
                        province_id=None,
                        policy_type=draft.policy_type,
                        policy_name=draft.policy_name,
                        effective_year=doc["effective_year"],
                        rule_key=draft.rule_key,
                        rule_content=content_with_quote,
                        source_document_id=document_id,
                        confidence=draft.confidence,
                        review_status=0,
                    )
                    session.add(rule)
                    await session.flush()
                    session.add(
                        GaokaoPolicyRuleVersion(
                            rule_id=rule.id,
                            old_content=None,
                            new_content=_business_content(content_with_quote),
                            change_type="add",
                        )
                    )
                    batch_stats["rules"] += 1
                    batch_stats["versions"] += 1
                    continue
                # 已存在：比对业务内容（quote 不参与），有差异写版本流水
                if _business_content(existing.rule_content or {}) != _business_content(
                    content_with_quote
                ):
                    session.add(
                        GaokaoPolicyRuleVersion(
                            rule_id=existing.id,
                            old_content=_business_content(existing.rule_content or {}),
                            new_content=_business_content(content_with_quote),
                            change_type="modify",
                        )
                    )
                    existing.rule_content = content_with_quote
                    existing.confidence = draft.confidence
                    existing.updated_at = dt.datetime.now(dt.UTC)
                    batch_stats["versions"] += 1
        return batch_stats


# 全局单例：API 路由共用（同一进程内单飞）
policy_service = PolicySyncService()
