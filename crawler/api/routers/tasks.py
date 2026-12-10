"""任务管理 API：列表/创建/详情/控制信号/软删除/日志流。

安全要点：
- 创建任务时对所有 seed_urls 强制 `normalize_url` + `is_safe_url_async`（SSRF 拦截）；
- 控制接口（pause/resume/cancel）通过 DB 信号字段与 CrawlDispatcher 协作，
  绝不在 Web 进程内直接操作子进程。
"""

import asyncio
import logging
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import (
    DomainStat,
    ErrorStat,
    FetchMethodStat,
    MessageResponse,
    PageResponse,
    TaskCreateRequest,
    TaskCreateResponse,
    TaskDetail,
    TaskErrorItem,
    TaskLogResponse,
    TaskSummary,
)
from crawler.core.ssrf_guard import is_safe_url_async
from crawler.core.url_normalizer import normalize_url
from crawler.models.schemas import PAGE_TYPES
from crawler.storage import repositories

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/tasks",
    tags=["tasks"],
    dependencies=[Depends(get_current_user)],
)

# 日志目录锚定项目根（与 CrawlDispatcher 子进程写入路径一致，不依赖进程 CWD）
_LOG_DIR = Path(__file__).resolve().parents[3] / "data" / "logs"
_MAX_LOG_CHUNK = 256 * 1024

# 任务列表允许的排序字段白名单（防 SQL 注入）
_ALLOWED_SORTS = {"id", "created_at", "crawled_urls"}


def _progress(row) -> float:
    """进度百分比：crawled_urls / max_pages，封顶 100。"""
    if not row.max_pages:
        return 0.0
    return round(min(100.0, row.crawled_urls * 100.0 / row.max_pages), 1)


def _to_summary(row) -> TaskSummary:
    data = dict(row._mapping)
    data["progress_percent"] = _progress(row)
    return TaskSummary(**data)


async def _lock_task(session, task_id: int):
    """行锁读取任务（控制/删除接口防并发冲突）。"""
    row = (
        await session.execute(
            text("SELECT * FROM crawl_task WHERE id = :tid FOR UPDATE"), {"tid": task_id}
        )
    ).fetchone()
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="task not found")
    return row


@router.get("", response_model=PageResponse[TaskSummary])
async def list_tasks(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None, description="按任务状态过滤"),
    keyword: str | None = Query(default=None, max_length=100, description="任务名称关键词"),
) -> PageResponse[TaskSummary]:
    """分页查询任务列表（按状态/关键词过滤）。"""
    where = ["deleted_at IS NULL"]
    params: dict = {}
    if status:
        if status not in repositories.TASK_STATUSES:
            raise HTTPException(status_code=422, detail=f"invalid status: {status}")
        where.append("task_status = :status")
        params["status"] = status
    if keyword:
        where.append("task_name ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    where_sql = " AND ".join(where)

    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM crawl_task WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, task_name, task_status, scope, max_depth, max_pages, render_mode,
                       save_raw, total_urls, crawled_urls, failed_urls, last_error,
                       created_at, started_at, completed_at
                FROM crawl_task
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[_to_summary(r) for r in rows], total=total, page=page, page_size=page_size
    )


