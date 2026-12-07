"""仪表盘统计与系统运维 API。

- 统计查询全部走单表聚合/索引扫描（迁移 0003 已建索引），杜绝全表慢扫描；
- MinIO CAS 存储统计走 TTL 缓存（60s），避免仪表盘高频刷新反复 list_objects；
- GC / 僵尸恢复直接复用 T4.5 的 maintenance 运维函数，Web 进程不实现第二套逻辑。
"""

import asyncio
import logging
import time

from fastapi import APIRouter, Depends
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import (
    CasStats,
    DailyStat,
    DashboardStats,
    GcRequest,
    GcResponse,
    HourlyStat,
    MaintenanceResult,
    PageTypeStat,
    SecurityPolicy,
    TaskStatusStat,
    WorkerStatus,
)
from crawler.core.config import settings
from crawler.core.ssrf_guard import ALLOWED_SCHEMES, get_blocked_networks
from crawler.settings import ROBOTSTXT_OBEY
from crawler.storage import minio_client as mc
from crawler.workers.maintenance import gc_orphan_objects, recover_zombie_parse_tasks

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["system"], dependencies=[Depends(get_current_user)])

# MinIO blobs/ 存储统计 TTL 缓存（list_objects 全量遍历较重，仪表盘高频刷新时复用）
_CAS_CACHE_TTL = 60.0
_cas_cache: dict = {"at": 0.0, "size_by_key": {}}

# CrawlDispatcher 心跳间隔 5 秒；超 60 秒无心跳视为失联/僵尸
_DISPATCHER_ALIVE_WINDOW = "60 seconds"
# 解析僵尸阈值与 maintenance 对齐
_PARSE_ZOMBIE_WINDOW = "10 minutes"


def _hash_to_storage_key(content_hash: str) -> str:
    """内容哈希 -> MinIO CAS key（对齐 pipeline 的 blobs/{h[:2]}/{h[2:4]}/{h}.html.gz 布局）。"""
    return f"blobs/{content_hash[:2]}/{content_hash[2:4]}/{content_hash}.html.gz"


async def _get_cas_storage_stats() -> dict[str, int]:
    """返回 blobs/ 全量对象 {key: size} 映射，TTL 缓存隔离 MinIO 遍历开销。"""
    now = time.monotonic()
    if now - _cas_cache["at"] < _CAS_CACHE_TTL:
        return _cas_cache["size_by_key"]
    minio = mc.build_minio_client()
    objects = await asyncio.to_thread(
        lambda: list(minio.list_objects(settings.minio_bucket, prefix="blobs/", recursive=True))
    )
    size_by_key = {o.object_name: int(o.size or 0) for o in objects}
    _cas_cache.update(at=now, size_by_key=size_by_key)
    return size_by_key


