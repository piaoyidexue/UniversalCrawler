"""DHT 网络观测 API：节点台账 / InfoHash 样本目录 / 观测留痕 / 采样触发 / 观测配置。

对齐 BEP 5 / BEP 51 探索路线：节点发现与样本采集分离；样本可 promote 入册
（复用 register_magnet 统一登记链路：去重 + 来源溯源 + 元数据任务入队）。
注意路由顺序：静态路径（/stats、/config、/sample、/infohashes/promote）先于参数路径。
"""

import datetime as dt

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import MessageResponse, PageResponse
from crawler.bt import dht
from crawler.bt.collect_service import register_magnet
from crawler.bt.constants import DHT_SUPPORT_STATUSES
from crawler.bt.dht_service import observer

router = APIRouter(
    prefix="/api/v1/bt/dht",
    tags=["bt-dht"],
    dependencies=[Depends(get_current_user)],
)


# ---- Schemas ----


class DhtNodeItem(BaseModel):
    id: int
    node_id: str | None
    ip: str
    port: int
    bep51_support: str
    sample_interval_seconds: int
    num_infohashes: int | None
    last_sample_at: dt.datetime | None
    next_sample_at: dt.datetime | None
    timeout_streak: int
    sample_count: int
    hash_yield: int
    first_seen_at: dt.datetime
    last_seen_at: dt.datetime


class DhtInfohashItem(BaseModel):
    id: int
    info_hash: str
    seen_count: int
    node_count: int
    first_seen_at: dt.datetime
    last_seen_at: dt.datetime
    promoted_resource_id: int | None
    promoted_at: dt.datetime | None
    resource_name: str | None
    resource_metadata_status: str | None


class DhtObservationItem(BaseModel):
    id: int
    node_db_id: int
    node_ip: str
    node_port: int
    node_id: str | None
    num_at_sample: int | None
    observed_at: dt.datetime


class DhtPromoteRequest(BaseModel):
    hashes: list[str] = Field(min_length=1, max_length=50)


class DhtPromoteResult(BaseModel):
    info_hash: str
    resource_id: int | None
    created: bool
    skipped_reason: str | None


class DhtPromoteResponse(BaseModel):
    results: list[DhtPromoteResult]
    promoted_count: int


class DhtConfigRequest(BaseModel):
    dht_enabled: bool
    dht_node_budget: int = Field(ge=50, le=5000)
    dht_sample_batch: int = Field(ge=1, le=100)
    dht_request_delay_ms: int = Field(ge=50, le=5000)
    dht_cycle_seconds: int = Field(ge=30, le=3600)
    dht_bootstrap_nodes: str = Field(min_length=1, max_length=1000)


_INFOHASH_COLUMNS = """
    i.id, i.info_hash, i.seen_count, i.node_count, i.first_seen_at, i.last_seen_at,
    i.promoted_resource_id, i.promoted_at,
    r.name AS resource_name, r.metadata_status AS resource_metadata_status
"""


# ---- 统计总览 ----


@router.get("/stats")
async def stats(session: DbSession) -> dict:
    nodes = (
        await session.execute(
            text(
                "SELECT COUNT(*) AS total, "
                "COUNT(*) FILTER (WHERE bep51_support = 'yes') AS support_yes, "
                "COUNT(*) FILTER (WHERE bep51_support = 'no') AS support_no, "
                "COUNT(*) FILTER (WHERE bep51_support = 'unknown') AS support_unknown, "
                "COUNT(*) FILTER (WHERE sample_count > 0) AS sampled, "
                "COUNT(*) FILTER (WHERE bep51_support <> 'no' AND "
                "(next_sample_at IS NULL OR next_sample_at <= NOW())) AS due "
                "FROM bt_dht_node"
            )
        )
    ).fetchone()
    hashes = (
        await session.execute(
            text(
                "SELECT COUNT(*) AS total, "
                "COUNT(*) FILTER (WHERE promoted_resource_id IS NOT NULL) AS promoted, "
                "COUNT(*) FILTER (WHERE node_count > 1) AS multi_node, "
                "COUNT(*) FILTER (WHERE first_seen_at >= NOW() - INTERVAL '24 hours') "
                "AS new_24h FROM bt_dht_infohash"
            )
        )
    ).fetchone()
    obs = (
        await session.execute(
            text(
                "SELECT COUNT(*) AS total, "
                "COUNT(*) FILTER (WHERE observed_at >= NOW() - INTERVAL '24 hours') "
                "AS last_24h FROM bt_dht_observation"
            )
        )
    ).fetchone()
    trend = (
        await session.execute(
            text(
                "SELECT date_trunc('hour', observed_at) AS hour, COUNT(*) AS observations "
                "FROM bt_dht_observation "
                "WHERE observed_at >= NOW() - INTERVAL '24 hours' "
                "GROUP BY hour ORDER BY hour"
            )
        )
    ).fetchall()
    cfg = (
        await session.execute(
            text("SELECT dht_enabled, last_dht_run_at FROM bt_config WHERE id = 1")
        )
    ).fetchone()
    return {
        "nodes": dict(nodes._mapping),
        "infohashes": dict(hashes._mapping),
        "observations": dict(obs._mapping),
        "trend": [dict(r._mapping) for r in trend],
        "enabled": bool(cfg.dht_enabled) if cfg is not None else False,
        "last_run_at": cfg.last_dht_run_at if cfg is not None else None,
        "running": observer.is_running,
    }


