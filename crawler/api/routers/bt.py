"""BT 资源发现 API：资源检索/详情、magnet 提交、元数据任务、数据源与采集管理。

注意路由顺序：静态路径（/resources、/tasks、/sources、/collect、/jobs、/config、/stats）
必须先于 /{id} 类参数路径注册。
"""

import datetime as dt
import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import bindparam, text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import MessageResponse, PageResponse
from crawler.bt.adapters import ADAPTERS
from crawler.bt.collect_service import (
    enqueue_metadata_task,
    register_magnet,
    service,
)
from crawler.bt.constants import (
    ADAPTER_MANUAL,
    CATEGORIES,
    MAX_MAGNET_LEN,
    METADATA_STATUSES,
)
from crawler.bt.magnet import MagnetError
from crawler.bt.normalize import sanitize_nul

router = APIRouter(
    prefix="/api/v1/bt",
    tags=["bt"],
    dependencies=[Depends(get_current_user)],
)


# ---- Schemas ----


class BtResourceItem(BaseModel):
    id: int
    info_hash_v1: str | None
    info_hash_v2: str | None
    name: str
    total_size: int | None
    file_count: int
    metadata_status: str
    alive_status: str
    category: str
    last_seeders: int | None
    last_leechers: int | None
    source_count: int
    blocked: bool
    first_seen_at: dt.datetime
    last_seen_at: dt.datetime


class BtFileItem(BaseModel):
    file_index: int
    file_path: str
    file_size: int


class BtSourceRefItem(BaseModel):
    source_id: int | None
    source_code: str | None
    magnet_uri: str
    raw_ref: str
    discovered_at: dt.datetime


class BtObservationItem(BaseModel):
    seeders: int | None
    leechers: int | None
    peer_count: int | None
    observer: str
    checked_at: dt.datetime


class BtResourceDetail(BtResourceItem):
    piece_length: int | None
    extra: dict
    files: list[BtFileItem]
    sources: list[BtSourceRefItem]
    observations: list[BtObservationItem]


class BtSubmitRequest(BaseModel):
    magnet_uri: str = Field(min_length=10, max_length=MAX_MAGNET_LEN)
    title_hint: str | None = Field(default=None, max_length=500)


class BtSubmitResponse(BaseModel):
    resource_id: int
    created: bool
    message: str


class BtBlockRequest(BaseModel):
    blocked: bool
    reason: str | None = Field(default=None, max_length=1000)


class BtCategoryRequest(BaseModel):
    category: str = Field(max_length=16)


class BtBulkCategoryRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    category: str = Field(max_length=16)


class BtTaskItem(BaseModel):
    id: int
    resource_id: int
    resource_name: str | None
    status: str
    retry_count: int
    last_error: str | None
    started_at: dt.datetime | None
    completed_at: dt.datetime | None
    created_at: dt.datetime


class BtSourceItem(BaseModel):
    id: int
    source_code: str
    source_name: str
    channel_type: str
    adapter_type: str
    endpoint: str | None
    config: dict
    enabled: bool
    priority: int
    collect_interval_minutes: int
    last_collect_at: dt.datetime | None
    total_found: int
    fail_streak: int
    circuit_open_until: dt.datetime | None
    terms_note: str | None


class BtSourceCreateRequest(BaseModel):
    source_code: str = Field(min_length=1, max_length=64)
    source_name: str = Field(min_length=1, max_length=255)
    channel_type: str = Field(default="rss", max_length=32)
    adapter_type: str = Field(default="rss", max_length=32)
    endpoint: str | None = None
    config: dict = Field(default_factory=dict)
    enabled: bool = False
    priority: int = Field(default=5, ge=1, le=10)
    collect_interval_minutes: int = Field(default=1440, ge=10)
    terms_note: str | None = None


class BtSourceUpdateRequest(BaseModel):
    source_name: str | None = Field(default=None, max_length=255)
    endpoint: str | None = None
    config: dict | None = None
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=10)
    collect_interval_minutes: int | None = Field(default=None, ge=10)
    terms_note: str | None = None


class BtJobItem(BaseModel):
    id: int
    trigger: str
    status: str
    found_count: int
    new_count: int
    skipped_count: int
    blocked_count: int
    started_at: dt.datetime
    finished_at: dt.datetime | None
    error_message: str | None