@router.get("/dashboard/stats", response_model=DashboardStats)
async def dashboard_stats(session: DbSession) -> DashboardStats:
    """仪表盘聚合统计：任务分布 / 采集趋势 / 解析积压 / CAS 去重效果。"""
    # 1. 任务状态分布（排除软删除）
    task_rows = (
        await session.execute(
            text(
                """
                SELECT task_status, COUNT(*)
                FROM crawl_task
                WHERE deleted_at IS NULL
                GROUP BY task_status
                """
            )
        )
    ).fetchall()
    tasks = [TaskStatusStat(status=r[0], count=int(r[1])) for r in task_rows]

    # 2. 采集与内容总量
    total_pages = (await session.execute(text("SELECT COUNT(*) FROM crawl_page"))).scalar_one()
    total_contents = (
        await session.execute(text("SELECT COUNT(*) FROM crawl_page_content"))
    ).scalar_one()

    # 3. 今日采集趋势（按小时）
    today_pages = (
        await session.execute(
            text("SELECT COUNT(*) FROM crawl_page WHERE fetched_at >= CURRENT_DATE")
        )
    ).scalar_one()
    trend_rows = (
        await session.execute(
            text(
                """
                SELECT EXTRACT(HOUR FROM fetched_at)::int AS hour, COUNT(*)
                FROM crawl_page
                WHERE fetched_at >= CURRENT_DATE
                GROUP BY 1
                ORDER BY 1
                """
            )
        )
    ).fetchall()
    today_trend = [HourlyStat(hour=r[0], count=int(r[1])) for r in trend_rows]

    # 3b. 近 7 日采集/解析量趋势（按天，缺失日期补零）
    daily_rows = (
        await session.execute(
            text(
                """
                WITH days AS (
                    SELECT generate_series(CURRENT_DATE - 6, CURRENT_DATE, '1 day')::date AS day
                ),
                pages AS (
                    SELECT fetched_at::date AS day, COUNT(*) AS pages
                    FROM crawl_page
                    WHERE fetched_at >= CURRENT_DATE - 6
                    GROUP BY 1
                ),
                contents AS (
                    SELECT parsed_at::date AS day, COUNT(*) AS contents
                    FROM crawl_page_content
                    WHERE parsed_at >= CURRENT_DATE - 6
                    GROUP BY 1
                )
                SELECT d.day, COALESCE(p.pages, 0), COALESCE(c.contents, 0)
                FROM days d
                LEFT JOIN pages p ON p.day = d.day
                LEFT JOIN contents c ON c.day = d.day
                ORDER BY d.day
                """
            )
        )
    ).fetchall()
    daily_trend = [
        DailyStat(day=r[0].isoformat(), pages=int(r[1]), contents=int(r[2])) for r in daily_rows
    ]

    # 3c. 页面类型分布（结构化内容按 page_type 聚合）
    type_rows = (
        await session.execute(
            text(
                """
                SELECT page_type, COUNT(*)
                FROM crawl_page_content
                GROUP BY page_type
                ORDER BY 2 DESC
                """
            )
        )
    ).fetchall()
    page_types = [PageTypeStat(page_type=r[0], count=int(r[1])) for r in type_rows]

    # 4. 解析队列积压
    queue_rows = (
        await session.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                    COUNT(*) FILTER (WHERE status = 'retry') AS retry,
                    COUNT(*) FILTER (WHERE status = 'running') AS running
                FROM crawl_parse_task
                """
            )
        )
    ).fetchone()
    backlog = int(queue_rows.pending) + int(queue_rows.retry)

    # 5. CAS 去重效果：原始总字节 vs 唯一哈希去重后实际存储字节
    cas_row = (
        await session.execute(
            text(
                """
                SELECT COALESCE(SUM(content_length), 0)::bigint AS total_bytes,
                       ARRAY_AGG(DISTINCT content_hash) AS hashes
                FROM crawl_page
                WHERE content_hash IS NOT NULL
                """
            )
        )
    ).fetchone()
    total_bytes = int(cas_row.total_bytes)
    hashes = list(cas_row.hashes or [])
    size_by_key = await _get_cas_storage_stats()
    # 去重后存储：仅统计被引用的唯一哈希对象（孤儿对象不计入去重效果）
    stored_bytes = sum(size_by_key.get(_hash_to_storage_key(h), 0) for h in hashes)
    orphan_objects = len(size_by_key) - len(
        set(size_by_key) & {_hash_to_storage_key(h) for h in hashes}
    )
    dedup_ratio = round(1.0 - stored_bytes / total_bytes, 4) if total_bytes > 0 else 0.0
    cas = CasStats(
        total_bytes=total_bytes,
        unique_hashes=len(hashes),
        stored_bytes=stored_bytes,
        object_count=len(size_by_key),
        orphan_objects=orphan_objects,
        dedup_ratio=dedup_ratio,
    )
    return DashboardStats(
        tasks=tasks,
        total_pages=total_pages,
        total_contents=total_contents,
        today_pages=today_pages,
        today_trend=today_trend,
        daily_trend=daily_trend,
        page_types=page_types,
        parse_queue_backlog=backlog,
        parse_running=int(queue_rows.running),
        cas=cas,
    )


@router.get("/system/workers", response_model=WorkerStatus)
async def system_workers(session: DbSession) -> WorkerStatus:
    """CrawlDispatcher 与 ParseWorker 运行状态（含僵尸任务计数）。"""
    # 1. 调度器：running 任务数 + 新鲜心跳任务数（dispatcher 5s 刷一次心跳）
    # 窗口为代码常量，直接内联（asyncpg 不支持字符串参数绑定到 interval）
    crawl_row = (
        await session.execute(
            text(
                f"""
                SELECT COUNT(*) AS running_tasks,
                       COUNT(*) FILTER (
                           WHERE heartbeat_at >= NOW() - INTERVAL '{_DISPATCHER_ALIVE_WINDOW}'
                       ) AS fresh
                FROM crawl_task
                WHERE task_status = 'running' AND deleted_at IS NULL
                """
            )
        )
    ).fetchone()
    running_tasks = int(crawl_row.running_tasks)
    fresh_heartbeat = int(crawl_row.fresh)
    # 无运行任务时心跳无处写入（dispatcher 仅在 running 任务上刷心跳），
    # 视为“空闲”而非离线；仅当存在 running 任务且全部心跳过期时才判定离线。
    dispatcher_alive = fresh_heartbeat > 0 or running_tasks == 0
    crawl_zombies = running_tasks - fresh_heartbeat

    # 2. 解析队列状态
    parse_row = (
        await session.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                    COUNT(*) FILTER (WHERE status = 'retry') AS retry,
                    COUNT(*) FILTER (WHERE status = 'running') AS running
                FROM crawl_parse_task
                """
            )
        )
    ).fetchone()

    # 3. 近 1 小时解析完成数与速率
    completed_1h = (
        await session.execute(
            text(
                """
                SELECT COUNT(*) FROM crawl_parse_task
                WHERE status = 'completed' AND completed_at >= NOW() - INTERVAL '1 hour'
                """
            )
        )
    ).scalar_one()

    # 4. 解析僵尸（running 超 10 分钟）
    parse_zombies = (
        await session.execute(
            text(
                f"""
                SELECT COUNT(*) FROM crawl_parse_task
                WHERE status = 'running'
                  AND started_at < NOW() - INTERVAL '{_PARSE_ZOMBIE_WINDOW}'
                """
            )
        )
    ).scalar_one()

    return WorkerStatus(
        dispatcher_alive=dispatcher_alive,
        dispatcher_running_tasks=running_tasks,
        crawl_zombies=int(crawl_zombies),
        parse_pending=int(parse_row.pending),
        parse_retry=int(parse_row.retry),
        parse_running=int(parse_row.running),
        parse_completed_1h=int(completed_1h),
        parse_rate_per_min=round(int(completed_1h) / 60.0, 2),
        parse_zombies=int(parse_zombies),
    )


