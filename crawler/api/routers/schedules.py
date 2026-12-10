"""调度计划管理 API：CRUD / 启停 / 立即触发 / 执行历史（M7 自主调度）。

- 创建与更新时对模板 seed_urls 强制 `normalize_url` + `is_safe_url_async`（SSRF 拦截，
  与任务创建同等级安全约束），模板仅存储归一化后的种子，allowed_domains 由触发时推导；
- next_run_at 统一由 `schedule_engine.compute_next_run_at` 计算（interval = now + 间隔，
  cron 用 croniter 取下一次命中）；
- 立即触发复用 `schedule_engine.trigger_schedule_now`：重叠保护命中时返回 409；
- 周期触发由 CrawlDispatcher 主循环自动完成，本模块只负责管理数据。
"""

import datetime as dt
import json
import logging

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import (
    MessageResponse,
    PageResponse,
    ScheduleCreateRequest,
    ScheduleCreateResponse,
    ScheduleItem,
    ScheduleRunItem,
    ScheduleRunResponse,
)
from crawler.core.ssrf_guard import is_safe_url_async
from crawler.core.url_normalizer import normalize_url
from crawler.models.schemas import PAGE_TYPES
from crawler.workers import schedule_engine

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/schedules",
    tags=["schedules"],
    dependencies=[Depends(get_current_user)],
)

# 列表/详情共用列（LEFT JOIN crawl_task 展示上次触发任务状态）
_SCHEDULE_COLUMNS = """
    s.id, s.name, s.schedule_type, s.interval_seconds, s.cron_expr,
    s.task_config, s.enabled, s.next_run_at, s.last_run_at, s.last_task_id,
    s.run_count, s.created_at,
    t.task_status AS last_task_status
"""


async def _validate_seed_urls(seed_urls: list[str]) -> list[str]:
    """SSRF 校验并归一化种子 URL（与任务创建接口同等级约束）。"""
    normalized: list[str] = []
    for raw in seed_urls:
        raw = raw.strip()
        try:
            url = normalize_url(raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"invalid seed url: {raw}")
        if not await is_safe_url_async(url):
            raise HTTPException(status_code=400, detail=f"seed url blocked by SSRF guard: {url}")
        normalized.append(url)
    return normalized


def _validate_parse_hint(parse_hint: str | None) -> None:
    """解析提示必须是已注册页面类型（与任务创建接口同等级约束）。"""
    if parse_hint and parse_hint not in PAGE_TYPES:
        raise HTTPException(status_code=422, detail=f"invalid parse_hint: {parse_hint}")


def _resolve_rule(body: ScheduleCreateRequest) -> tuple[int | None, str | None]:
    """校验触发规则，返回规范化后的 (interval_seconds, cron_expr)。"""
    if body.schedule_type == "interval":
        if body.interval_seconds is None:
            raise HTTPException(
                status_code=422, detail="interval_seconds required for interval schedule"
            )
        return body.interval_seconds, None
    if not body.cron_expr:
        raise HTTPException(status_code=422, detail="cron_expr required for cron schedule")
    if not croniter.is_valid(body.cron_expr):
        raise HTTPException(status_code=422, detail=f"invalid cron expression: {body.cron_expr}")
    return None, body.cron_expr


def _next_run_at_now(
    schedule_type: str, interval_seconds: int | None, cron_expr: str | None
) -> dt.datetime:
    """以当前时间为基准计算初始 next_run_at。"""
    try:
        return schedule_engine.compute_next_run_at(
            schedule_type, interval_seconds, cron_expr, dt.datetime.now(dt.UTC)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


async def _lock_schedule(session, schedule_id: int):
    """行锁读取调度计划（更新/启停/删除接口防并发冲突）。"""
    row = (
        await session.execute(
            text("SELECT * FROM crawl_schedule WHERE id = :sid FOR UPDATE"),
            {"sid": schedule_id},
        )
    ).fetchone()
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="schedule not found")
    return row


