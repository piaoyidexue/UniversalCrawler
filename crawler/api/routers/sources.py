"""数据源注册中心 API（admin JWT，供 React 管理端 SourcesPage）。

- crawl_source CRUD + 授权台账字段（license_reference / terms_url / rate_limit_hint）；
- POST /{id}/collect：按 adapter_type 生成采集任务（ggzy/ccgp 关键词种子、
  website 官网种子、json_api 声明式配置），种子强制 SSRF 校验；
- POST /{id}/schedule：按数据源配置自动生成任务模板并关联调度计划
  （config.schedule_id 记录关联；重复关联时替换旧计划）。

采集频率尊重来源许可（rate_limit_hint 台账）；周期触发由 CrawlDispatcher 完成。
"""

import datetime as dt
import json
import logging
from urllib.parse import quote, urlsplit

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import (
    MessageResponse,
    PageResponse,
    ScheduleItem,
    SourceCollectResponse,
    SourceCreateRequest,
    SourceItem,
    SourceScheduleRequest,
    SourceScheduleResponse,
    SourceUpdateRequest,
)
from crawler.core.ssrf_guard import is_safe_url_async
from crawler.core.url_normalizer import normalize_url
from crawler.intel.constants import (
    DEFAULT_INTEL_KEYWORDS,
    GGZY_BASE,
    GGZY_SEARCH_CONFIG,
)
from crawler.storage import repositories
from crawler.workers import schedule_engine

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/sources",
    tags=["sources"],
    dependencies=[Depends(get_current_user)],
)

_SOURCE_COLUMNS = """
    id, source_code, source_name, category, base_url, adapter_type, config,
    license_reference, terms_url, rate_limit_hint, enabled, last_crawled_at,
    created_at, updated_at
"""


def _to_item(row) -> SourceItem:
    data = dict(row._mapping)
    data["schedule_id"] = (data.get("config") or {}).get("schedule_id")
    return SourceItem(**data)