@router.get("/system/security-policy", response_model=SecurityPolicy)
async def security_policy() -> SecurityPolicy:
    """当前生效的安全策略只读视图（SSRF 网段 / 单页上限 / Robots / Playwright 配额）。"""
    raw_hosts = (settings.ssrf_allowed_hosts or "").strip()
    return SecurityPolicy(
        allowed_schemes=sorted(ALLOWED_SCHEMES),
        blocked_networks=get_blocked_networks(),
        ssrf_allowed_hosts=[h.strip() for h in raw_hosts.split(",") if h.strip()],
        download_maxsize=settings.download_maxsize,
        robots_obey=ROBOTSTXT_OBEY,
        playwright_max_contexts=settings.playwright_max_contexts,
        playwright_max_pages_per_context=settings.playwright_max_pages_per_context,
        playwright_navigation_timeout_ms=settings.playwright_navigation_timeout_ms,
    )


@router.post("/system/maintenance/recover-zombies", response_model=MaintenanceResult)
async def recover_zombies() -> MaintenanceResult:
    """一键恢复僵尸解析任务（running 超 10 分钟 -> retry）。"""
    count = await recover_zombie_parse_tasks()
    return MaintenanceResult(
        action="recover-zombies",
        affected_count=count,
        message=f"{count} zombie parse tasks reset to retry",
    )


async def _run_gc(dry_run: bool, retention_hours: int) -> GcResponse:
    result = await gc_orphan_objects(retention_hours=retention_hours, dry_run=dry_run)
    verb = "would be removed" if dry_run else "removed"
    return GcResponse(
        orphan_count=result.removed,
        referenced_count=result.referenced,
        total_objects=result.total_objects,
        dry_run=dry_run,
        message=(
            f"{result.removed} orphan objects {verb} "
            f"(referenced={result.referenced} total={result.total_objects} "
            f"retained={result.retained})"
        ),
    )


@router.post("/system/maintenance/gc-preview", response_model=GcResponse)
async def gc_preview(body: GcRequest) -> GcResponse:
    """预览 MinIO CAS 孤儿对象（dry-run，不实际删除）。"""
    return await _run_gc(dry_run=True, retention_hours=body.retention_hours)


@router.post("/system/maintenance/gc-run", response_model=GcResponse)
async def gc_run(body: GcRequest) -> GcResponse:
    """实际清理 MinIO CAS 孤儿对象（超过保留期且无引用）。"""
    return await _run_gc(dry_run=False, retention_hours=body.retention_hours)
