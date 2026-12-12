"""BT 采集编排服务：magnet 登记去重、逐源采集、单飞保护与定期巡检。

- register_magnet 为统一入库口（API 手工提交与采集管道共用）：
  info_hash v1/v2 去重 -> 来源溯源 -> 元数据任务入队（活跃任务部分唯一索引防重）；
  携带 meta（.torrent 直解）时跳过入队直接 ready；
- apply_metadata 为元数据统一落库口（Worker BEP 9 与 .torrent 直解共用）；
- 采集器走 httpx 直连 RSS/Torznab（不进 Scrapy 管道），逐源独立事务，
  单源失败不中断其余源；连续失败熔断（沿用 res_source 模式）；
- 红线：只登记 magnet 与元数据任务，不触发任何文件内容下载；blocked 资源不入队。
"""

import asyncio
import datetime as dt
import json
import logging
import time

import httpx
from sqlalchemy import bindparam, insert, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from crawler.bt.adapters import ADAPTERS
from crawler.bt.constants import (
    CIRCUIT_COOLDOWN_MINUTES,
    CIRCUIT_FAIL_THRESHOLD,
    COLLECT_USER_AGENT,
    MAX_ERROR_LEN,
    MAX_FILES_PER_RESOURCE,
    MAX_MAGNET_LEN,
    META_PENDING,
    META_READY,
)
from crawler.bt.magnet import TorrentMeta, build_magnet, parse_magnet
from crawler.bt.models import BtCollectJob, BtResourceFile, BtResourceObservation, BtResourceSource
from crawler.bt.normalize import clean_name, guess_category, name_norm, sanitize_nul
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

TICK_INTERVAL_SECONDS = 60


class CollectBusyError(Exception):
    """采集任务已在运行，拒绝并发触发。"""


async def enqueue_metadata_task(session: AsyncSession, resource_id: int, magnet_uri: str) -> bool:
    """元数据任务入队（同资源已有活跃任务则跳过），返回是否新入队。

    部分唯一索引的 ON CONFLICT 需带 WHERE 谓词，SQLAlchemy do_nothing 不支持
    index_predicate，改用原生 SQL。
    """
    row = (
        await session.execute(
            text(
                "INSERT INTO bt_metadata_task (resource_id, magnet_uri, status) "
                "VALUES (:rid, :magnet, 'pending') "
                "ON CONFLICT (resource_id) WHERE status IN ('pending', 'running', 'retry') "
                "DO NOTHING RETURNING id"
            ),
            {"rid": resource_id, "magnet": magnet_uri},
        )
    ).fetchone()
    return row is not None


async def apply_metadata(
    session: AsyncSession,
    resource_id: int,
    meta: TorrentMeta,
    observation: dict | None = None,
) -> None:
    """元数据统一落库：主表 ready + 文件清单整体替换 + 观测留痕（调用方 commit）。

    observation 为空（.torrent 直解，无 Peer 观测）时不做活跃判定，
    alive_status 保持 unknown、不写观测历史。
    """
    if meta.file_count > MAX_FILES_PER_RESOURCE:
        raise ValueError(f"too many files: {meta.file_count}")
    display_name = clean_name(meta.name)
    obs = observation or {}
    peer_count = int(obs.get("peer_count") or 0)
    if observation is not None:
        alive = "active" if peer_count > 0 else "inactive"
        observed_sql = ", last_observed_at = NOW()"
    else:
        alive = "unknown"
        observed_sql = ""
    await session.execute(
        text(
            "UPDATE bt_resource SET name = :name, name_norm = :norm, "
            "total_size = :size, file_count = :fcount, piece_length = :plen, "
            "metadata_status = 'ready', category = :category, "
            "alive_status = :alive, last_seeders = :seeders, "
            f"last_leechers = :leechers{observed_sql}, "
            "extra = CAST(:extra AS jsonb), updated_at = NOW() "
            "WHERE id = :rid"
        ),
        {
            "name": display_name,
            "norm": name_norm(display_name),
            "size": meta.total_size,
            "fcount": meta.file_count,
            "plen": meta.piece_length,
            "category": guess_category(meta.files),
            "alive": alive,
            "seeders": obs.get("seeders"),
            "leechers": obs.get("leechers"),
            "extra": json.dumps(sanitize_nul({"trackers": meta.trackers}), ensure_ascii=False),
            "rid": resource_id,
        },
    )
    # 文件清单整体替换（幂等重跑不产生重复行）
    await session.execute(
        text("DELETE FROM bt_resource_file WHERE resource_id = :rid"),
        {"rid": resource_id},
    )
    if meta.files:
        await session.execute(
            insert(BtResourceFile),
            [
                {
                    "resource_id": resource_id,
                    "file_index": f.index,
                    "file_path": sanitize_nul(f.path),
                    "file_size": f.size,
                }
                for f in meta.files
            ],
        )
    if observation is not None:
        session.add(
            BtResourceObservation(
                resource_id=resource_id,
                seeders=obs.get("seeders"),
                leechers=obs.get("leechers"),
                peer_count=peer_count,
                observer="libtorrent",
            )
        )