@router.post("", response_model=TaskCreateResponse, status_code=201)
async def create_task(body: TaskCreateRequest, session: DbSession) -> TaskCreateResponse:
    """创建任务：SSRF 校验种子 -> 推导 allowed_domains -> 写入 crawl_task 与初始 crawl_url。"""
    normalized: list[str] = []
    for raw in body.seed_urls:
        raw = raw.strip()
        try:
            url = normalize_url(raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"invalid seed url: {raw}")
        if not await is_safe_url_async(url):
            raise HTTPException(status_code=400, detail=f"seed url blocked by SSRF guard: {url}")
        normalized.append(url)

    allowed_domains: list[str] = []
    for url in normalized:
        host = urlsplit(url).hostname
        if host and host.lower() not in allowed_domains:
            allowed_domains.append(host.lower())
    if not allowed_domains:
        raise HTTPException(status_code=422, detail="cannot derive allowed domains from seed urls")

    # 通用 JSON API 模式：详情 URL 模板域名必须属于种子域名（防跨域/SSRF 模板）
    json_api_config = (
        body.json_api_config.model_dump(exclude_none=True) if body.json_api_config else None
    )
    if json_api_config and json_api_config.get("detail_url_template"):
        template_host = urlsplit(json_api_config["detail_url_template"]).hostname
        if not template_host or template_host.lower() not in allowed_domains:
            raise HTTPException(
                status_code=422,
                detail=(
                    "detail_url_template host must belong to seed domains: "
                    f"{template_host or 'invalid'}"
                ),
            )

    # 解析提示校验：必须是已注册的页面类型（离线解析直通分派，非法值会落库失败）
    if body.parse_hint and body.parse_hint not in PAGE_TYPES:
        raise HTTPException(status_code=422, detail=f"invalid parse_hint: {body.parse_hint}")

    task_id = await repositories.TaskRepository.create_task(
        session,
        task_name=body.task_name,
        seed_urls=normalized,
        allowed_domains=allowed_domains,
        scope=body.scope,
        max_depth=body.max_depth,
        max_pages=body.max_pages,
        render_mode=body.render_mode,
        save_raw=body.save_raw,
        ignore_query_params=body.ignore_query_params,
        json_api_config=json_api_config,
        parse_hint=body.parse_hint,
    )
    logger.info("task %s created via api: %s", task_id, body.task_name)
    return TaskCreateResponse(
        id=task_id, task_name=body.task_name, task_status="pending", normalized_seeds=normalized
    )


@router.get("/{task_id}", response_model=TaskDetail)
async def get_task_detail(task_id: int, session: DbSession) -> TaskDetail:
    """任务详情：实时状态、配置、域名分布统计与失败错误 Top N 聚合。"""
    row = await repositories.TaskRepository.get_task(session, task_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="task not found")

    domain_rows = (
        await session.execute(
            text(
                """
                SELECT domain,
                       COUNT(*) AS total,
                       COUNT(*) FILTER (WHERE status = 'completed') AS crawled,
                       COUNT(*) FILTER (WHERE status = 'failed') AS failed
                FROM crawl_url
                WHERE task_id = :tid
                GROUP BY domain
                ORDER BY total DESC
                LIMIT 10
                """
            ),
            {"tid": task_id},
        )
    ).fetchall()
    error_rows = (
        await session.execute(
            text(
                """
                SELECT last_error AS error_message, COUNT(*) AS cnt
                FROM crawl_url
                WHERE task_id = :tid AND status = 'failed' AND last_error IS NOT NULL
                GROUP BY last_error
                ORDER BY cnt DESC
                LIMIT 10
                """
            ),
            {"tid": task_id},
        )
    ).fetchall()
    fetch_rows = (
        await session.execute(
            text(
                """
                SELECT COALESCE(fetch_method, 'unknown') AS fetch_method, COUNT(*)
                FROM crawl_page
                WHERE task_id = :tid
                GROUP BY 1
                ORDER BY 2 DESC
                """
            ),
            {"tid": task_id},
        )
    ).fetchall()

    return TaskDetail(
        **_to_summary(row).model_dump(),
        config=dict(row.config) if row.config else {},
        domain_stats=[DomainStat(**dict(r._mapping)) for r in domain_rows],
        top_errors=[
            ErrorStat(error_message=(r.error_message or "")[:500], count=r.cnt) for r in error_rows
        ],
        fetch_stats=[FetchMethodStat(**dict(r._mapping)) for r in fetch_rows],
    )


