"""调度引擎（M7 自主调度）：到期计划的领取、任务创建与防重叠执行历史。

由 CrawlDispatcher 主循环周期性调用 `dispatch_due_schedules()`：
- 领取 `next_run_at <= NOW()` 且 enabled 的调度计划（FOR UPDATE SKIP LOCKED 防多实例抢占），
  领取时立即推进 next_run_at 并提交，杜绝双实例重复触发；
- 重叠保护：上一次触发产生的任务仍处于 pending/running/paused 时跳过本次并记录历史；
- 无论成功/跳过/失败均推进 next_run_at（interval 采用 max(now, next_run_at) 起点，
  长期停机后不产生追赶风暴），避免到期行被反复重试。
"""

import datetime as dt
import logging
from urllib.parse import urlsplit

from croniter import croniter
from sqlalchemy import text

from crawler.storage import repositories
from crawler.storage.postgres import session_factory

logger = logging.getLogger(__name__)

# 视为"上一次运行未结束"的任务状态（触发重叠保护，避免同计划任务堆积）
_ACTIVE_STATUSES = ("pending", "running", "paused")

# 非法触发规则时的兜底重试间隔（小时）
_FALLBACK_RETRY_HOURS = 1


def compute_next_run_at(
    schedule_type: str,
    interval_seconds: int | None,
    cron_expr: str | None,
    after: dt.datetime,
) -> dt.datetime:
    """计算下一次运行时间（要求 after 为 aware datetime，返回同样 aware）。"""
    if schedule_type == "interval":
        if not interval_seconds or interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive for interval schedule")
        return after + dt.timedelta(seconds=interval_seconds)
    if schedule_type == "cron":
        if not cron_expr:
            raise ValueError("cron_expr required for cron schedule")
        return croniter(cron_expr, after).get_next(dt.datetime)
    raise ValueError(f"unsupported schedule_type: {schedule_type}")


async def dispatch_due_schedules() -> dict[str, int]:
    """领取并触发所有到期调度计划，返回 {triggered/skipped/failed} 计数。"""
    result = {"triggered": 0, "skipped": 0, "failed": 0}
    now = dt.datetime.now(dt.UTC)
    schedules = await _claim_due_schedules(now)
    for sch in schedules:
        outcome = await _run_once(sch, now)
        result[outcome] += 1
    return result


async def trigger_schedule_now(schedule_id: int) -> dict:
    """立即触发一次指定计划（供 API 使用）：不推进 next_run_at。

    重叠保护：上一次任务仍在活动状态时返回 skipped（由调用方决定是否 409）。
    返回 {"status": "triggered"/"skipped", "task_id", "reason"}。
    """
    async with session_factory() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT id, name, task_config, schedule_type, interval_seconds,
                           cron_expr, last_task_id, run_count
                    FROM crawl_schedule
                    WHERE id = :sid AND deleted_at IS NULL
                    FOR UPDATE
                    """
                ),
                {"sid": schedule_id},
            )
        ).fetchone()
        if row is None:
            await session.commit()
            raise ValueError(f"schedule {schedule_id} not found")
        sch = dict(row._mapping)
        await session.commit()

    if await _has_active_task(sch["last_task_id"]):
        await _record_run(schedule_id, None, "skipped", "previous task still active")
        return {
            "status": "skipped",
            "task_id": None,
            "reason": f"previous task {sch['last_task_id']} still active",
        }

    try:
        task_id = await _create_task_from_config(sch)
    except Exception as exc:
        await _record_run(schedule_id, None, "failed", str(exc)[:500])
        raise
    await _record_run(schedule_id, task_id, "triggered", None)
    await _finish_triggered(schedule_id, task_id)
    logger.info("schedule %s triggered manually, task %s", schedule_id, task_id)
    return {"status": "triggered", "task_id": task_id, "reason": None}


async def _claim_due_schedules(now: dt.datetime) -> list[dict]:
    """领取到期计划并原子推进 next_run_at（防止多 dispatcher 实例重复触发）。"""
    try:
        async with session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, name, task_config, schedule_type, interval_seconds,
                               cron_expr, last_task_id, next_run_at, run_count
                        FROM crawl_schedule
                        WHERE enabled AND deleted_at IS NULL AND next_run_at <= NOW()
                        ORDER BY next_run_at
                        FOR UPDATE SKIP LOCKED
                        """
                    )
                )
            ).fetchall()
            schedules = [dict(r._mapping) for r in rows]
            for sch in schedules:
                next_run_at = _advance(sch, now)
                await session.execute(
                    text(
                        """
                        UPDATE crawl_schedule
                        SET next_run_at = :next, updated_at = NOW()
                        WHERE id = :sid
                        """
                    ),
                    {"next": next_run_at, "sid": sch["id"]},
                )
            await session.commit()
        return schedules
    except Exception:
        logger.exception("failed to claim due schedules")
        return []