async def register_magnet(
    session: AsyncSession,
    magnet_uri: str,
    *,
    source_id: int | None = None,
    raw_ref: str = "",
    title_hint: str | None = None,
    exact_length: int | None = None,
    meta: TorrentMeta | None = None,
) -> tuple[int, bool]:
    """magnet 统一登记：去重 upsert 资源 + 来源溯源 + 任务入队。返回 (资源 id, 是否新建)。

    调用方负责 commit；blocked 资源只更新 last_seen_at，不入队元数据任务；
    携带 meta（.torrent 直解）时直接落库 ready，不再入队。
    """
    info = parse_magnet(magnet_uri)
    conditions = []
    params: dict = {}
    if info.info_hash_v1:
        conditions.append("info_hash_v1 = :v1")
        params["v1"] = info.info_hash_v1
    if info.info_hash_v2:
        conditions.append("info_hash_v2 = :v2")
        params["v2"] = info.info_hash_v2
    row = (
        await session.execute(
            text(
                "SELECT id, name, metadata_status, blocked FROM bt_resource "
                f"WHERE {' OR '.join(conditions)} LIMIT 1"
            ),
            params,
        )
    ).fetchone()

    display_name = clean_name(title_hint or info.display_name or info.dedup_hash)
    if row is None:
        resource_id = (
            await session.execute(
                text(
                    "INSERT INTO bt_resource "
                    "(info_hash_v1, info_hash_v2, name, name_norm, total_size, metadata_status) "
                    "VALUES (:v1, :v2, :name, :norm, :size, :meta) RETURNING id"
                ),
                {
                    "v1": info.info_hash_v1,
                    "v2": info.info_hash_v2,
                    "name": display_name,
                    "norm": name_norm(display_name),
                    "size": exact_length if exact_length is not None else info.exact_length,
                    "meta": META_PENDING,
                },
            )
        ).scalar_one()
        created = True
    else:
        resource_id = row.id
        created = False
        # 占位名（哈希）遇到真实标题时升级；已 ready 的名称不被采集冲掉
        if row.metadata_status != META_READY and title_hint and row.name != display_name:
            await session.execute(
                text(
                    "UPDATE bt_resource SET name = :name, name_norm = :norm, "
                    "last_seen_at = NOW(), updated_at = NOW() WHERE id = :rid"
                ),
                {"name": display_name, "norm": name_norm(display_name), "rid": resource_id},
            )
        else:
            await session.execute(
                text("UPDATE bt_resource SET last_seen_at = NOW() WHERE id = :rid"),
                {"rid": resource_id},
            )

    ref = sanitize_nul(raw_ref)[:500]
    await session.execute(
        pg_insert(BtResourceSource)
        .values(
            resource_id=resource_id,
            source_id=source_id,
            magnet_uri=info.magnet_uri,
            raw_ref=ref,
        )
        .on_conflict_do_nothing(constraint="uk_bt_resource_source_ref")
    )
    await session.execute(
        text(
            "UPDATE bt_resource SET source_count = "
            "(SELECT COUNT(*) FROM bt_resource_source WHERE resource_id = :rid) "
            "WHERE id = :rid"
        ),
        {"rid": resource_id},
    )
    blocked = bool(row.blocked) if row is not None else False
    meta_status = row.metadata_status if row is not None else META_PENDING
    if meta is not None and not blocked:
        await apply_metadata(session, resource_id, meta)
        meta_status = META_READY
    if not blocked and meta_status != META_READY:
        await enqueue_metadata_task(session, resource_id, info.magnet_uri)
    return resource_id, created