@router.get("", response_model=PageResponse[ScheduleItem])
async def list_schedules(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=100, description="计划名称关键词"),
    enabled: bool | None = Query(default=None, description="按启用状态过滤"),
) -> PageResponse[ScheduleItem]:
    """分页查询调度计划列表（按名称关键词/启用状态过滤）。"""
    where = ["s.deleted_at IS NULL"]
    params: dict = {}
    if keyword:
        where.append("s.name ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    if enabled is not None:
        where.append("s.enabled = :enabled")
        params["enabled"] = enabled
    where_sql = " AND ".join(where)

    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM crawl_schedule s WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_SCHEDULE_COLUMNS}
                FROM crawl_schedule s
                LEFT JOIN crawl_task t ON t.id = s.last_task_id
                WHERE {where_sql}
                ORDER BY s.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[ScheduleItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=ScheduleCreateResponse, status_code=201)
async def create_schedule(
    body: ScheduleCreateRequest, session: DbSession
) -> ScheduleCreateResponse:
    """创建调度计划：SSRF 校验模板种子 -> 计算初始 next_run_at -> 写入 crawl_schedule。"""
    interval_seconds, cron_expr = _resolve_rule(body)
    seed_urls = await _validate_seed_urls(body.task_config.seed_urls)
    _validate_parse_hint(body.task_config.parse_hint)
    next_run_at = _next_run_at_now(body.schedule_type, interval_seconds, cron_expr)

    task_config = body.task_config.model_dump()
    task_config["seed_urls"] = seed_urls

    new_id = (
        await session.execute(
            text(
                """
                INSERT INTO crawl_schedule
                    (name, schedule_type, interval_seconds, cron_expr, task_config, next_run_at)
                VALUES (:name, :stype, :interval, :cron, CAST(:cfg AS jsonb), :next)
                RETURNING id
                """
            ),
            {
                "name": body.name,
                "stype": body.schedule_type,
                "interval": interval_seconds,
                "cron": cron_expr,
                "cfg": json.dumps(task_config, ensure_ascii=False),
                "next": next_run_at,
            },
        )
    ).scalar_one()
    await session.commit()
    logger.info("schedule %s created via api (type=%s)", new_id, body.schedule_type)
    return ScheduleCreateResponse(
        id=new_id, name=body.name, next_run_at=next_run_at, message="schedule created"
    )