@router.get("/{task_id}/errors", response_model=PageResponse[TaskErrorItem])
async def get_task_errors(
    task_id: int,
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    stage: str | None = Query(
        default=None, description="按阶段过滤（dispatcher/crawl/parse/schedule）"
    ),
) -> PageResponse[TaskErrorItem]:
    """分页查询任务全生命周期异常事件流水（最新在前，便于异常排查）。"""
    row = await repositories.TaskRepository.get_task(session, task_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(status_code=404, detail="task not found")

    where = ["task_id = :tid"]
    params: dict = {"tid": task_id}
    if stage:
        if stage not in ("dispatcher", "crawl", "parse", "schedule"):
            raise HTTPException(status_code=422, detail=f"invalid stage: {stage}")
        where.append("stage = :stage")
        params["stage"] = stage
    where_sql = " AND ".join(where)

    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM crawl_task_error WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT id, task_id, stage, error_type, message, context, created_at
                FROM crawl_task_error
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[
            TaskErrorItem(
                **{
                    **dict(r._mapping),
                    "context": dict(r.context) if r.context else {},
                }
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/{task_id}/pause", response_model=MessageResponse)
async def pause_task(task_id: int, session: DbSession) -> MessageResponse:
    """暂停任务：向 dispatcher 发送 pause 信号（SIGTERM 优雅退出并保存 JOBDIR）。"""
    row = await _lock_task(session, task_id)
    if row.task_status == "paused":
        return MessageResponse(message="task already paused")
    if row.task_status != "running":
        raise HTTPException(
            status_code=409, detail=f"cannot pause task in status {row.task_status}"
        )
    await session.execute(
        text("UPDATE crawl_task SET control_signal = 'pause' WHERE id = :tid"), {"tid": task_id}
    )
    await session.commit()
    logger.info("task %s pause signal sent", task_id)
    return MessageResponse(message="pause signal sent")


@router.post("/{task_id}/resume", response_model=MessageResponse)
async def resume_task(task_id: int, session: DbSession) -> MessageResponse:
    """恢复任务：paused -> pending（dispatcher 自动拉起，复用 JOBDIR 断点续爬）。"""
    row = await _lock_task(session, task_id)
    if row.task_status in ("running", "pending"):
        return MessageResponse(message=f"task already in {row.task_status}")
    if row.task_status != "paused":
        raise HTTPException(
            status_code=409, detail=f"cannot resume task in status {row.task_status}"
        )
    await session.execute(
        text("UPDATE crawl_task SET task_status = 'pending' WHERE id = :tid"), {"tid": task_id}
    )
    await session.commit()
    logger.info("task %s resumed (pending)", task_id)
    return MessageResponse(message="task resumed")


@router.post("/{task_id}/cancel", response_model=MessageResponse)
async def cancel_task(task_id: int, session: DbSession) -> MessageResponse:
    """取消任务：running 发 cancel 信号；pending/paused 直接置 cancelled。"""
    row = await _lock_task(session, task_id)
    if row.task_status == "cancelled":
        return MessageResponse(message="task already cancelled")
    if row.task_status in ("completed", "failed"):
        raise HTTPException(
            status_code=409, detail=f"cannot cancel task in status {row.task_status}"
        )
    if row.task_status == "running":
        await session.execute(
            text("UPDATE crawl_task SET control_signal = 'cancel' WHERE id = :tid"),
            {"tid": task_id},
        )
    else:  # pending / paused
        await session.execute(
            text(
                """
                UPDATE crawl_task SET task_status = 'cancelled', completed_at = NOW()
                WHERE id = :tid
                """
            ),
            {"tid": task_id},
        )
    await session.commit()
    logger.info("task %s cancel signal sent", task_id)
    return MessageResponse(message="cancel signal sent")


@router.delete("/{task_id}", status_code=204)
async def delete_task(task_id: int, session: DbSession) -> None:
    """软删除任务（设置 deleted_at；禁止删除运行中任务）。"""
    row = await _lock_task(session, task_id)
    if row.task_status == "running":
        raise HTTPException(status_code=409, detail="cannot delete a running task")
    await session.execute(
        text("UPDATE crawl_task SET deleted_at = NOW() WHERE id = :tid"), {"tid": task_id}
    )
    await session.commit()
    logger.info("task %s soft-deleted", task_id)


def _read_log_chunk(path: Path, offset: int, max_bytes: int) -> tuple[str, int, bool]:
    """同步读取日志块（供 asyncio.to_thread 隔离文件 I/O）。"""
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open("rb") as f:
        f.seek(offset)
        data = f.read(max_bytes)
        next_offset = f.tell()
    eof = next_offset >= path.stat().st_size
    return data.decode("utf-8", errors="replace"), next_offset, eof


@router.get("/{task_id}/logs", response_model=TaskLogResponse)
async def get_task_logs(
    task_id: int,
    offset: int = Query(default=0, ge=0, description="字节偏移（增量拉取）"),
) -> TaskLogResponse:
    """按字节偏移读取任务运行日志（支持增量拉取，供前端日志终端轮询）。"""
    # 任务不存在则直接 404（软删除任务同样不可读日志）
    log_path = _LOG_DIR / f"task_{task_id}.log"
    try:
        content, next_offset, eof = await asyncio.to_thread(
            _read_log_chunk, log_path, offset, _MAX_LOG_CHUNK
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"log not found for task {task_id}")
    return TaskLogResponse(content=content, next_offset=next_offset, eof=eof)