class BtConfigRequest(BaseModel):
    collect_enabled: bool
    collect_interval_hours: int = Field(ge=1, le=720)
    metadata_timeout_seconds: int = Field(ge=10, le=600)
    max_concurrent_tasks: int = Field(ge=1, le=32)


_RESOURCE_COLUMNS = """
    id, info_hash_v1, info_hash_v2, name, total_size, file_count, metadata_status,
    alive_status, category, last_seeders, last_leechers, source_count, blocked,
    first_seen_at, last_seen_at
"""


# ---- 资源检索与详情 ----


@router.get("/resources", response_model=PageResponse[BtResourceItem])
async def list_resources(
    session: DbSession,
    q: str | None = Query(default=None, max_length=200),
    category: str | None = Query(default=None, max_length=16),
    metadata_status: str | None = Query(default=None, max_length=16),
    alive_status: str | None = Query(default=None, max_length=16),
    blocked: bool | None = None,
    sort: str = Query(default="seen", pattern="^(seen|size|seeders)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[BtResourceItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if q:
        where.append("name_norm ILIKE :q")
        params["q"] = f"%{q.lower()}%"
    if category:
        where.append("category = :category")
        params["category"] = category
    if metadata_status:
        if metadata_status not in METADATA_STATUSES:
            raise HTTPException(status_code=422, detail="invalid metadata_status")
        where.append("metadata_status = :meta")
        params["meta"] = metadata_status
    if alive_status:
        where.append("alive_status = :alive")
        params["alive"] = alive_status
    if blocked is not None:
        where.append("blocked = :blocked")
        params["blocked"] = blocked
    order = {
        "seen": "last_seen_at DESC, id DESC",
        "size": "total_size DESC NULLS LAST, id DESC",
        "seeders": "last_seeders DESC NULLS LAST, id DESC",
    }[sort]
    where_sql = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM bt_resource WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_RESOURCE_COLUMNS} FROM bt_resource WHERE {where_sql} "
                f"ORDER BY {order} LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[BtResourceItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/resources/{resource_id}", response_model=BtResourceDetail)