async def _lock_source(session, source_id: int):
    """行锁读取数据源（更新/删除/采集接口防并发冲突）。"""
    row = (
        await session.execute(
            text(f"SELECT {_SOURCE_COLUMNS} FROM crawl_source WHERE id = :sid FOR UPDATE"),
            {"sid": source_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="source not found")
    return row


async def _validate_seeds(seed_urls: list[str]) -> list[str]:
    """SSRF 校验并归一化种子 URL（与任务创建接口同等级约束）。"""
    normalized: list[str] = []
    for raw in seed_urls:
        try:
            url = normalize_url(raw.strip())
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"invalid seed url: {raw}")
        if not await is_safe_url_async(url):
            raise HTTPException(status_code=400, detail=f"seed url blocked by SSRF guard: {url}")
        normalized.append(url)
    return normalized


def _build_payloads(row) -> list[dict]:
    """按 adapter_type 生成任务载荷（关键词/种子取自 config，缺省用首批词典）。"""
    config = row.config or {}
    keywords = config.get("keywords") or list(DEFAULT_INTEL_KEYWORDS)
    max_pages = int(config.get("max_pages", 40))
    adapter = row.adapter_type

    if adapter == "ggzy":
        return [
            {
                "task_name": f"{row.source_code} 企业搜索-{kw}",
                "seed_urls": [
                    f"{GGZY_BASE}/yjcx/index/search?keyword={quote(kw)}&pageNo=1&pageSize=20"
                ],
                "max_depth": 1,
                "max_pages": max_pages,
                "render_mode": "http",
                "json_api_config": GGZY_SEARCH_CONFIG,
            }
            for kw in keywords
        ]
    if adapter == "ccgp":
        days = int(config.get("days", 30))
        end = dt.date.today()
        start = end - dt.timedelta(days=days)
        return [
            {
                "task_name": f"{row.source_code} 公告搜索-{kw}",
                "seed_urls": [
                    "http://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index=1"
                    f"&kw={quote(kw)}&start_time={start.strftime('%Y:%m:%d')}"
                    f"&end_time={end.strftime('%Y:%m:%d')}"
                ],
                "max_depth": 1,
                "max_pages": max_pages,
                "render_mode": "http",
            }
            for kw in keywords
        ]
    if adapter == "website":
        seeds = config.get("seed_urls") or ([row.base_url] if row.base_url else [])
        if not seeds:
            raise HTTPException(
                status_code=422, detail="website source requires config.seed_urls or base_url"
            )
        return [
            {
                "task_name": f"{row.source_code} 官网采集",
                "seed_urls": seeds,
                "max_depth": int(config.get("max_depth", 2)),
                "max_pages": max_pages,
                "render_mode": config.get("render_mode", "auto"),
                "parse_hint": "company_site",
            }
        ]
    # json_api：声明式配置必须自带种子与接口配置
    seeds = config.get("seed_urls")
    json_api_config = config.get("json_api_config")
    if not seeds or not json_api_config:
        raise HTTPException(
            status_code=422,
            detail="json_api source requires config.seed_urls and config.json_api_config",
        )
    return [
        {
            "task_name": f"{row.source_code} 接口采集",
            "seed_urls": seeds,
            "max_depth": int(config.get("max_depth", 1)),
            "max_pages": max_pages,
            "render_mode": "http",
            "json_api_config": json_api_config,
        }
    ]


async def _create_tasks(session, row, payloads: list[dict]) -> list[int]:
    """SSRF 校验种子 -> 推导域名白名单 -> 建任务（pending，Dispatcher 拉起）。"""
    task_ids: list[int] = []
    for payload in payloads:
        seeds = await _validate_seeds(payload["seed_urls"])
        domains: list[str] = []
        for url in seeds:
            host = urlsplit(url).hostname
            if host and host.lower() not in domains:
                domains.append(host.lower())
        task_id = await repositories.TaskRepository.create_task(
            session,
            task_name=payload["task_name"],
            seed_urls=seeds,
            allowed_domains=domains,
            max_depth=payload["max_depth"],
            max_pages=payload["max_pages"],
            render_mode=payload["render_mode"],
            json_api_config=payload.get("json_api_config"),
            parse_hint=payload.get("parse_hint"),
        )
        task_ids.append(task_id)
    return task_ids


async def _unlink_schedule(session, config: dict) -> dict:
    """软删除已关联调度计划并移除 config 关联键（返回新 config）。"""
    schedule_id = config.get("schedule_id")
    if schedule_id:
        await session.execute(
            text(
                "UPDATE crawl_schedule SET deleted_at = NOW(), enabled = FALSE, "
                "updated_at = NOW() WHERE id = :sid AND deleted_at IS NULL"
            ),
            {"sid": schedule_id},
        )
    return {k: v for k, v in config.items() if k != "schedule_id"}


@router.get("", response_model=PageResponse[SourceItem])
async def list_sources(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    category: str | None = Query(default=None, max_length=64),
    enabled: bool | None = Query(default=None),
    keyword: str | None = Query(default=None, max_length=100, description="编码/名称关键词"),
) -> PageResponse[SourceItem]:
    """分页查询数据源列表（类别/启用状态/关键词过滤）。"""
    where = ["1=1"]
    params: dict = {}
    if category:
        where.append("category = :category")
        params["category"] = category
    if enabled is not None:
        where.append("enabled = :enabled")
        params["enabled"] = enabled
    if keyword:
        where.append("(source_code ILIKE :kw OR source_name ILIKE :kw)")
        params["kw"] = f"%{keyword}%"
    where_sql = " AND ".join(where)

    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM crawl_source WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {_SOURCE_COLUMNS} FROM crawl_source
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[_to_item(r) for r in rows], total=total, page=page, page_size=page_size
    )


@router.post("", response_model=SourceItem, status_code=201)
async def create_source(body: SourceCreateRequest, session: DbSession) -> SourceItem:
    """登记数据源（source_code 唯一；授权台账字段随登记落库）。"""
    exists = (
        await session.execute(
            text("SELECT 1 FROM crawl_source WHERE source_code = :code"),
            {"code": body.source_code},
        )
    ).scalar()
    if exists:
        raise HTTPException(status_code=409, detail="source_code already exists")
    if body.base_url and urlsplit(body.base_url).scheme not in ("http", "https"):
        raise HTTPException(status_code=422, detail="base_url must be http(s)")

    new_id = (
        await session.execute(
            text(
                """
                INSERT INTO crawl_source (
                    source_code, source_name, category, base_url, adapter_type,
                    config, license_reference, terms_url, rate_limit_hint, enabled
                ) VALUES (
                    :source_code, :source_name, :category, :base_url, :adapter_type,
                    CAST(:config AS jsonb), :license_reference, :terms_url,
                    :rate_limit_hint, :enabled
                )
                RETURNING id
                """
            ),
            {**body.model_dump(), "config": json.dumps(body.config, ensure_ascii=False)},
        )
    ).scalar_one()
    await session.commit()
    logger.info("source %s created: %s", new_id, body.source_code)
    return await get_source(new_id, session)


