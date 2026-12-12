"""资源发现数据源台账 API：12 类渠道 CRUD、单源采集触发、作业历史与总览。

注意路由顺序：/overview、/jobs 静态路径必须先于 /{source_id} 注册。
"""

import json
import os

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.routers.resfinder.schemas import (
    ResCollectJobItem,
    ResSourceCreateRequest,
    ResSourceItem,
    ResSourceUpdateRequest,
)
from crawler.api.schemas import MessageResponse, PageResponse
from crawler.resfinder.adapters import ADAPTERS
from crawler.resfinder.collect_service import service
from crawler.resfinder.constants import ADAPTER_MANUAL, CHANNEL_TYPES

router = APIRouter(
    prefix="/api/v1/res/sources",
    tags=["resfinder-sources"],
    dependencies=[Depends(get_current_user)],
)

_SOURCE_COLUMNS = """
    id, source_code, source_name, channel_type, adapter_type, endpoint, config,
    credentials_ref, enabled, priority, collect_interval_minutes, last_collect_at,
    total_found, success_rate, fail_streak, circuit_open_until, terms_note,
    created_at, updated_at
"""


def _credentials_ready(credentials_ref: str | None) -> bool | None:
    """凭据齐备性：credentials_ref 为逗号分隔的环境变量名，全部非空才算就绪。"""
    if not credentials_ref:
        return None
    return all(os.getenv(name.strip()) for name in credentials_ref.split(",") if name.strip())


def _to_item(row: dict) -> ResSourceItem:
    return ResSourceItem(**row, credentials_ready=_credentials_ready(row.get("credentials_ref")))


# ---- 总览与作业（静态路径先注册）----


@router.get("/overview")
async def overview() -> dict:
    return await service.overview()


@router.get("/jobs", response_model=PageResponse[ResCollectJobItem])
async def jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    source_id: int | None = None,
) -> PageResponse[ResCollectJobItem]:
    data = await service.get_jobs(page, page_size, source_id)
    return PageResponse(
        items=[ResCollectJobItem(**item) for item in data["items"]],
        total=data["total"],
        page=data["page"],
        page_size=data["page_size"],
    )


# ---- 数据源 CRUD ----


@router.get("", response_model=PageResponse[ResSourceItem])
async def list_sources(
    session: DbSession,
    channel_type: str | None = Query(default=None, max_length=32),
    enabled: bool | None = None,
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[ResSourceItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if channel_type:
        where.append("channel_type = :channel_type")
        params["channel_type"] = channel_type
    if enabled is not None:
        where.append("enabled = :enabled")
        params["enabled"] = enabled
    if q:
        where.append("(source_name ILIKE :q OR source_code ILIKE :q)")
        params["q"] = f"%{q}%"
    where_sql = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM res_source WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_SOURCE_COLUMNS} FROM res_source WHERE {where_sql} "
                "ORDER BY channel_type, priority, id LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[_to_item(dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=ResSourceItem, status_code=201)
async def create_source(session: DbSession, body: ResSourceCreateRequest) -> ResSourceItem:
    if body.channel_type not in CHANNEL_TYPES:
        raise HTTPException(status_code=422, detail=f"unknown channel_type {body.channel_type}")
    if body.adapter_type != ADAPTER_MANUAL and body.adapter_type not in ADAPTERS:
        raise HTTPException(status_code=422, detail=f"unknown adapter_type {body.adapter_type}")
    existing = (
        await session.execute(
            text("SELECT id FROM res_source WHERE source_code = :code"), {"code": body.source_code}
        )
    ).fetchone()
    if existing is not None:
        raise HTTPException(status_code=409, detail="source_code already exists")
    row = (
        await session.execute(
            text(
                "INSERT INTO res_source "
                "(source_code, source_name, channel_type, adapter_type, endpoint, config, "
                " credentials_ref, enabled, priority, collect_interval_minutes, terms_note) "
                "VALUES (:code, :name, :channel, :adapter, :endpoint, CAST(:config AS jsonb), "
                " :creds, :enabled, :priority, :interval, :terms) RETURNING id"
            ),
            {
                "code": body.source_code,
                "name": body.source_name,
                "channel": body.channel_type,
                "adapter": body.adapter_type,
                "endpoint": body.endpoint,
                "config": json.dumps(body.config, ensure_ascii=False),
                "creds": body.credentials_ref,
                "enabled": body.enabled,
                "priority": body.priority,
                "interval": body.collect_interval_minutes,
                "terms": body.terms_note,
            },
        )
    ).fetchone()
    await session.commit()
    return await _get_source_item(session, dict(row._mapping)["id"])


async def _get_source_item(session: DbSession, source_id: int) -> ResSourceItem:
    row = (
        await session.execute(
            text(f"SELECT {_SOURCE_COLUMNS} FROM res_source WHERE id = :sid"), {"sid": source_id}
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="source not found")
    return _to_item(dict(row._mapping))


@router.get("/{source_id}", response_model=ResSourceItem)
async def get_source(session: DbSession, source_id: int) -> ResSourceItem:
    return await _get_source_item(session, source_id)


@router.put("/{source_id}", response_model=ResSourceItem)
async def update_source(
    session: DbSession, source_id: int, body: ResSourceUpdateRequest
) -> ResSourceItem:
    await _get_source_item(session, source_id)
    sets: list[str] = ["updated_at = NOW()"]
    params: dict = {"sid": source_id}
    for field in (
        "source_name",
        "endpoint",
        "credentials_ref",
        "enabled",
        "priority",
        "collect_interval_minutes",
        "terms_note",
    ):
        value = getattr(body, field)
        if value is not None:
            sets.append(f"{field} = :{field}")
            params[field] = value
    if body.config is not None:
        sets.append("config = CAST(:config AS jsonb)")
        params["config"] = json.dumps(body.config, ensure_ascii=False)
    await session.execute(text(f"UPDATE res_source SET {', '.join(sets)} WHERE id = :sid"), params)
    await session.commit()
    return await _get_source_item(session, source_id)


@router.delete("/{source_id}", response_model=MessageResponse)
async def delete_source(session: DbSession, source_id: int) -> MessageResponse:
    await _get_source_item(session, source_id)
    traces = (
        await session.execute(
            text("SELECT COUNT(*) FROM res_resource_source WHERE source_id = :sid"),
            {"sid": source_id},
        )
    ).scalar_one()
    if traces:
        raise HTTPException(
            status_code=409, detail="source has traced resources, disable it instead"
        )
    await session.execute(text("DELETE FROM res_source WHERE id = :sid"), {"sid": source_id})
    await session.commit()
    return MessageResponse(message="source deleted")


@router.post("/{source_id}/collect", response_model=MessageResponse)
async def collect_source(
    session: DbSession, source_id: int, background_tasks: BackgroundTasks
) -> MessageResponse:
    """触发单源采集（后台执行，作业进度见 /jobs）。"""
    item = await _get_source_item(session, source_id)
    if item.adapter_type not in ADAPTERS:
        raise HTTPException(
            status_code=422,
            detail=f"adapter {item.adapter_type} has no collector (manual-only source)",
        )
    if service.is_running:
        raise HTTPException(status_code=409, detail="collect already running")
    background_tasks.add_task(service.run_collect, "manual", [item.id])
    return MessageResponse(message=f"collect started for {item.source_code}")
