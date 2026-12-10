"""有声书数据源注册中心 API：50 源台账 CRUD、单源采集触发、同步作业与配置。

注意路由顺序：/sync/* 静态路径必须先于 /{source_id} 注册。
"""

import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.routers.audiobook.schemas import (
    AbSourceCreateRequest,
    AbSourceItem,
    AbSourceUpdateRequest,
    AbSyncConfigRequest,
    AbSyncJobItem,
)
from crawler.api.schemas import MessageResponse, PageResponse
from crawler.audiobook.sources import ADAPTERS
from crawler.audiobook.sync_service import service

router = APIRouter(
    prefix="/api/v1/ab/sources",
    tags=["audiobook-sources"],
    dependencies=[Depends(get_current_user)],
)

_SOURCE_COLUMNS = """
    id, source_code, source_name, source_domain, source_type, adapter_type,
    api_endpoint, terms_url, collection_policy, crawl_interval, enabled,
    last_crawl_at, created_at, updated_at
"""


# ---- 同步作业与配置（静态路径先注册）----


@router.get("/sync/overview")
async def sync_overview() -> dict:
    return await service.overview()


@router.get("/sync/jobs", response_model=PageResponse[AbSyncJobItem])
async def sync_jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbSyncJobItem]:
    data = await service.get_sync_jobs(page, page_size)
    return PageResponse(
        items=[AbSyncJobItem(**item) for item in data["items"]],
        total=data["total"],
        page=data["page"],
        page_size=data["page_size"],
    )


@router.put("/sync/config", response_model=MessageResponse)
async def update_sync_config(session: DbSession, body: AbSyncConfigRequest) -> MessageResponse:
    await session.execute(
        text(
            "UPDATE ab_sync_config SET enabled = :enabled, interval_hours = :hours, "
            "updated_at = NOW() WHERE id = 1"
        ),
        {"enabled": body.enabled, "hours": body.interval_hours},
    )
    await session.commit()
    return MessageResponse(message="sync config updated")


# ---- 数据源 CRUD ----


@router.get("", response_model=PageResponse[AbSourceItem])
async def list_sources(
    session: DbSession,
    source_type: str | None = Query(default=None, max_length=8),
    enabled: bool | None = None,
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbSourceItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if source_type:
        where.append("source_type = :source_type")
        params["source_type"] = source_type
    if enabled is not None:
        where.append("enabled = :enabled")
        params["enabled"] = enabled
    if q:
        where.append("(source_name ILIKE :q OR source_code ILIKE :q)")
        params["q"] = f"%{q}%"
    where_sql = " AND ".join(where)
    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM ab_resource_source WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_SOURCE_COLUMNS} FROM ab_resource_source WHERE {where_sql} "
                "ORDER BY id LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[AbSourceItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=AbSourceItem, status_code=201)
async def create_source(session: DbSession, body: AbSourceCreateRequest) -> AbSourceItem:
    existing = (
        await session.execute(
            text("SELECT id FROM ab_resource_source WHERE source_code = :code"),
            {"code": body.source_code},
        )
    ).fetchone()
    if existing is not None:
        raise HTTPException(status_code=409, detail="source_code already exists")
    row = (
        await session.execute(
            text(
                "INSERT INTO ab_resource_source "
                "(source_code, source_name, source_domain, source_type, adapter_type, "
                " api_endpoint, terms_url, collection_policy, crawl_interval, enabled) "
                "VALUES (:code, :name, :domain, :stype, :adapter, :api, :terms, "
                " CAST(:policy AS jsonb), :interval, :enabled) RETURNING id"
            ),
            {
                "code": body.source_code,
                "name": body.source_name,
                "domain": body.source_domain,
                "stype": body.source_type,
                "adapter": body.adapter_type,
                "api": body.api_endpoint,
                "terms": body.terms_url,
                "policy": json.dumps(body.collection_policy, ensure_ascii=False),
                "interval": body.crawl_interval,
                "enabled": body.enabled,
            },
        )
    ).fetchone()
    await session.commit()
    return await _get_source_item(session, dict(row._mapping)["id"])


async def _get_source_item(session: DbSession, source_id: int) -> AbSourceItem:
    row = (
        await session.execute(
            text(f"SELECT {_SOURCE_COLUMNS} FROM ab_resource_source WHERE id = :sid"),
            {"sid": source_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="source not found")
    return AbSourceItem(**dict(row._mapping))


@router.get("/{source_id}", response_model=AbSourceItem)
async def get_source(session: DbSession, source_id: int) -> AbSourceItem:
    return await _get_source_item(session, source_id)


@router.put("/{source_id}", response_model=AbSourceItem)
async def update_source(
    session: DbSession, source_id: int, body: AbSourceUpdateRequest
) -> AbSourceItem:
    await _get_source_item(session, source_id)
    sets: list[str] = ["updated_at = NOW()"]
    params: dict = {"sid": source_id}
    for field in (
        "source_name",
        "source_domain",
        "api_endpoint",
        "terms_url",
        "crawl_interval",
        "enabled",
    ):
        value = getattr(body, field)
        if value is not None:
            sets.append(f"{field} = :{field}")
            params[field] = value
    if body.collection_policy is not None:
        sets.append("collection_policy = CAST(:policy AS jsonb)")
        params["policy"] = json.dumps(body.collection_policy, ensure_ascii=False)
    await session.execute(
        text(f"UPDATE ab_resource_source SET {', '.join(sets)} WHERE id = :sid"), params
    )
    await session.commit()
    return await _get_source_item(session, source_id)


@router.delete("/{source_id}", response_model=MessageResponse)
async def delete_source(session: DbSession, source_id: int) -> MessageResponse:
    await _get_source_item(session, source_id)
    items = (
        await session.execute(
            text("SELECT COUNT(*) FROM ab_resource_source_item WHERE source_id = :sid"),
            {"sid": source_id},
        )
    ).scalar_one()
    if items:
        raise HTTPException(
            status_code=409, detail="source has collected items, disable it instead"
        )
    await session.execute(
        text("DELETE FROM ab_resource_source WHERE id = :sid"), {"sid": source_id}
    )
    await session.commit()
    return MessageResponse(message="source deleted")


@router.post("/{source_id}/collect", response_model=MessageResponse)
async def collect_source(
    session: DbSession, source_id: int, background_tasks: BackgroundTasks
) -> MessageResponse:
    """触发单源采集（后台执行，作业进度见 /sync/jobs）。"""
    item = await _get_source_item(session, source_id)
    if item.adapter_type not in ADAPTERS:
        raise HTTPException(
            status_code=422,
            detail=f"adapter {item.adapter_type} has no collector (cooperation-only source)",
        )
    if service.is_running:
        raise HTTPException(status_code=409, detail="sync already running")
    background_tasks.add_task(service.run_sync, "manual", [item.source_code])
    return MessageResponse(message=f"collect started for {item.source_code}")