# ---- 节点台账 ----


@router.get("/nodes", response_model=PageResponse[DhtNodeItem])
async def list_nodes(
    session: DbSession,
    q: str | None = Query(default=None, max_length=100),
    support: str | None = Query(default=None),
    sort: str = Query(default="last_seen", pattern="^(last_seen|hash_yield|sample_count|num)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[DhtNodeItem]:
    where = ["TRUE"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if q:
        where.append("(ip ILIKE :q OR node_id ILIKE :q)")
        params["q"] = f"%{q}%"
    if support:
        if support not in DHT_SUPPORT_STATUSES:
            raise HTTPException(status_code=422, detail="invalid support filter")
        where.append("bep51_support = :support")
        params["support"] = support
    cond = " AND ".join(where)
    order = {
        "last_seen": "last_seen_at DESC",
        "hash_yield": "hash_yield DESC",
        "sample_count": "sample_count DESC",
        "num": "num_infohashes DESC NULLS LAST",
    }[sort]
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM bt_dht_node WHERE {cond}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT * FROM bt_dht_node WHERE {cond} "
                f"ORDER BY {order}, id LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[DhtNodeItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/nodes/{node_db_id}/sample")
async def sample_node(session: DbSession, node_db_id: int) -> dict:
    row = (
        await session.execute(
            text("SELECT id FROM bt_dht_node WHERE id = :nid"), {"nid": node_db_id}
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="node not found")
    if observer.is_running:
        raise HTTPException(status_code=409, detail="dht observation already running")
    try:
        return await observer.sample_node(node_db_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---- 采样触发 ----


@router.post("/sample", response_model=MessageResponse)
async def trigger_cycle(background: BackgroundTasks) -> MessageResponse:
    if observer.is_running:
        raise HTTPException(status_code=409, detail="dht observation already running")
    background.add_task(observer.run_cycle, True)
    return MessageResponse(message="dht observation started")


# ---- InfoHash 样本目录 ----


@router.get("/infohashes", response_model=PageResponse[DhtInfohashItem])
async def list_infohashes(
    session: DbSession,
    q: str | None = Query(default=None, max_length=40),
    promoted: bool | None = Query(default=None),
    sort: str = Query(
        default="last_seen", pattern="^(last_seen|first_seen|seen_count|node_count)$"
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[DhtInfohashItem]:
    where = ["TRUE"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if q:
        where.append("i.info_hash LIKE :q")
        params["q"] = f"{q.lower()}%"
    if promoted is not None:
        where.append(
            "i.promoted_resource_id IS NOT NULL" if promoted else "i.promoted_resource_id IS NULL"
        )
    cond = " AND ".join(where)
    order = {
        "last_seen": "i.last_seen_at DESC",
        "first_seen": "i.first_seen_at DESC",
        "seen_count": "i.seen_count DESC",
        "node_count": "i.node_count DESC",
    }[sort]
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM bt_dht_infohash i WHERE {cond}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_INFOHASH_COLUMNS} FROM bt_dht_infohash i "
                f"LEFT JOIN bt_resource r ON r.id = i.promoted_resource_id "
                f"WHERE {cond} ORDER BY {order}, i.id LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[DhtInfohashItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/infohashes/promote", response_model=DhtPromoteResponse)
async def promote_infohashes(session: DbSession, body: DhtPromoteRequest) -> DhtPromoteResponse:
    """样本入册：构造 btih 磁力走统一登记（去重 + 来源 + 元数据任务），标记 promoted。"""
    results: list[DhtPromoteResult] = []
    promoted_count = 0
    for h in dict.fromkeys(body.hashes):
        h = h.strip().lower()
        if not dht.is_info_hash(h):
            results.append(
                DhtPromoteResult(
                    info_hash=h, resource_id=None, created=False, skipped_reason="invalid hash"
                )
            )
            continue
        row = (
            await session.execute(
                text("SELECT promoted_resource_id FROM bt_dht_infohash WHERE info_hash = :h"),
                {"h": h},
            )
        ).fetchone()
        if row is None:
            results.append(
                DhtPromoteResult(
                    info_hash=h, resource_id=None, created=False, skipped_reason="not observed"
                )
            )
            continue
        if row.promoted_resource_id is not None:
            results.append(
                DhtPromoteResult(
                    info_hash=h,
                    resource_id=row.promoted_resource_id,
                    created=False,
                    skipped_reason="already promoted",
                )
            )
            continue
        resource_id, created = await register_magnet(
            session, f"magnet:?xt=urn:btih:{h}", raw_ref="dht:sample"
        )
        await session.execute(
            text(
                "UPDATE bt_dht_infohash SET promoted_resource_id = :rid, promoted_at = NOW() "
                "WHERE info_hash = :h"
            ),
            {"rid": resource_id, "h": h},
        )
        results.append(
            DhtPromoteResult(
                info_hash=h, resource_id=resource_id, created=created, skipped_reason=None
            )
        )
        promoted_count += 1
    await session.commit()
    return DhtPromoteResponse(results=results, promoted_count=promoted_count)


@router.get("/infohashes/{info_hash}/observations", response_model=list[DhtObservationItem])
async def list_observations(session: DbSession, info_hash: str) -> list[DhtObservationItem]:
    if not dht.is_info_hash(info_hash):
        raise HTTPException(status_code=422, detail="invalid info hash")
    rows = (
        await session.execute(
            text(
                "SELECT o.id, o.node_id AS node_db_id, n.ip AS node_ip, n.port AS node_port, "
                "n.node_id, o.num_at_sample, o.observed_at "
                "FROM bt_dht_observation o JOIN bt_dht_node n ON n.id = o.node_id "
                "WHERE o.info_hash = :h ORDER BY o.observed_at DESC LIMIT 200"
            ),
            {"h": info_hash},
        )
    ).fetchall()
    return [DhtObservationItem(**dict(r._mapping)) for r in rows]


# ---- 观测配置 ----


@router.get("/config")
async def get_config(session: DbSession) -> dict:
    row = (
        await session.execute(
            text(
                "SELECT dht_enabled, dht_node_budget, dht_sample_batch, dht_request_delay_ms, "
                "dht_cycle_seconds, dht_bootstrap_nodes, last_dht_run_at "
                "FROM bt_config WHERE id = 1"
            )
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="config not initialized")
    return dict(row._mapping)


@router.put("/config", response_model=MessageResponse)
async def update_config(session: DbSession, body: DhtConfigRequest) -> MessageResponse:
    if not dht.parse_bootstrap_nodes(body.dht_bootstrap_nodes):
        raise HTTPException(status_code=422, detail="no valid bootstrap node (host:port,...)")
    await session.execute(
        text(
            "UPDATE bt_config SET dht_enabled = :enabled, dht_node_budget = :budget, "
            "dht_sample_batch = :batch, dht_request_delay_ms = :delay, "
            "dht_cycle_seconds = :cycle, dht_bootstrap_nodes = :bootstrap, updated_at = NOW() "
            "WHERE id = 1"
        ),
        {
            "enabled": body.dht_enabled,
            "budget": body.dht_node_budget,
            "batch": body.dht_sample_batch,
            "delay": body.dht_request_delay_ms,
            "cycle": body.dht_cycle_seconds,
            "bootstrap": body.dht_bootstrap_nodes.strip(),
        },
    )
    await session.commit()
    return MessageResponse(message="dht config updated")
