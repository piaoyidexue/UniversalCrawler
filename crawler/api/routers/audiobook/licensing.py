"""版权中心 API：合同/授权范围 CRUD、审核状态机、发布控制与播放授权诊断。"""

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from crawler.api.deps import CurrentUser, DbSession, get_current_user
from crawler.api.routers.audiobook.schemas import (
    AbContractCreateRequest,
    AbContractItem,
    AbContractUpdateRequest,
    AbReviewLogItem,
    AbReviewRequest,
    AbScopeCreateRequest,
    AbScopeItem,
    AbScopeUpdateRequest,
    AbStreamCheckResponse,
)
from crawler.api.schemas import MessageResponse, PageResponse
from crawler.audiobook.license_service import (
    AudiobookNotFoundError,
    LicenseFlowError,
    license_service,
    review_service,
)

router = APIRouter(
    prefix="/api/v1/ab",
    tags=["audiobook-licensing"],
    dependencies=[Depends(get_current_user)],
)

_CONTRACT_SELECT = """
    SELECT c.id, c.contract_no, c.licensor_id, p.name AS licensor_name,
           c.contract_file_key, c.start_date, c.end_date, c.territory, c.status, c.created_at
    FROM ab_license_contract c
    LEFT JOIN ab_publisher p ON p.id = c.licensor_id
"""


# ---- 合同 ----


