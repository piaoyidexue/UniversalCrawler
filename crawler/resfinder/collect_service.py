"""资源发现采集编排：逐源分派适配器、blocklist 前置拦截、fingerprint upsert 溯源。

- 单飞保护：asyncio.Lock + res_collect_job 状态兜底（重启遗留 running 标 interrupted）；
- 合规红线：blocklist 命中（fingerprint 或 title_pattern）在入库前拦截，防下架资源复活；
  upsert 绝不覆盖 blocked / alive_status（审核与探活结果不被采集冲掉）；
- 熔断：连续失败 CIRCUIT_FAIL_THRESHOLD 次停用 CIRCUIT_COOLDOWN_MINUTES 分钟；
- tick_schedule 按 collect_interval_minutes 触发到期源；探活 alive_check 供 worker 周期调用。
"""

import asyncio
import datetime as dt
import json
import logging

import httpx
from sqlalchemy import bindparam, func, literal_column, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from crawler.resfinder import linkparse
from crawler.resfinder.adapters import ADAPTERS, UnifiedResource
from crawler.resfinder.adapters.netdisk_official import NetdiskOfficialAdapter
from crawler.resfinder.constants import (
    CIRCUIT_COOLDOWN_MINUTES,
    CIRCUIT_FAIL_THRESHOLD,
    JOB_FAILED,
    JOB_RUNNING,
    JOB_SUCCESS,
)
from crawler.resfinder.models import ResCollectJob, ResResource, ResResourceSource
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

# 探活支持的平台（磁力/直链/other 无分享页可探）
PROBEABLE_PLATFORMS = ("baidu", "quark", "alipan", "115", "xunlei", "uc", "tianyi", "123", "cmcc")


class CollectBusyError(Exception):
    """采集任务已在运行，拒绝并发触发（API 层转 409）。"""


async def mark_source_result(
    session_factory: async_sessionmaker[AsyncSession], source_id: int, ok: bool, found: int = 0
) -> None:
    """成功清零熔断计数；失败累加，达阈值开启熔断冷却。success_rate 为 EMA。

    采集与实时插件聚合共用（插件失败同样计入熔断）。
    """
    async with session_factory() as session:
        if ok:
            await session.execute(
                text(
                    "UPDATE res_source SET last_collect_at = now(), "
                    "total_found = total_found + :found, fail_streak = 0, "
                    "circuit_open_until = NULL, "
                    "success_rate = success_rate * 0.8 + 0.2, updated_at = now() "
                    "WHERE id = :sid"
                ),
                {"sid": source_id, "found": found},
            )
        else:
            await session.execute(
                text(
                    "UPDATE res_source SET fail_streak = fail_streak + 1, "
                    "success_rate = success_rate * 0.8, "
                    "circuit_open_until = CASE WHEN fail_streak + 1 >= :threshold "
                    "THEN now() + make_interval(mins => :cooldown) "
                    "ELSE circuit_open_until END, "
                    "updated_at = now() WHERE id = :sid"
                ),
                {
                    "sid": source_id,
                    "threshold": CIRCUIT_FAIL_THRESHOLD,
                    "cooldown": CIRCUIT_COOLDOWN_MINUTES,
                },
            )
        await session.commit()


def _sanitize(obj):
    """递归剔除 NUL 字符（PostgreSQL text/jsonb 不接受 \\u0000）。"""
    if isinstance(obj, str):
        return obj.replace("\x00", "")
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