async def get_resource(session: DbSession, resource_id: int) -> BtResourceDetail:
    row = (
        await session.execute(
            text(
                f"SELECT {_RESOURCE_COLUMNS}, piece_length, extra FROM bt_resource WHERE id = :rid"
            ),
            {"rid": resource_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="resource not found")
    files = (
        await session.execute(
            text(
                "SELECT file_index, file_path, file_size FROM bt_resource_file "
                "WHERE resource_id = :rid ORDER BY file_index LIMIT 2000"
            ),
            {"rid": resource_id},
        )
    ).fetchall()
    sources = (
        await session.execute(
            text(
                "SELECT rs.source_id, s.source_code, rs.magnet_uri, rs.raw_ref, rs.discovered_at "
                "FROM bt_resource_source rs LEFT JOIN bt_source s ON s.id = rs.source_id "
                "WHERE rs.resource_id = :rid ORDER BY rs.discovered_at LIMIT 100"
            ),
            {"rid": resource_id},
        )
    ).fetchall()
    observations = (
        await session.execute(
            text(
                "SELECT seeders, leechers, peer_count, observer, checked_at "
                "FROM bt_resource_observation WHERE resource_id = :rid "
                "ORDER BY checked_at DESC LIMIT 50"
            ),
            {"rid": resource_id},
        )
    ).fetchall()
    return BtResourceDetail(
        **dict(row._mapping),
        files=[BtFileItem(**dict(r._mapping)) for r in files],
        sources=[BtSourceRefItem(**dict(r._mapping)) for r in sources],
        observations=[BtObservationItem(**dict(r._mapping)) for r in observations],
    )


@router.post("/resources", response_model=BtSubmitResponse, status_code=201)
async def submit_magnet(session: DbSession, body: BtSubmitRequest) -> BtSubmitResponse:
    """手工提交 magnet：解析 -> 去重登记 -> 元数据任务入队（Worker 异步获取）。"""
    try:
        resource_id, created = await register_magnet(
            session,
            body.magnet_uri,
            raw_ref="manual",
            title_hint=body.title_hint,
        )
    except MagnetError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await session.commit()
    return BtSubmitResponse(
        resource_id=resource_id,
        created=created,
        message="resource registered" if created else "resource already indexed",
    )


@router.post("/resources/{resource_id}/refresh-metadata", response_model=MessageResponse)
async def refresh_metadata(session: DbSession, resource_id: int) -> MessageResponse:
    row = (
        await session.execute(
            text(
                "SELECT blocked, magnet_uri FROM bt_resource r "
                "LEFT JOIN LATERAL (SELECT magnet_uri FROM bt_resource_source "
                "WHERE resource_id = r.id ORDER BY id LIMIT 1) ms ON TRUE "
                "WHERE r.id = :rid"
            ),
            {"rid": resource_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="resource not found")
    if row.blocked:
        raise HTTPException(status_code=409, detail="resource blocked")
    if not row.magnet_uri:
        raise HTTPException(status_code=409, detail="no magnet on record")
    enqueued = await enqueue_metadata_task(session, resource_id, row.magnet_uri)
    await session.execute(
        text(
            "UPDATE bt_resource SET metadata_status = 'pending', updated_at = NOW() "
            "WHERE id = :rid AND metadata_status <> 'ready'"
        ),
        {"rid": resource_id},
    )
    await session.commit()
    return MessageResponse(
        message="metadata task enqueued" if enqueued else "active task already exists"
    )


@router.put("/resources/{resource_id}/block", response_model=MessageResponse)
async def block_resource(
    session: DbSession, resource_id: int, body: BtBlockRequest
) -> MessageResponse:
    """合规封锁/解封：blocked 资源 Worker 与采集链路全拦截。"""
    row = (
        await session.execute(
            text("SELECT id FROM bt_resource WHERE id = :rid"), {"rid": resource_id}
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="resource not found")
    await session.execute(
        text(
            "UPDATE bt_resource SET blocked = :blocked, "
            "extra = extra || CAST(:patch AS jsonb), updated_at = NOW() WHERE id = :rid"
        ),
        {
            "blocked": body.blocked,
            "patch": json.dumps(
                sanitize_nul({"block_reason": body.reason or ""}), ensure_ascii=False
            ),
            "rid": resource_id,
        },
    )
    if body.blocked:
        # 在途任务立即终止（Worker 领取时也会二次校验）
        await session.execute(
            text(
                "UPDATE bt_metadata_task SET status = 'failed', "
                "last_error = 'resource blocked', completed_at = NOW() "
                "WHERE resource_id = :rid AND status IN ('pending', 'running', 'retry')"
            ),
            {"rid": resource_id},
        )
    await session.commit()
    return MessageResponse(message="blocked" if body.blocked else "unblocked")


# ---- 归类管理（人工校正启发式分类）----


@router.put("/resources/{resource_id}/category", response_model=MessageResponse)
async def update_category(
    session: DbSession, resource_id: int, body: BtCategoryRequest
) -> MessageResponse:
    if body.category not in CATEGORIES:
        raise HTTPException(status_code=422, detail="invalid category")
    row = (
        await session.execute(
            text("SELECT id FROM bt_resource WHERE id = :rid"), {"rid": resource_id}
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="resource not found")
    await session.execute(
        text(
            "UPDATE bt_resource SET category = :category, updated_at = NOW() WHERE id = :rid"
        ),
        {"category": body.category, "rid": resource_id},
    )
    await session.commit()
    return MessageResponse(message="category updated")


@router.post("/resources/bulk-category")
async def bulk_category(session: DbSession, body: BtBulkCategoryRequest) -> dict:
    """批量归类（列表页多选移动）；不存在的 id 静默跳过，返回实际更新数。"""
    if body.category not in CATEGORIES:
        raise HTTPException(status_code=422, detail="invalid category")
    result = await session.execute(
        text(
            "UPDATE bt_resource SET category = :category, updated_at = NOW() "
            "WHERE id IN :ids"
        ).bindparams(bindparam("ids", expanding=True)),
        {"category": body.category, "ids": body.ids},
    )
    await session.commit()
    return {"updated": result.rowcount, "category": body.category}


# ---- 元数据任务 ----


@router.get("/tasks", response_model=PageResponse[BtTaskItem])
async def list_tasks(
    session: DbSession,
    status: str | None = Query(default=None, max_length=16),
    resource_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[BtTaskItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if status:
        where.append("t.status = :status")
        params["status"] = status
    if resource_id is not None:
        where.append("t.resource_id = :rid")
        params["rid"] = resource_id
    where_sql = " AND ".join(where)
    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM bt_metadata_task t WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                "SELECT t.id, t.resource_id, r.name AS resource_name, t.status, t.retry_count, "
                "t.last_error, t.started_at, t.completed_at, t.created_at "
                f"FROM bt_metadata_task t LEFT JOIN bt_resource r ON r.id = t.resource_id "
                f"WHERE {where_sql} ORDER BY t.id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[BtTaskItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/tasks/{task_id}/retry", response_model=MessageResponse)
async def retry_task(session: DbSession, task_id: int) -> MessageResponse:
    row = (
        await session.execute(
            text("SELECT status FROM bt_metadata_task WHERE id = :tid"), {"tid": task_id}
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="task not found")
    if row.status != "failed":
        raise HTTPException(status_code=409, detail="only failed task can be retried")
    await session.execute(
        text(
            "UPDATE bt_metadata_task SET status = 'retry', retry_count = 0, "
            "last_error = NULL, completed_at = NULL WHERE id = :tid"
        ),
        {"tid": task_id},
    )
    await session.commit()
    return MessageResponse(message="task requeued")


# ---- 数据源与采集 ----


@router.get("/sources", response_model=PageResponse[BtSourceItem])
async def list_sources(
    session: DbSession,
    enabled: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> PageResponse[BtSourceItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if enabled is not None:
        where.append("enabled = :enabled")
        params["enabled"] = enabled
    where_sql = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM bt_source WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT * FROM bt_source WHERE {where_sql} "
                "ORDER BY priority, id LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[BtSourceItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/sources", response_model=BtSourceItem, status_code=201)
async def create_source(session: DbSession, body: BtSourceCreateRequest) -> BtSourceItem:
    if body.adapter_type != ADAPTER_MANUAL and body.adapter_type not in ADAPTERS:
        raise HTTPException(status_code=422, detail="unsupported adapter_type")
    existing = (
        await session.execute(
            text("SELECT id FROM bt_source WHERE source_code = :code"),
            {"code": body.source_code},
        )
    ).fetchone()
    if existing is not None:
        raise HTTPException(status_code=409, detail="source_code already exists")
    source_id = (
        await session.execute(
            text(
                "INSERT INTO bt_source (source_code, source_name, channel_type, adapter_type, "
                "endpoint, config, enabled, priority, collect_interval_minutes, terms_note) "
                "VALUES (:code, :name, :channel, :adapter, :endpoint, CAST(:config AS jsonb), "
                ":enabled, :priority, :interval, :terms) RETURNING id"
            ),
            {
                "code": body.source_code,
                "name": body.source_name,
                "channel": body.channel_type,
                "adapter": body.adapter_type,
                "endpoint": body.endpoint,
                "config": json.dumps(sanitize_nul(body.config), ensure_ascii=False),
                "enabled": body.enabled,
                "priority": body.priority,
                "interval": body.collect_interval_minutes,
                "terms": body.terms_note,
            },
        )
    ).scalar_one()
    await session.commit()
    return await _get_source_item(session, source_id)


async def _get_source_item(session: DbSession, source_id: int) -> BtSourceItem:
    row = (
        await session.execute(text("SELECT * FROM bt_source WHERE id = :sid"), {"sid": source_id})
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="source not found")
    return BtSourceItem(**dict(row._mapping))


@router.put("/sources/{source_id}", response_model=BtSourceItem)
async def update_source(
    session: DbSession, source_id: int, body: BtSourceUpdateRequest
) -> BtSourceItem:
    await _get_source_item(session, source_id)
    sets = ["updated_at = NOW()"]
    params: dict = {"sid": source_id}
    for field in (
        "source_name",
        "endpoint",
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
        params["config"] = json.dumps(sanitize_nul(body.config), ensure_ascii=False)
    await session.execute(text(f"UPDATE bt_source SET {', '.join(sets)} WHERE id = :sid"), params)
    await session.commit()
    return await _get_source_item(session, source_id)


@router.post("/sources/{source_id}/collect", response_model=MessageResponse)
async def collect_source(
    session: DbSession, source_id: int, background: BackgroundTasks
) -> MessageResponse:
    row = (
        await session.execute(
            text("SELECT source_code, enabled, adapter_type FROM bt_source WHERE id = :sid"),
            {"sid": source_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="source not found")
    if row.adapter_type not in ADAPTERS:
        raise HTTPException(status_code=422, detail="source has no collector (manual)")
    if service.is_running:
        raise HTTPException(status_code=409, detail="collect already running")
    background.add_task(service.run_collect, "manual", [row.source_code])
    return MessageResponse(message="collect started")


@router.post("/collect", response_model=MessageResponse)
async def collect_all(background: BackgroundTasks) -> MessageResponse:
    if service.is_running:
        raise HTTPException(status_code=409, detail="collect already running")
    background.add_task(service.run_collect, "manual", None)
    return MessageResponse(message="collect started")


@router.get("/jobs", response_model=PageResponse[BtJobItem])
async def list_jobs(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[BtJobItem]:
    total = (await session.execute(text("SELECT COUNT(*) FROM bt_collect_job"))).scalar_one()
    rows = (
        await session.execute(
            text(
                "SELECT id, trigger, status, found_count, new_count, skipped_count, "
                "blocked_count, started_at, finished_at, error_message "
                "FROM bt_collect_job ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            {"limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[BtJobItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


# ---- 配置与统计 ----


@router.get("/config")
async def get_config(session: DbSession) -> dict:
    row = (await session.execute(text("SELECT * FROM bt_config WHERE id = 1"))).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="config not initialized")
    return dict(row._mapping)


@router.put("/config", response_model=MessageResponse)
async def update_config(session: DbSession, body: BtConfigRequest) -> MessageResponse:
    await session.execute(
        text(
            "UPDATE bt_config SET collect_enabled = :enabled, "
            "collect_interval_hours = :hours, metadata_timeout_seconds = :timeout, "
            "max_concurrent_tasks = :concurrency, updated_at = NOW() WHERE id = 1"
        ),
        {
            "enabled": body.collect_enabled,
            "hours": body.collect_interval_hours,
            "timeout": body.metadata_timeout_seconds,
            "concurrency": body.max_concurrent_tasks,
        },
    )
    await session.commit()
    return MessageResponse(message="bt config updated")


@router.get("/stats")
async def stats(session: DbSession) -> dict:
    row = (
        await session.execute(
            text(
                "SELECT COUNT(*) AS total, "
                "COUNT(*) FILTER (WHERE metadata_status = 'ready') AS ready, "
                "COUNT(*) FILTER (WHERE metadata_status = 'pending') AS pending, "
                "COUNT(*) FILTER (WHERE metadata_status = 'failed') AS failed, "
                "COUNT(*) FILTER (WHERE blocked) AS blocked, "
                "COALESCE(SUM(total_size), 0) AS total_size "
                "FROM bt_resource"
            )
        )
    ).fetchone()
    tasks = (
        await session.execute(
            text(
                "SELECT COUNT(*) FILTER (WHERE status IN ('pending', 'running', 'retry')) "
                "AS active, COUNT(*) FILTER (WHERE status = 'failed') AS failed "
                "FROM bt_metadata_task"
            )
        )
    ).fetchone()
    sources = (
        await session.execute(
            text(
                "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE enabled) AS enabled "
                "FROM bt_source"
            )
        )
    ).fetchone()
    categories = (
        await session.execute(
            text(
                "SELECT category, COUNT(*) AS count, "
                "COALESCE(SUM(total_size), 0) AS total_size FROM bt_resource "
                "GROUP BY category ORDER BY count DESC"
            )
        )
    ).fetchall()
    return {
        "resources": dict(row._mapping),
        "tasks": dict(tasks._mapping),
        "sources": dict(sources._mapping),
        "categories": [dict(r._mapping) for r in categories],
        "known_categories": list(CATEGORIES),
    }
