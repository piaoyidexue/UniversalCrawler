"""下架审核 API：pending 队列 + accept（写 blocklist + blocked）/ reject。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from crawler.api.deps import DbSession, get_current_user
from crawler.api.routers.resfinder.schemas import ResTakedownHandleRequest, ResTakedownItem
from crawler.api.schemas import MessageResponse, PageResponse
from crawler.resfinder import linkparse
from crawler.resfinder.constants import TAKEDOWN_ACCEPTED, TAKEDOWN_PENDING, TAKEDOWN_REJECTED
from crawler.resfinder.models import ResBlocklist

router = APIRouter(
    prefix="/api/v1/res/takedowns",
    tags=["resfinder-takedowns"],
    dependencies=[Depends(get_current_user)],
)

_TAKEDOWN_COLUMNS = """
    id, url, resource_id, reason, contact, status, handler_note, handled_at, created_at
"""


@router.get("", response_model=PageResponse[ResTakedownItem])
async def list_takedowns(
    session: DbSession,
    status: str | None = Query(default=None, max_length=16),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[ResTakedownItem]:
    where = "WHERE status = :status" if status else ""
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if status:
        params["status"] = status
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM res_takedown {where}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_TAKEDOWN_COLUMNS} FROM res_takedown {where} "
                "ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[ResTakedownItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def _get_pending(session: DbSession, takedown_id: int) -> dict:
    row = (
        await session.execute(
            text(f"SELECT {_TAKEDOWN_COLUMNS} FROM res_takedown WHERE id = :tid"),
            {"tid": takedown_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="takedown not found")
    item = dict(row._mapping)
    if item["status"] != TAKEDOWN_PENDING:
        raise HTTPException(status_code=409, detail=f"takedown already {item['status']}")
    return item


@router.post("/{takedown_id}/accept", response_model=MessageResponse)
async def accept_takedown(
    session: DbSession, takedown_id: int, body: ResTakedownHandleRequest
) -> MessageResponse:
    """接受下架：资源 blocked + blocklist 防复活（避风港要件）。"""
    if not body.handler_note or not body.handler_note.strip():
        raise HTTPException(status_code=422, detail="handler_note is required for accept")
    item = await _get_pending(session, takedown_id)
    fp = linkparse.fingerprint_for_url(item["url"])
    # 关联资源（提交时未命中索引的，审核时再尝试一次）
    resource = (
        await session.execute(
            text("SELECT id FROM res_resource WHERE fingerprint = :fp"), {"fp": fp}
        )
    ).fetchone()
    resource_id = item["resource_id"] or (resource[0] if resource is not None else None)
    if resource_id is not None:
        await session.execute(
            text("UPDATE res_resource SET blocked = TRUE, updated_at = now() WHERE id = :rid"),
            {"rid": resource_id},
        )
    stmt = pg_insert(ResBlocklist).values(fingerprint=fp, reason=item["reason"])
    stmt = stmt.on_conflict_do_update(
        index_elements=["fingerprint"], set_={"reason": stmt.excluded.reason}
    )
    await session.execute(stmt)
    await session.execute(
        text(
            "UPDATE res_takedown SET status = :status, handler_note = :note, "
            "handled_at = now(), resource_id = :rid WHERE id = :tid"
        ),
        {
            "status": TAKEDOWN_ACCEPTED,
            "note": body.handler_note.strip(),
            "rid": resource_id,
            "tid": takedown_id,
        },
    )
    await session.commit()
    return MessageResponse(message="takedown accepted, resource blocked")


@router.post("/{takedown_id}/reject", response_model=MessageResponse)
async def reject_takedown(
    session: DbSession, takedown_id: int, body: ResTakedownHandleRequest
) -> MessageResponse:
    await _get_pending(session, takedown_id)
    await session.execute(
        text(
            "UPDATE res_takedown SET status = :status, handler_note = :note, "
            "handled_at = now() WHERE id = :tid"
        ),
        {
            "status": TAKEDOWN_REJECTED,
            "note": (body.handler_note or "").strip() or None,
            "tid": takedown_id,
        },
    )
    await session.commit()
    return MessageResponse(message="takedown rejected")