class ResCollectService:
    """采集编排：run_collect 逐源采集，ingest_resources 供长驻监听复用。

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
        self, trigger: str = "manual", source_ids: list[int] | None = None
    ) -> list[int]:
        """执行一轮采集（逐源独立作业与事务，单源失败不中断其余源），返回作业 id 列表。"""
        if self.is_running:
            raise CollectBusyError(f"collect already running (job {self._current_job_id})")
        async with self._lock:
            if self._current_job_id is not None:
                raise CollectBusyError("collect already running")
            self._current_job_id = -1  # 占位：本轮运行中
        job_ids: list[int] = []
        try:
            sources = await self._load_sources(source_ids)
            blocklist = await self._load_blocklist()
            for source in sources:
                job_id = await self._create_job(source["id"], trigger)
                self._current_job_id = job_id
                job_ids.append(job_id)
                try:
                    counters = await self._collect_source(source, blocklist)
                    await self._finish_job(job_id, JOB_SUCCESS, counters)
                    await self._mark_source_result(source["id"], ok=True, found=counters["found"])
                except Exception as exc:
                    logger.exception("res collect source=%s failed", source["source_code"])
                    await self._finish_job(
                        job_id, JOB_FAILED, {"found": 0, "new": 0, "blocked": 0}, error=str(exc)
                    )
                    await self._mark_source_result(source["id"], ok=False, found=0)
        finally:
            self._current_job_id = None
        return job_ids

    async def tick_schedule(self) -> list[int] | None:
        """定期巡检：触发到期且未熔断的启用源。"""
        if self.is_running:
            return None
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id FROM res_source "
                        "WHERE enabled = TRUE AND adapter_type IN :adapters "
                        "AND (circuit_open_until IS NULL OR circuit_open_until <= now()) "
                        "AND (last_collect_at IS NULL OR last_collect_at + "
                        "make_interval(mins => collect_interval_minutes) <= now()) "
                        "ORDER BY priority, id"
                    ).bindparams(bindparam("adapters", expanding=True)),
                    {"adapters": list(ADAPTERS)},
                )
            ).fetchall()
        due = [r[0] for r in rows]
        if not due:
            return None
        logger.info("resfinder periodic collect due: %s", due)
        return await self.run_collect("schedule", source_ids=due)

    async def ingest_resources(self, source_id: int, resources: list[UnifiedResource]) -> dict:
        """统一资源入库（长驻监听/采集共用）：blocklist 拦截 + upsert + 溯源。"""
        blocklist = await self._load_blocklist()
        counters = {"found": 0, "new": 0, "blocked": 0}
        async with self._session_factory() as session:
            for res in resources:
                counters["found"] += 1
                if self._is_blocked(res, blocklist):
                    counters["blocked"] += 1
                    continue
                inserted = await self._upsert_resource(session, source_id, res)
                if inserted:
                    counters["new"] += 1
            await session.commit()
        return counters

    async def alive_check(self, batch_size: int = 50) -> dict:
        """探活一批最旧未检资源（netdisk_official 探针），返回状态计数。"""
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, share_url, platform FROM res_resource "
                        "WHERE blocked = FALSE AND platform IN :platforms "
                        "ORDER BY last_checked_at ASC NULLS FIRST, id LIMIT :limit"
                    ).bindparams(bindparam("platforms", expanding=True)),
                    {"platforms": list(PROBEABLE_PLATFORMS), "limit": batch_size},
                )
            ).fetchall()
        stats = {"checked": 0, "alive": 0, "dead": 0, "unknown": 0, "error": 0}
        # 探活目标均为国内网盘域名：直连，不走容器注入的桌面代理（trust_env）
        async with httpx.AsyncClient(
            timeout=20, transport=self._transport, trust_env=False
        ) as client:
            probe = NetdiskOfficialAdapter(client, {})
            for rid, share_url, platform in rows:
                try:
                    result = await probe.probe(share_url, platform)
                    status = result["alive_status"]
                except Exception:
                    logger.warning("alive probe failed resource=%s", rid, exc_info=True)
                    stats["error"] += 1
                    status = "unknown"
                async with self._session_factory() as session:
                    await session.execute(
                        text(
                            "UPDATE res_resource SET alive_status = :status, "
                            "last_checked_at = now(), updated_at = now() WHERE id = :rid"
                        ),
                        {"status": status, "rid": rid},
                    )
                    await session.commit()
                stats["checked"] += 1
                stats[status] = stats.get(status, 0) + 1
        return stats

    # ---- 内部 ----

    async def _load_sources(self, source_ids: list[int] | None) -> list[dict]:
        async with self._session_factory() as session:
            sql = (
                "SELECT id, source_code, adapter_type, endpoint, config, last_collect_at "
                "FROM res_source WHERE adapter_type IN :adapters"
            )
            params: dict = {"adapters": list(ADAPTERS)}
            binds = [bindparam("adapters", expanding=True)]
            if source_ids:
                sql += " AND id IN :ids"
                params["ids"] = source_ids
                binds.append(bindparam("ids", expanding=True))
            else:
                sql += " AND enabled = TRUE"
            sql += " ORDER BY priority, id"
            rows = (await session.execute(text(sql).bindparams(*binds), params)).fetchall()
        return [dict(r._mapping) for r in rows]

    async def _load_blocklist(self) -> list[tuple[str, str | None]]:
        async with self._session_factory() as session:
            rows = (
                await session.execute(text("SELECT fingerprint, title_pattern FROM res_blocklist"))
            ).fetchall()
        return [(r[0], r[1]) for r in rows]

    @staticmethod
    def _is_blocked(res: UnifiedResource, blocklist: list[tuple[str, str | None]]) -> bool:
        for fp, pattern in blocklist:
            if res.fingerprint == fp:
                return True
            if pattern and pattern in res.title:
                return True
        return False

    async def _collect_source(self, source: dict, blocklist: list) -> dict:
        config = dict(source["config"] or {})
        if source["endpoint"]:
            config.setdefault("endpoint", source["endpoint"])
        adapter_cls = ADAPTERS[source["adapter_type"]]
        counters = {"found": 0, "new": 0, "blocked": 0}
        # config.direct=True 的源（国内网盘搜索站）直连，避开容器代理对国内站点的拦截
        async with httpx.AsyncClient(
            timeout=30, transport=self._transport, trust_env=not config.get("direct", False)
        ) as client:
            adapter = adapter_cls(client, config)
            async with self._session_factory() as session:
                async for raw in adapter.fetch_items(since=source["last_collect_at"]):
                    for res in adapter.normalize(_sanitize(raw)):
                        counters["found"] += 1
                        if self._is_blocked(res, blocklist):
                            counters["blocked"] += 1
                            continue
                        if await self._upsert_resource(session, source["id"], res):
                            counters["new"] += 1
                # 增量游标合并回 config（telegram/discord last_ids）
                if adapter.state:
                    merged = {**config, **adapter.state}
                    merged.pop("endpoint", None)
                    await session.execute(
                        text(
                            "UPDATE res_source SET config = CAST(:config AS jsonb), "
                            "updated_at = now() WHERE id = :sid"
                        ),
                        {"config": json.dumps(merged, ensure_ascii=False), "sid": source["id"]},
                    )
                await session.commit()
        return counters

    async def _upsert_resource(
        self, session: AsyncSession, source_id: int, res: UnifiedResource
    ) -> bool:
        """fingerprint upsert + 溯源行；返回是否新增资源。绝不覆盖 blocked/alive_status。"""
        title = res.title[:500]
        stmt = pg_insert(ResResource).values(
            fingerprint=res.fingerprint,
            title=title,
            title_norm=linkparse.title_norm(title),
            platform=res.platform,
            share_url=res.share_url,
            access_code=res.access_code,
            category=res.category,
            quality_score=linkparse.quality_score(
                title, res.access_code, res.platform, 1, res.publish_time
            ),
            publish_time=res.publish_time,
            extra=_sanitize(res.extra),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["fingerprint"],
            set_={
                "last_seen_at": func.now(),
                "access_code": func.coalesce(ResResource.access_code, stmt.excluded.access_code),
                "publish_time": func.coalesce(ResResource.publish_time, stmt.excluded.publish_time),
                "updated_at": func.now(),
            },
        ).returning(ResResource.id, literal_column("(xmax = 0)").label("inserted"))
        row = (await session.execute(stmt)).fetchone()
        resource_id, inserted = row[0], bool(row[1])
        trace = pg_insert(ResResourceSource).values(
            resource_id=resource_id, source_id=source_id, raw_ref=res.raw_ref[:500]
        )
        trace = trace.on_conflict_do_nothing(constraint="uk_res_resource_source").returning(
            ResResourceSource.id
        )
        trace_new = (await session.execute(trace)).fetchone() is not None
        if trace_new or inserted:
            # source_count = 溯源表 distinct 来源数；质量分随之重算
            await session.execute(
                text(
                    "UPDATE res_resource r SET "
                    "source_count = sub.cnt, "
                    "quality_score = :score_base + LEAST(20, 5 * sub.cnt), "
                    "updated_at = now() "
                    "FROM (SELECT COUNT(DISTINCT source_id) AS cnt "
                    "FROM res_resource_source WHERE resource_id = :rid) sub "
                    "WHERE r.id = :rid"
                ),
                {
                    "rid": resource_id,
                    "score_base": self._base_score(
                        title, res.access_code, res.platform, res.publish_time
                    ),
                },
            )
        return inserted

    @staticmethod
    def _base_score(
        title: str, access_code: str | None, platform: str, publish_time: dt.datetime | None
    ) -> int:
        """quality_score 去掉多源分量的基线（多源分量在 SQL 内按 distinct 来源数计算）。"""
        full = linkparse.quality_score(title, access_code, platform, 1, publish_time)
        return full - 5  # source_count=1 时多源分量为 5

    async def _create_job(self, source_id: int, trigger: str) -> int:
        async with self._session_factory() as session:
            await session.execute(
                text(
                    "UPDATE res_collect_job SET status = 'failed', "
                    "error_message = 'interrupted by restart', finished_at = now() "
                    "WHERE status = 'running'"
                )
            )
            job = ResCollectJob(source_id=source_id, status=JOB_RUNNING, trigger=trigger)
            session.add(job)
            await session.commit()
            return job.id

    async def _finish_job(
        self, job_id: int, status: str, counters: dict, error: str | None = None
    ) -> None:
        async with self._session_factory() as session:
            job = await session.get(ResCollectJob, job_id)
            if job is None:
                return
            job.status = status
            job.finished_at = dt.datetime.now(dt.UTC)
            job.found_count = counters.get("found", 0)
            job.new_count = counters.get("new", 0)
            job.blocked_count = counters.get("blocked", 0)
            job.error_message = error[:2000] if error else None
            await session.commit()

    async def _mark_source_result(self, source_id: int, ok: bool, found: int) -> None:
        await mark_source_result(self._session_factory, source_id, ok, found)

    # ---- 查询（管理 API 复用）----

    async def overview(self) -> dict:
        async with self._session_factory() as session:
            channels = (
                await session.execute(
                    text(
                        "SELECT channel_type, COUNT(*) AS total, "
                        "COUNT(*) FILTER (WHERE enabled) AS enabled, "
                        "COUNT(*) FILTER (WHERE circuit_open_until > now()) AS circuit_open "
                        "FROM res_source GROUP BY channel_type ORDER BY channel_type"
                    )
                )
            ).fetchall()
            counts = {}
            for key, sql in {
                "resources": "SELECT COUNT(*) FROM res_resource",
                "alive": "SELECT COUNT(*) FROM res_resource WHERE alive_status = 'alive'",
                "dead": "SELECT COUNT(*) FROM res_resource WHERE alive_status = 'dead'",
                "blocked": "SELECT COUNT(*) FROM res_resource WHERE blocked",
                "takedowns_pending": "SELECT COUNT(*) FROM res_takedown WHERE status = 'pending'",
                "blocklist": "SELECT COUNT(*) FROM res_blocklist",
            }.items():
                counts[key] = (await session.execute(text(sql))).scalar_one()
            job = (
                await session.execute(
                    text(
                        "SELECT id, source_id, trigger, status, found_count, new_count, "
                        "blocked_count, started_at, finished_at, error_message "
                        "FROM res_collect_job ORDER BY id DESC LIMIT 1"
                    )
                )
            ).fetchone()
            config = (
                await session.execute(
                    text(
                        "SELECT realtime_enabled, plugin_timeout_ms, alive_interval_hours, "
                        "public_daily_quota FROM res_config WHERE id = 1"
                    )
                )
            ).fetchone()
        return {
            "channels": [dict(r._mapping) for r in channels],
            "counts": counts,
            "running": self.is_running,
            "last_job": dict(job._mapping) if job is not None else None,
            "config": dict(config._mapping) if config is not None else None,
        }

    async def get_jobs(self, page: int, page_size: int, source_id: int | None = None) -> dict:
        where = "WHERE source_id = :sid" if source_id else ""
        params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
        if source_id:
            params["sid"] = source_id
        async with self._session_factory() as session:
            total = (
                await session.execute(text(f"SELECT COUNT(*) FROM res_collect_job {where}"), params)
            ).scalar_one()
            rows = (
                await session.execute(
                    text(
                        "SELECT id, source_id, trigger, status, found_count, new_count, "
                        "blocked_count, started_at, finished_at, error_message "
                        f"FROM res_collect_job {where} ORDER BY id DESC "
                        "LIMIT :limit OFFSET :offset"
                    ),
                    params,
                )
            ).fetchall()
        return {
            "items": [dict(r._mapping) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


# 模块级单例（worker 与路由共用）
service = ResCollectService()