@router.get("/contracts", response_model=PageResponse[AbContractItem])
async def list_contracts(
    session: DbSession,
    status: str | None = Query(default=None, max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbContractItem]:
    where = "WHERE c.status = :status" if status else ""
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if status:
        params["status"] = status
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM ab_license_contract c {where}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(f"{_CONTRACT_SELECT} {where} ORDER BY c.id DESC LIMIT :limit OFFSET :offset"),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[AbContractItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/contracts", response_model=AbContractItem, status_code=201)
async def create_contract(session: DbSession, body: AbContractCreateRequest) -> AbContractItem:
    licensor = (
        await session.execute(
            text("SELECT id FROM ab_publisher WHERE id = :pid"), {"pid": body.licensor_id}
        )
    ).fetchone()
    if licensor is None:
        raise HTTPException(status_code=422, detail="licensor (publisher) not found")
    if body.end_date is not None and body.end_date < body.start_date:
        raise HTTPException(status_code=422, detail="end_date before start_date")
    existing = (
        await session.execute(
            text("SELECT id FROM ab_license_contract WHERE contract_no = :no"),
            {"no": body.contract_no},
        )
    ).fetchone()
    if existing is not None:
        raise HTTPException(status_code=409, detail="contract_no already exists")
    row = (
        await session.execute(
            text(
                "INSERT INTO ab_license_contract "
                "(contract_no, licensor_id, contract_file_key, start_date, end_date, "
                " territory, status) "
                "VALUES (:no, :lid, :file_key, :start, :end, CAST(:territory AS jsonb), :status) "
                "RETURNING id"
            ),
            {
                "no": body.contract_no,
                "lid": body.licensor_id,
                "file_key": body.contract_file_key,
                "start": body.start_date,
                "end": body.end_date,
                "territory": json.dumps(body.territory),
                "status": body.status,
            },
        )
    ).fetchone()
    await session.commit()
    return await _get_contract(session, dict(row._mapping)["id"])


async def _get_contract(session: DbSession, contract_id: int) -> AbContractItem:
    row = (
        await session.execute(text(f"{_CONTRACT_SELECT} WHERE c.id = :cid"), {"cid": contract_id})
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="contract not found")
    return AbContractItem(**dict(row._mapping))


@router.get("/contracts/{contract_id}", response_model=AbContractItem)
async def get_contract(session: DbSession, contract_id: int) -> AbContractItem:
    return await _get_contract(session, contract_id)


@router.put("/contracts/{contract_id}", response_model=AbContractItem)
async def update_contract(
    session: DbSession, contract_id: int, body: AbContractUpdateRequest
) -> AbContractItem:
    await _get_contract(session, contract_id)
    sets: list[str] = []
    params: dict = {"cid": contract_id}
    if body.end_date is not None:
        sets.append("end_date = :end_date")
        params["end_date"] = body.end_date
    if body.territory is not None:
        sets.append("territory = CAST(:territory AS jsonb)")
        params["territory"] = json.dumps(body.territory)
    if body.contract_file_key is not None:
        sets.append("contract_file_key = :file_key")
        params["file_key"] = body.contract_file_key
    if body.status is not None:
        sets.append("status = :status")
        params["status"] = body.status
    if sets:
        await session.execute(
            text(f"UPDATE ab_license_contract SET {', '.join(sets)} WHERE id = :cid"), params
        )
        await session.commit()
    return await _get_contract(session, contract_id)


# ---- 授权范围 ----

_SCOPE_COLUMNS = """
    id, contract_id, audiobook_id, right_type, allowed_actions, territory,
    commercial_allowed, sublicensing_allowed, effective_from, effective_until, status
"""


@router.get("/contracts/{contract_id}/scopes", response_model=list[AbScopeItem])
async def list_scopes(session: DbSession, contract_id: int) -> list[AbScopeItem]:
    await _get_contract(session, contract_id)
    rows = (
        await session.execute(
            text(
                f"SELECT {_SCOPE_COLUMNS} FROM ab_license_scope "
                "WHERE contract_id = :cid ORDER BY id"
            ),
            {"cid": contract_id},
        )
    ).fetchall()
    return [AbScopeItem(**dict(r._mapping)) for r in rows]


@router.post("/contracts/{contract_id}/scopes", response_model=AbScopeItem, status_code=201)
async def create_scope(
    session: DbSession, contract_id: int, body: AbScopeCreateRequest
) -> AbScopeItem:
    await _get_contract(session, contract_id)
    if body.audiobook_id is not None:
        ab = (
            await session.execute(
                text("SELECT id FROM ab_audiobook WHERE id = :aid"), {"aid": body.audiobook_id}
            )
        ).fetchone()
        if ab is None:
            raise HTTPException(status_code=422, detail="audiobook not found")
    if body.effective_until is not None and body.effective_until < body.effective_from:
        raise HTTPException(status_code=422, detail="effective_until before effective_from")
    row = (
        await session.execute(
            text(
                "INSERT INTO ab_license_scope "
                "(contract_id, audiobook_id, right_type, allowed_actions, territory, "
                " commercial_allowed, sublicensing_allowed, effective_from, effective_until) "
                "VALUES (:cid, :aid, :right_type, CAST(:actions AS jsonb), "
                " CAST(:territory AS jsonb), :commercial, :sublicensing, :eff_from, :eff_until) "
                "RETURNING id"
            ),
            {
                "cid": contract_id,
                "aid": body.audiobook_id,
                "right_type": body.right_type,
                "actions": json.dumps(body.allowed_actions),
                "territory": json.dumps(body.territory),
                "commercial": body.commercial_allowed,
                "sublicensing": body.sublicensing_allowed,
                "eff_from": body.effective_from,
                "eff_until": body.effective_until,
            },
        )
    ).fetchone()
    await session.commit()
    return await _get_scope(session, dict(row._mapping)["id"])


async def _get_scope(session: DbSession, scope_id: int) -> AbScopeItem:
    row = (
        await session.execute(
            text(f"SELECT {_SCOPE_COLUMNS} FROM ab_license_scope WHERE id = :sid"),
            {"sid": scope_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="scope not found")
    return AbScopeItem(**dict(row._mapping))


@router.put("/scopes/{scope_id}", response_model=AbScopeItem)
async def update_scope(
    session: DbSession, scope_id: int, body: AbScopeUpdateRequest
) -> AbScopeItem:
    await _get_scope(session, scope_id)
    sets: list[str] = []
    params: dict = {"sid": scope_id}
    for field in (
        "audiobook_id",
        "right_type",
        "commercial_allowed",
        "sublicensing_allowed",
        "effective_from",
        "effective_until",
        "status",
    ):
        value = getattr(body, field)
        if value is not None:
            sets.append(f"{field} = :{field}")
            params[field] = value
    if body.allowed_actions is not None:
        sets.append("allowed_actions = CAST(:allowed_actions AS jsonb)")
        params["allowed_actions"] = json.dumps(body.allowed_actions)
    if body.territory is not None:
        sets.append("territory = CAST(:territory AS jsonb)")
        params["territory"] = json.dumps(body.territory)
    if sets:
        await session.execute(
            text(f"UPDATE ab_license_scope SET {', '.join(sets)} WHERE id = :sid"), params
        )
        await session.commit()
    return await _get_scope(session, scope_id)


@router.delete("/scopes/{scope_id}", response_model=MessageResponse)
async def revoke_scope(session: DbSession, scope_id: int) -> MessageResponse:
    """撤销授权（软删除：status=revoked，保留审计链）。"""
    await _get_scope(session, scope_id)
    await session.execute(
        text("UPDATE ab_license_scope SET status = 'revoked' WHERE id = :sid"), {"sid": scope_id}
    )
    await session.commit()
    return MessageResponse(message="scope revoked")


# ---- 审核状态机与发布控制 ----


@router.post("/audiobooks/{audiobook_id}/submit-review", response_model=MessageResponse)
async def submit_review(
    session: DbSession, audiobook_id: int, user: CurrentUser
) -> MessageResponse:
    try:
        result = await review_service.submit_review(session, audiobook_id, operator=user)
        await session.commit()
    except AudiobookNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except LicenseFlowError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return MessageResponse(message=f"copyright_status -> {result['copyright_status']}")


@router.post("/audiobooks/{audiobook_id}/review", response_model=MessageResponse)
async def review(
    session: DbSession, audiobook_id: int, body: AbReviewRequest, user: CurrentUser
) -> MessageResponse:
    try:
        result = await review_service.review(
            session,
            audiobook_id,
            decision=body.decision,
            level=body.level,
            contract_id=body.contract_id,
            reason=body.reason,
            operator=user,
        )
        await session.commit()
    except AudiobookNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except LicenseFlowError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return MessageResponse(message=f"copyright_status -> {result['copyright_status']}")


@router.post("/audiobooks/{audiobook_id}/publish", response_model=MessageResponse)
async def publish(session: DbSession, audiobook_id: int, user: CurrentUser) -> MessageResponse:
    try:
        await review_service.publish(session, audiobook_id, operator=user)
        await session.commit()
    except AudiobookNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except LicenseFlowError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return MessageResponse(message="published")


@router.post("/audiobooks/{audiobook_id}/unpublish", response_model=MessageResponse)
async def unpublish(session: DbSession, audiobook_id: int, user: CurrentUser) -> MessageResponse:
    try:
        await review_service.unpublish(session, audiobook_id, operator=user)
        await session.commit()
    except AudiobookNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return MessageResponse(message="unpublished")


@router.get("/audiobooks/{audiobook_id}/stream-check", response_model=AbStreamCheckResponse)
async def stream_check(
    session: DbSession,
    audiobook_id: int,
    region: str = Query(default="CN", max_length=16),
    member_allowed: bool = Query(
        default=False, description="会员权益钩子：首批无会员模块，诊断可显式置 true"
    ),
) -> AbStreamCheckResponse:
    decision = await license_service.can_stream(
        session, audiobook_id, region=region, member_allowed=member_allowed
    )
    return AbStreamCheckResponse(allowed=decision.allowed, reasons=decision.reasons)


@router.get("/audiobooks/{audiobook_id}/review-logs", response_model=PageResponse[AbReviewLogItem])
async def review_logs(
    session: DbSession,
    audiobook_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbReviewLogItem]:
    params: dict = {
        "aid": audiobook_id,
        "limit": page_size,
        "offset": (page - 1) * page_size,
    }
    total = (
        await session.execute(
            text("SELECT COUNT(*) FROM ab_review_log WHERE audiobook_id = :aid"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                "SELECT id, audiobook_id, action, from_status, to_status, operator, "
                "reason, context, created_at FROM ab_review_log "
                "WHERE audiobook_id = :aid ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[AbReviewLogItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