def _advance(sch: dict, now: dt.datetime) -> dt.datetime:
    """推进 next_run_at：interval 以 max(now, 原计划时间) 为起点防追赶风暴。"""
    base = now
    if sch["next_run_at"] is not None and sch["next_run_at"] > now:
        base = sch["next_run_at"]
    try:
        return compute_next_run_at(
            sch["schedule_type"], sch["interval_seconds"], sch["cron_expr"], base
        )
    except Exception:
        # 非法规则（如手改 DB 的 cron 表达式）：兜底 1 小时后重试，避免死循环
        logger.warning(
            "schedule %s has invalid rule, retry in %dh",
            sch["id"],
            _FALLBACK_RETRY_HOURS,
        )
        return now + dt.timedelta(hours=_FALLBACK_RETRY_HOURS)


async def _run_once(sch: dict, now: dt.datetime) -> str:
    """触发单个计划一次：重叠跳过 / 创建任务 / 失败记录（均写入执行历史）。"""
    try:
        if await _has_active_task(sch["last_task_id"]):
            await _record_run(sch["id"], None, "skipped", "previous task still active")
            logger.info(
                "schedule %s skipped: previous task %s active",
                sch["id"],
                sch["last_task_id"],
            )
            return "skipped"

        task_id = await _create_task_from_config(sch)
        await _record_run(sch["id"], task_id, "triggered", None)
        await _finish_triggered(sch["id"], task_id)
        logger.info("schedule %s triggered task %s", sch["id"], task_id)
        return "triggered"
    except Exception as exc:
        logger.exception("schedule %s run failed", sch["id"])
        await _record_run(sch["id"], None, "failed", str(exc)[:500])
        return "failed"


async def _has_active_task(task_id: int | None) -> bool:
    """上一次触发的任务是否仍在活动状态（pending/running/paused）。"""
    if not task_id:
        return False
    async with session_factory() as session:
        status = (
            await session.execute(
                text("SELECT task_status FROM crawl_task WHERE id = :tid"), {"tid": task_id}
            )
        ).scalar()
    return status in _ACTIVE_STATUSES


async def _create_task_from_config(sch: dict) -> int:
    """按计划任务模板创建抓取任务（seed_urls 已由 API 层 SSRF 校验并归一化）。"""
    cfg = sch["task_config"] or {}
    seed_urls = list(cfg.get("seed_urls") or [])
    if not seed_urls:
        raise ValueError("schedule task_config missing seed_urls")
    hosts: list[str] = []
    for url in seed_urls:
        host = urlsplit(url).hostname
        if host and host.lower() not in hosts:
            hosts.append(host.lower())
    if not hosts:
        raise ValueError("cannot derive allowed domains from seed urls")

    async with session_factory() as session:
        return await repositories.TaskRepository.create_task(
            session,
            task_name=f"{sch['name']} #{sch['run_count'] + 1}",
            seed_urls=seed_urls,
            allowed_domains=hosts,
            scope=cfg.get("scope", "domain"),
            max_depth=int(cfg.get("max_depth", 3)),
            max_pages=int(cfg.get("max_pages", 1000)),
            render_mode=cfg.get("render_mode", "auto"),
            save_raw=bool(cfg.get("save_raw", True)),
            ignore_query_params=list(cfg.get("ignore_query_params") or []),
            json_api_config=cfg.get("json_api_config"),
            parse_hint=cfg.get("parse_hint"),
        )


async def _record_run(
    schedule_id: int, task_id: int | None, status: str, error_message: str | None
) -> None:
    """写入一条执行历史（triggered/skipped/failed），失败时同步写任务异常流水。"""
    async with session_factory() as session:
        await session.execute(
            text(
                """
                INSERT INTO crawl_schedule_run (schedule_id, task_id, status, error_message)
                VALUES (:sid, :task_id, :status, :err)
                """
            ),
            {"sid": schedule_id, "task_id": task_id, "status": status, "err": error_message},
        )
        if status == "failed":
            await repositories.ErrorRepository.record_task_error(
                session,
                task_id=task_id,
                stage="schedule",
                error_type="schedule_error",
                message=error_message or "schedule run failed",
                context={"schedule_id": schedule_id},
            )
        await session.commit()


async def _finish_triggered(schedule_id: int, task_id: int) -> None:
    """触发成功后回填计划统计（last_run_at/last_task_id/run_count）。"""
    async with session_factory() as session:
        await session.execute(
            text(
                """
                UPDATE crawl_schedule
                SET last_run_at = NOW(), last_task_id = :tid,
                    run_count = run_count + 1, updated_at = NOW()
                WHERE id = :sid
                """
            ),
            {"tid": task_id, "sid": schedule_id},
        )
        await session.commit()