class BtCollectService:
    """采集编排：run_collect 逐源采集，tick_schedule 定期触发。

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

    async def run_collect(
        self, trigger: str = "manual", source_codes: list[str] | None = None
    ) -> int:
        """执行一次采集（逐源独立事务），返回作业 id。"""
        if self.is_running:
            raise CollectBusyError(f"collect already running (job {self._current_job_id})")
        async with self._lock:
            if self._current_job_id is not None:
                raise CollectBusyError("collect already running")
            job_id = await self._create_job(trigger)
            self._current_job_id = job_id
        try:
            stats = await self._execute(source_codes)
            source_stats = {k: v for k, v in stats.items() if k != "total_seconds"}
            failed = bool(source_stats) and all("error" in v for v in source_stats.values())
            await self._finish_job(job_id, status="failed" if failed else "success", stats=stats)
        except Exception as exc:
            logger.exception("bt collect job %s failed", job_id)
            await self._finish_job(job_id, status="failed", error=str(exc))
            raise
        finally:
            self._current_job_id = None
        return job_id

    async def tick_schedule(self) -> int | None:
        """定期巡检：按 bt_config 单行配置判断是否触发采集。"""
        if self.is_running:
            return None
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT collect_enabled, collect_interval_hours, last_run_at "
                        "FROM bt_config WHERE id = 1"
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
            await session.execute(text("UPDATE bt_config SET last_run_at = NOW() WHERE id = 1"))
            await session.commit()
        logger.info("bt periodic collect due, triggering")
        return await self.run_collect("schedule")

    async def _create_job(self, trigger: str) -> int:
        async with self._session_factory() as session:
            await session.execute(
                text(
                    "UPDATE bt_collect_job SET status = 'failed', "
                    "error_message = 'interrupted by restart', finished_at = now() "
                    "WHERE status = 'running'"
                )
            )
            job = BtCollectJob(status="running", trigger=trigger)
            session.add(job)
            await session.commit()
            return job.id

    async def _finish_job(
        self, job_id: int, status: str, stats: dict | None = None, error: str | None = None
    ) -> None:
        totals = {"found": 0, "new": 0, "skipped": 0, "blocked": 0}
        for value in (stats or {}).values():
            if isinstance(value, dict):
                for key in totals:
                    totals[key] += int(value.get(key, 0))
        async with self._session_factory() as session:
            await session.execute(
                text(
                    "UPDATE bt_collect_job SET status = :status, stats = CAST(:stats AS jsonb), "
                    "found_count = :found, new_count = :new, skipped_count = :skipped, "
                    "blocked_count = :blocked, error_message = :err, finished_at = NOW() "
                    "WHERE id = :jid"
                ),
                {
                    "status": status,
                    "stats": json.dumps(sanitize_nul(stats or {}), ensure_ascii=False),
                    "found": totals["found"],
                    "new": totals["new"],
                    "skipped": totals["skipped"],
                    "blocked": totals["blocked"],
                    "err": (error or "")[:MAX_ERROR_LEN] or None,
                    "jid": job_id,
                },
            )
            await session.commit()

    async def _execute(self, source_codes: list[str] | None) -> dict:
        stats: dict = {}
        started = time.monotonic()
        async with self._session_factory() as session:
            sql = (
                "SELECT id, source_code, adapter_type, endpoint, config, last_collect_at "
                "FROM bt_source WHERE enabled = TRUE AND adapter_type IN :adapters"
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
        for source in sorted(sources, key=lambda s: s["source_code"]):
            code = source["source_code"]
            source_start = time.monotonic()
            try:
                async with self._session_factory() as session:
                    result = await self._collect_source(session, source)
                    await session.commit()
                result["seconds"] = round(time.monotonic() - source_start, 2)
                stats[code] = result
                logger.info("bt collect source=%s %s", code, result)
            except Exception as exc:
                logger.exception("bt collect source=%s failed", code)
                stats[code] = {"error": str(exc)[:MAX_ERROR_LEN]}
                await self._record_failure(source["id"], str(exc))
        stats["total_seconds"] = round(time.monotonic() - started, 2)
        return stats

    async def _collect_source(self, session: AsyncSession, source: dict) -> dict:
        # 熔断检查：冷却期内直接跳过（不算失败）
        circuit = (
            await session.execute(
                text("SELECT circuit_open_until FROM bt_source WHERE id = :sid"),
                {"sid": source["id"]},
            )
        ).scalar_one_or_none()
        if circuit is not None and dt.datetime.now(dt.UTC) < circuit:
            return {"found": 0, "new": 0, "skipped": 0, "blocked": 0, "circuit": "open"}

        config = dict(source["config"] or {})
        config.setdefault("endpoint", source["endpoint"])
        adapter_cls = ADAPTERS[source["adapter_type"]]
        counters = {"found": 0, "new": 0, "skipped": 0, "blocked": 0}
        async with httpx.AsyncClient(
            timeout=30,
            headers={"User-Agent": COLLECT_USER_AGENT},
            transport=self._transport,
        ) as client:
            adapter = adapter_cls(client, config)
            async for raw in adapter.fetch_items(since=source["last_collect_at"]):
                for item in adapter.normalize(raw):
                    counters["found"] += 1
                    meta: TorrentMeta | None = None
                    magnet_uri = item.magnet_uri
                    if item.torrent_url:
                        # .torrent 直解：下载元数据文件（非资源内容），失败逐条跳过
                        try:
                            meta = await adapter.load_torrent(item.torrent_url)
                        except Exception as exc:
                            counters["skipped"] += 1
                            logger.warning(
                                "bt load .torrent failed url=%.200s: %s", item.torrent_url, exc
                            )
                            continue
                        magnet_uri = build_magnet(
                            meta.info_hash_v1, meta.info_hash_v2, meta.name, meta.trackers
                        )
                        if len(magnet_uri) > MAX_MAGNET_LEN:
                            magnet_uri = build_magnet(
                                meta.info_hash_v1, meta.info_hash_v2, meta.name
                            )
                    resource_id, created = await register_magnet(
                        session,
                        magnet_uri,
                        source_id=source["id"],
                        raw_ref=item.raw_ref,
                        title_hint=item.title,
                        exact_length=item.exact_length,
                        meta=meta,
                    )
                    if created:
                        counters["new"] += 1
                    else:
                        counters["skipped"] += 1
                    blocked = (
                        await session.execute(
                            text("SELECT blocked FROM bt_resource WHERE id = :rid"),
                            {"rid": resource_id},
                        )
                    ).scalar_one()
                    if blocked:
                        counters["blocked"] += 1
        await session.execute(
            text(
                "UPDATE bt_source SET last_collect_at = NOW(), "
                "total_found = total_found + :found, "
                "fail_streak = 0, circuit_open_until = NULL, updated_at = NOW() "
                "WHERE id = :sid"
            ),
            {"found": counters["found"], "sid": source["id"]},
        )
        return counters

    async def _record_failure(self, source_id: int, error: str) -> None:
        """单源失败：fail_streak+1，达阈值熔断冷却（独立事务，不影响其余源）。"""
        async with self._session_factory() as session:
            await session.execute(
                text(
                    "UPDATE bt_source SET fail_streak = fail_streak + 1, "
                    "circuit_open_until = CASE WHEN fail_streak + 1 >= :threshold "
                    # asyncpg 无法将字符串参数绑定到 interval CAST，常量内联
                    f"THEN NOW() + INTERVAL '{CIRCUIT_COOLDOWN_MINUTES} minutes' "
                    "ELSE circuit_open_until END, "
                    "updated_at = NOW() WHERE id = :sid"
                ),
                {
                    "threshold": CIRCUIT_FAIL_THRESHOLD,
                    "sid": source_id,
                },
            )
            await session.commit()
        logger.warning("bt source %s failure recorded: %.200s", source_id, error)


# 模块级单例：API 进程内共享（daemon 与手工触发互斥由单飞锁保证）
service = BtCollectService()
