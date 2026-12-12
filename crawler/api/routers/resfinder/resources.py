"""资源索引管理 API：列表/详情（含溯源）/封锁/解封/探活触发。

注意路由顺序：/alive-check 静态路径必须先于 /{resource_id} 注册。
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from crawler.api.deps import DbSession, get_current_user
from crawler.api.routers.resfinder.schemas import (
    ResBlockRequest,
    ResResourceDetail,
    ResResourceItem,
    ResTraceItem,
)
from crawler.api.schemas import MessageResponse, PageResponse
from crawler.resfinder.collect_service import service
from crawler.resfinder.models import ResBlocklist

router = APIRouter(
    prefix="/api/v1/res/resources",
    tags=["resfinder-resources"],
    dependencies=[Depends(get_current_user)],
)

_RESOURCE_COLUMNS = """
    id, title, platform, share_url, access_code, category, quality_score,
    alive_status, last_checked_at, publish_time, first_seen_at, last_seen_at,
    source_count, blocked
"""


@router.post("/alive-check", response_model=MessageResponse)
async def alive_check(background_tasks: BackgroundTasks) -> MessageResponse:
    """触发一批探活（后台执行，最旧未检优先）。"""
    background_tasks.add_task(service.alive_check)
    return MessageResponse(message="alive check started")


@router.get("", response_model=PageResponse[ResResourceItem])
async def list_resources(
    session: DbSession,
    platform: str | None = Query(default=None, max_length=16),
    category: str | None = Query(default=None, max_length=16),
    alive: str | None = Query(default=None, max_length=16),
    blocked: bool | None = None,
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[ResResourceItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if platform:
        where.append("platform = :platform")
        params["platform"] = platform
    if category:
        where.append("category = :category")
        params["category"] = category
    if alive:
        where.append("alive_status = :alive")
        params["alive"] = alive
    if blocked is not None:
        where.append("blocked = :blocked")
        params["blocked"] = blocked
    if q:
        where.append("title ILIKE :q")
        params["q"] = f"%{q}%"
    where_sql = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM res_resource WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_RESOURCE_COLUMNS} FROM res_resource WHERE {where_sql} "
                "ORDER BY last_seen_at DESC, id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[ResResourceItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def _get_resource_row(session: DbSession, resource_id: int) -> dict:
    row = (
        await session.execute(
            text(
                f"SELECT {_RESOURCE_COLUMNS}, fingerprint, extra FROM res_resource WHERE id = :rid"
            ),
            {"rid": resource_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="resource not found")
    return dict(row._mapping)


@router.get("/{resource_id}", response_model=ResResourceDetail)
async def get_resource(session: DbSession, resource_id: int) -> ResResourceDetail:
    row = await _get_resource_row(session, resource_id)
    traces = (
        await session.execute(
            text(
                "SELECT rs.source_id, s.source_code, s.source_name, s.channel_type, "
                "rs.raw_ref, rs.found_at FROM res_resource_source rs "
                "JOIN res_source s ON s.id = rs.source_id "
                "WHERE rs.resource_id = :rid ORDER BY rs.found_at"
            ),
            {"rid": resource_id},
        )
    ).fetchall()
    return ResResourceDetail(**row, traces=[ResTraceItem(**dict(t._mapping)) for t in traces])


@router.post("/{resource_id}/block", response_model=MessageResponse)
async def block_resource(
    session: DbSession, resource_id: int, body: ResBlockRequest
) -> MessageResponse:
    """封锁资源：blocked=TRUE + 写入 blocklist（采集入口前置拦截防复活）。"""
    row = await _get_resource_row(session, resource_id)
    await session.execute(
        text("UPDATE res_resource SET blocked = TRUE, updated_at = now() WHERE id = :rid"),
        {"rid": resource_id},
    )
    stmt = pg_insert(ResBlocklist).values(fingerprint=row["fingerprint"], reason=body.reason)
    stmt = stmt.on_conflict_do_update(
        index_elements=["fingerprint"], set_={"reason": stmt.excluded.reason}
    )
    await session.execute(stmt)
    await session.commit()
    return MessageResponse(message="resource blocked")


@router.post("/{resource_id}/unblock", response_model=MessageResponse)
async def unblock_resource(session: DbSession, resource_id: int) -> MessageResponse:
    """解封资源：blocked=FALSE + 移除 blocklist 对应指纹。"""
    row = await _get_resource_row(session, resource_id)
    await session.execute(
        text("UPDATE res_resource SET blocked = FALSE, updated_at = now() WHERE id = :rid"),
        {"rid": resource_id},
    )
    await session.execute(
        text("DELETE FROM res_blocklist WHERE fingerprint = :fp"), {"fp": row["fingerprint"]}
    )
    await session.commit()
    return MessageResponse(message="resource unblocked")