@router.get("/{source_id}", response_model=SourceItem)
async def get_source(source_id: int, session: DbSession) -> SourceItem:
    """数据源详情（含授权台账与调度关联键）。"""
    row = (
        await session.execute(
            text(f"SELECT {_SOURCE_COLUMNS} FROM crawl_source WHERE id = :sid"),
            {"sid": source_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="source not found")
    return _to_item(row)


@router.put("/{source_id}", response_model=SourceItem)
async def update_source(
    source_id: int, body: SourceUpdateRequest, session: DbSession
) -> SourceItem:
    """更新数据源（仅更新传入字段；调度关联键不随 config 覆盖丢失）。"""
    row = await _lock_source(session, source_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        return _to_item(row)
    if updates.get("base_url") and urlsplit(updates["base_url"]).scheme not in (
        "http",
        "https",
    ):
        raise HTTPException(status_code=422, detail="base_url must be http(s)")
    if "config" in updates:
        new_config = updates["config"] or {}
        old_schedule_id = (row.config or {}).get("schedule_id")
        if old_schedule_id and "schedule_id" not in new_config:
            new_config = {**new_config, "schedule_id": old_schedule_id}
        updates["config"] = json.dumps(new_config, ensure_ascii=False)

    set_sql = ", ".join(
        f"{key} = CAST(:{key} AS jsonb)" if key == "config" else f"{key} = :{key}"
        for key in updates
    )
    await session.execute(
        text(f"UPDATE crawl_source SET {set_sql}, updated_at = NOW() WHERE id = :sid"),
        {**updates, "sid": source_id},
    )
    await session.commit()
    logger.info("source %s updated", source_id)
    return await get_source(source_id, session)


@router.delete("/{source_id}", status_code=204)
async def delete_source(source_id: int, session: DbSession) -> None:
    """删除数据源（硬删除；已关联调度计划一并软删除，历史采集数据保留）。"""
    row = await _lock_source(session, source_id)
    await _unlink_schedule(session, row.config or {})
    await session.execute(text("DELETE FROM crawl_source WHERE id = :sid"), {"sid": source_id})
    await session.commit()
    logger.info("source %s deleted", source_id)


@router.post("/{source_id}/enable", response_model=MessageResponse)
async def enable_source(source_id: int, session: DbSession) -> MessageResponse:
    """启用数据源。"""
    await _lock_source(session, source_id)
    await session.execute(
        text("UPDATE crawl_source SET enabled = TRUE, updated_at = NOW() WHERE id = :sid"),
        {"sid": source_id},
    )
    await session.commit()
    return MessageResponse(message="source enabled")


@router.post("/{source_id}/disable", response_model=MessageResponse)
async def disable_source(source_id: int, session: DbSession) -> MessageResponse:
    """禁用数据源（不影响已产生的任务）。"""
    await _lock_source(session, source_id)
    await session.execute(
        text("UPDATE crawl_source SET enabled = FALSE, updated_at = NOW() WHERE id = :sid"),
        {"sid": source_id},
    )
    await session.commit()
    return MessageResponse(message="source disabled")


@router.post("/{source_id}/collect", response_model=SourceCollectResponse)
async def collect_source(source_id: int, session: DbSession) -> SourceCollectResponse:
    """按数据源配置立即生成采集任务（禁用来源 409；种子 SSRF 校验）。"""
    row = await _lock_source(session, source_id)
    if not row.enabled:
        raise HTTPException(status_code=409, detail="source disabled")
    payloads = _build_payloads(row)
    task_ids = await _create_tasks(session, row, payloads)
    await session.commit()
    logger.info("source %s collect: %s tasks created", source_id, len(task_ids))
    return SourceCollectResponse(
        source_code=row.source_code, task_ids=task_ids, message="tasks created"
    )


@router.post("/{source_id}/schedule", response_model=SourceScheduleResponse)
async def link_schedule(
    source_id: int, body: SourceScheduleRequest, session: DbSession
) -> SourceScheduleResponse:
    """关联调度计划：按数据源配置生成任务模板（已关联时替换旧计划）。"""
    row = await _lock_source(session, source_id)
    if body.schedule_type == "interval":
        if body.interval_seconds is None:
            raise HTTPException(
                status_code=422, detail="interval_seconds required for interval schedule"
            )
        interval_seconds, cron_expr = body.interval_seconds, None
    else:
        if not body.cron_expr or not croniter.is_valid(body.cron_expr):
            raise HTTPException(status_code=422, detail="valid cron_expr required")
        interval_seconds, cron_expr = None, body.cron_expr

    payloads = _build_payloads(row)
    # 合并各载荷种子为单一模板（同适配器 json_api_config/parse_hint 一致）
    seeds: list[str] = []
    for payload in payloads:
        for url in payload["seed_urls"]:
            if url not in seeds:
                seeds.append(url)
    seeds = await _validate_seeds(seeds)
    task_config = {
        "seed_urls": seeds,
        "max_depth": payloads[0]["max_depth"],
        "max_pages": payloads[0]["max_pages"],
        "render_mode": payloads[0]["render_mode"],
    }
    if payloads[0].get("json_api_config"):
        task_config["json_api_config"] = payloads[0]["json_api_config"]
    if payloads[0].get("parse_hint"):
        task_config["parse_hint"] = payloads[0]["parse_hint"]

    try:
        next_run_at = schedule_engine.compute_next_run_at(
            body.schedule_type, interval_seconds, cron_expr, dt.datetime.now(dt.UTC)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    config = await _unlink_schedule(session, row.config or {})
    name = f"source:{row.source_code}"
    schedule_id = (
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
                "name": name,
                "stype": body.schedule_type,
                "interval": interval_seconds,
                "cron": cron_expr,
                "cfg": json.dumps(task_config, ensure_ascii=False),
                "next": next_run_at,
            },
        )
    ).scalar_one()
    config["schedule_id"] = schedule_id
    await session.execute(
        text(
            "UPDATE crawl_source SET config = CAST(:cfg AS jsonb), updated_at = NOW() "
            "WHERE id = :sid"
        ),
        {"cfg": json.dumps(config, ensure_ascii=False), "sid": source_id},
    )
    await session.commit()
    logger.info("source %s linked to schedule %s", source_id, schedule_id)
    return SourceScheduleResponse(
        source_code=row.source_code,
        schedule_id=schedule_id,
        name=name,
        next_run_at=next_run_at,
        message="schedule linked",
    )


@router.get("/{source_id}/schedule", response_model=ScheduleItem)
async def get_linked_schedule(source_id: int, session: DbSession) -> ScheduleItem:
    """查询数据源关联的调度计划（未关联 404）。"""
    row = await _lock_source(session, source_id)
    schedule_id = (row.config or {}).get("schedule_id")
    if not schedule_id:
        raise HTTPException(status_code=404, detail="no schedule linked")
    schedule = (
        await session.execute(
            text(
                """
                SELECT s.id, s.name, s.schedule_type, s.interval_seconds, s.cron_expr,
                       s.task_config, s.enabled, s.next_run_at, s.last_run_at, s.last_task_id,
                       s.run_count, s.created_at, t.task_status AS last_task_status
                FROM crawl_schedule s
                LEFT JOIN crawl_task t ON t.id = s.last_task_id
                WHERE s.id = :sid AND s.deleted_at IS NULL
                """
            ),
            {"sid": schedule_id},
        )
    ).fetchone()
    if schedule is None:
        raise HTTPException(status_code=404, detail="linked schedule not found")
    return ScheduleItem(**dict(schedule._mapping))


@router.delete("/{source_id}/schedule", response_model=MessageResponse)
async def unlink_schedule(source_id: int, session: DbSession) -> MessageResponse:
    """解除调度关联（软删除计划，数据源保留）。"""
    row = await _lock_source(session, source_id)
    if not (row.config or {}).get("schedule_id"):
        raise HTTPException(status_code=404, detail="no schedule linked")
    config = await _unlink_schedule(session, row.config or {})
    await session.execute(
        text(
            "UPDATE crawl_source SET config = CAST(:cfg AS jsonb), updated_at = NOW() "
            "WHERE id = :sid"
        ),
        {"cfg": json.dumps(config, ensure_ascii=False), "sid": source_id},
    )
    await session.commit()
    logger.info("source %s schedule unlinked", source_id)
    return MessageResponse(message="schedule unlinked")
