"""志愿填报数据同步服务：全量重建编排、单飞保护、定期同步调度。

- 同步采用"逐域全量重建"：每个域在独立事务中 DELETE + 分批 INSERT，
  任一域失败即中止并把作业标记 failed（已完成的域保留完整一致的重建结果）；
- 单飞保护：进程内 asyncio.Lock + gaokao_sync_job 状态兜底（重启后遗留
  running 作业在下次同步启动时标记为 interrupted）；
- 定期同步：由 API 进程内 daemon 循环调用 tick_schedule，间隔与开关存于
  gaokao_sync_config（单行表）。
"""

import asyncio
import datetime as dt
import logging
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from crawler.gaokao import syncers
from crawler.gaokao.models import GaokaoSyncJob
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

TICK_INTERVAL_SECONDS = 60  # 定期同步巡检间隔


class SyncBusyError(Exception):
    """同步任务已在运行，拒绝并发触发。"""


class GaokaoSyncService:
    """同步编排：run_sync 逐域重建，overview 汇总统计。

    session_factory 可注入（测试用 NullPool 工厂隔离事件循环）。
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._lock = asyncio.Lock()
        self._current_job_id: int | None = None
        self._session_factory = session_factory or default_session_factory

    @property
    def is_running(self) -> bool:
        return self._current_job_id is not None

    async def run_sync(self, trigger: str, url_subset: str | None = None) -> int:
        """执行一次全量同步（后台任务中调用），返回作业 id。

        url_subset：仅同步匹配该 LIKE 片段的 URL（集成测试小范围验证用）。
        """
        if self.is_running:
            raise SyncBusyError(f"sync already running (job {self._current_job_id})")
        async with self._lock:
            if self._current_job_id is not None:
                raise SyncBusyError("sync already running")
            job_id = await self._create_job(trigger)
            self._current_job_id = job_id

        try:
            stats = await self._execute(job_id, url_subset)
            await self._finish_job(job_id, status="success", stats=stats)
        except Exception as exc:
            logger.exception("gaokao sync job %s failed", job_id)
            await self._finish_job(job_id, status="failed", error=str(exc))
            raise
        finally:
            self._current_job_id = None
        return job_id

    async def tick_schedule(self) -> int | None:
        """定期同步巡检：配置启用且到点则触发，返回触发的作业 id（未触发返 None）。"""
        if self.is_running:
            return None
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT enabled, interval_hours, last_run_at "
                        "FROM gaokao_sync_config WHERE id = 1"
                    )
                )
            ).fetchone()
            if row is None:
                return None
            enabled, interval_hours, last_run_at = row
            if not enabled or interval_hours is None:
                return None
            now = dt.datetime.now(dt.UTC)
            if last_run_at is not None:
                due = last_run_at + dt.timedelta(hours=interval_hours)
                if now < due:
                    return None
        logger.info("gaokao periodic sync due, triggering")
        return await self.run_sync("schedule")

    async def _create_job(self, trigger: str) -> int:
        async with self._session_factory() as session:
            # 重启后遗留的 running 作业标记为 interrupted（本次触发之外的才处理）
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

    async def _execute(self, job_id: int, url_subset: str | None) -> dict:
        stats: dict = {}
        started = time.monotonic()
        async with self._session_factory() as session:
            for domain in syncers.DOMAIN_ORDER:
                domain_start = time.monotonic()
                try:
                    result = await syncers.rebuild_domain(session, domain, url_subset)
                    await session.commit()
                except Exception:
                    await session.rollback()
                    raise
                seconds = round(time.monotonic() - domain_start, 2)
                result["seconds"] = seconds
                stats[domain] = result
                logger.info("gaokao sync job=%s domain=%s %s", job_id, domain, result)
        stats["total_seconds"] = round(time.monotonic() - started, 2)
        return stats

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
            await session.execute(
                text(
                    "UPDATE gaokao_sync_config SET last_run_at = now(), "
                    "last_run_status = :status WHERE id = 1"
                ),
                {"status": status},
            )
            await session.commit()

    async def overview(self) -> dict:
        """汇总：各域行数、最近作业、运行状态、定期同步配置。"""
        counts: dict[str, int] = {}
        async with self._session_factory() as session:
            for domain, table in syncers.DOMAIN_TABLES.items():
                counts[domain] = (
                    await session.execute(text(f"SELECT COUNT(*) FROM {table}"))
                ).scalar_one()
            job = (
                await session.execute(
                    text(
                        "SELECT id, status, trigger, started_at, finished_at, "
                        "error_message, stats FROM gaokao_sync_job "
                        "ORDER BY id DESC LIMIT 1"
                    )
                )
            ).fetchone()
            config = (
                await session.execute(
                    text(
                        "SELECT enabled, interval_hours, last_run_at, last_run_status "
                        "FROM gaokao_sync_config WHERE id = 1"
                    )
                )
            ).fetchone()
        return {
            "counts": counts,
            "total_rows": sum(counts.values()),
            "running": self.is_running,
            "running_job_id": self._current_job_id,
            "last_job": dict(job._mapping) if job is not None else None,
            "config": dict(config._mapping) if config is not None else None,
        }

    async def get_sync_jobs(self, page: int, page_size: int) -> dict:
        """同步历史分页。"""
        async with self._session_factory() as session:
            total = (
                await session.execute(text("SELECT COUNT(*) FROM gaokao_sync_job"))
            ).scalar_one()
            rows = (
                await session.execute(
                    text(
                        "SELECT id, status, trigger, started_at, finished_at, "
                        "error_message, stats FROM gaokao_sync_job "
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

    async def get_config(self) -> dict:
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT enabled, interval_hours, last_run_at, last_run_status, "
                        "updated_at FROM gaokao_sync_config WHERE id = 1"
                    )
                )
            ).fetchone()
        return dict(row._mapping)

    async def update_config(self, enabled: bool, interval_hours: int) -> dict:
        async with self._session_factory() as session:
            await session.execute(
                text(
                    "UPDATE gaokao_sync_config SET enabled = :enabled, "
                    "interval_hours = :hours, updated_at = now() WHERE id = 1"
                ),
                {"enabled": enabled, "hours": interval_hours},
            )
            await session.commit()
        return await self.get_config()


# 全局单例：API 路由与 daemon 循环共用（同一进程内单飞）
service = GaokaoSyncService()