@router.get("/{schedule_id}", response_model=ScheduleItem)
async def get_schedule(schedule_id: int, session: DbSession) -> ScheduleItem:
    """调度计划详情（含上次触发任务状态）。"""
    row = (
        await session.execute(
            text(
                f"""
                SELECT {_SCHEDULE_COLUMNS}
                FROM crawl_schedule s
                LEFT JOIN crawl_task t ON t.id = s.last_task_id
                WHERE s.id = :sid AND s.deleted_at IS NULL
                """
            ),
            {"sid": schedule_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="schedule not found")
    return ScheduleItem(**dict(row._mapping))


@router.put("/{schedule_id}", response_model=ScheduleItem)
async def update_schedule(
    schedule_id: int, body: ScheduleCreateRequest, session: DbSession
) -> ScheduleItem:
    """更新调度计划：重新校验规则与模板种子，并以当前时间重置 next_run_at。"""
    await _lock_schedule(session, schedule_id)
    interval_seconds, cron_expr = _resolve_rule(body)
    seed_urls = await _validate_seed_urls(body.task_config.seed_urls)
    _validate_parse_hint(body.task_config.parse_hint)
    next_run_at = _next_run_at_now(body.schedule_type, interval_seconds, cron_expr)

    task_config = body.task_config.model_dump()
    task_config["seed_urls"] = seed_urls

    await session.execute(
        text(
            """
            UPDATE crawl_schedule
            SET name = :name, schedule_type = :stype,
                interval_seconds = :interval, cron_expr = :cron,
                task_config = CAST(:cfg AS jsonb),
                next_run_at = :next, updated_at = NOW()
            WHERE id = :sid
            """
        ),
        {
            "name": body.name,
            "stype": body.schedule_type,
            "interval": interval_seconds,
            "cron": cron_expr,
            "cfg": json.dumps(task_config, ensure_ascii=False),
            "next": next_run_at,
            "sid": schedule_id,
        },
    )
    await session.commit()
    logger.info("schedule %s updated via api", schedule_id)
    return await get_schedule(schedule_id, session)


@router.post("/{schedule_id}/enable", response_model=MessageResponse)
async def enable_schedule(schedule_id: int, session: DbSession) -> MessageResponse:
    """启用调度计划：若 next_run_at 已过期则以当前时间重算（避免启用瞬间追赶触发）。"""
    row = await _lock_schedule(session, schedule_id)
    if row.enabled:
        return MessageResponse(message="schedule already enabled")

    next_run_at = row.next_run_at
    if next_run_at is None or next_run_at <= dt.datetime.now(dt.UTC):
        try:
            next_run_at = schedule_engine.compute_next_run_at(
                row.schedule_type,
                row.interval_seconds,
                row.cron_expr,
                dt.datetime.now(dt.UTC),
            )
        except Exception:
            # 非法规则（如手改 DB）：兜底 1 小时后，与调度引擎行为一致
            next_run_at = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    await session.execute(
        text(
            """
            UPDATE crawl_schedule
            SET enabled = TRUE, next_run_at = :next, updated_at = NOW()
            WHERE id = :sid
            """
        ),
        {"next": next_run_at, "sid": schedule_id},
    )
    await session.commit()
    logger.info("schedule %s enabled (next_run_at=%s)", schedule_id, next_run_at)
    return MessageResponse(message="schedule enabled")


@router.post("/{schedule_id}/disable", response_model=MessageResponse)
async def disable_schedule(schedule_id: int, session: DbSession) -> MessageResponse:
    """禁用调度计划：不再参与到期分发（不影响已产生的任务）。"""
    row = await _lock_schedule(session, schedule_id)
    if not row.enabled:
        return MessageResponse(message="schedule already disabled")
    await session.execute(
        text("UPDATE crawl_schedule SET enabled = FALSE, updated_at = NOW() WHERE id = :sid"),
        {"sid": schedule_id},
    )
    await session.commit()
    logger.info("schedule %s disabled", schedule_id)
    return MessageResponse(message="schedule disabled")


@router.post("/{schedule_id}/run", response_model=ScheduleRunResponse)
async def run_schedule_now(schedule_id: int, session: DbSession) -> ScheduleRunResponse:
    """立即触发一次计划（不推进 next_run_at；上一次任务仍活动时 409 重叠保护）。"""
    exists = (
        await session.execute(
            text("SELECT 1 FROM crawl_schedule WHERE id = :sid AND deleted_at IS NULL"),
            {"sid": schedule_id},
        )
    ).scalar()
    if not exists:
        raise HTTPException(status_code=404, detail="schedule not found")
    try:
        result = await schedule_engine.trigger_schedule_now(schedule_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="schedule not found")
    if result["status"] == "skipped":
        raise HTTPException(
            status_code=409, detail=result["reason"] or "previous task still active"
        )
    return ScheduleRunResponse(
        schedule_id=schedule_id,
        status=result["status"],
        task_id=result["task_id"],
        reason=result["reason"],
        message="task created",
    )


@router.delete("/{schedule_id}", status_code=204)
async def delete_schedule(schedule_id: int, session: DbSession) -> None:
    """软删除调度计划（同时禁用；执行历史随计划保留）。"""
    await _lock_schedule(session, schedule_id)
    await session.execute(
        text(
            """
            UPDATE crawl_schedule
            SET deleted_at = NOW(), enabled = FALSE, updated_at = NOW()
            WHERE id = :sid
            """
        ),
        {"sid": schedule_id},
    )
    await session.commit()
    logger.info("schedule %s soft-deleted", schedule_id)


@router.get("/{schedule_id}/runs", response_model=PageResponse[ScheduleRunItem])
async def list_schedule_runs(
    schedule_id: int,
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[ScheduleRunItem]:
    """分页查询执行历史（JOIN crawl_task 取任务名与状态）。"""
    total = (
        await session.execute(
            text("SELECT COUNT(*) FROM crawl_schedule_run WHERE schedule_id = :sid"),
            {"sid": schedule_id},
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                """
                SELECT r.id, r.triggered_at, r.task_id, r.status, r.error_message,
                       t.task_name, t.task_status
                FROM crawl_schedule_run r
                LEFT JOIN crawl_task t ON t.id = r.task_id
                WHERE r.schedule_id = :sid
                ORDER BY r.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {"sid": schedule_id, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[ScheduleRunItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
