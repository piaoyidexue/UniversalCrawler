"""志愿填报数据 API：同步控制（触发/历史/定期配置）+ 业务数据浏览。

- 同步在 API 进程后台任务执行（asyncio.create_task），触发接口即时返回作业 id；
- 重复触发由 GaokaoSyncService 单飞保护拦截（409）；
- 业务数据浏览按域分页查询，筛选列均为参数绑定（列名硬编码白名单，无注入面）。
"""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import GaokaoSyncConfigUpdate, MessageResponse, PageResponse
from crawler.gaokao.service import service

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/gaokao",
    tags=["gaokao"],
    dependencies=[Depends(get_current_user)],
)

# 后台同步任务引用集合：防止 create_task 结果被 GC 回收（RUF006）
_background_tasks: set[asyncio.Task] = set()


# ---- 同步控制 ----


@router.get("/overview")
async def gaokao_overview() -> dict:
    """业务数据概览：各域行数 + 最近作业 + 定期同步配置。"""
    return await service.overview()


@router.post("/sync", response_model=MessageResponse, status_code=202)
async def trigger_sync() -> MessageResponse:
    """触发一次全量同步（后台执行，运行中重复触发返 409）。"""
    if service.is_running:
        raise HTTPException(status_code=409, detail="sync already running")
    task = asyncio.create_task(_run_sync_background("manual"))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return MessageResponse(message="sync started")


async def _run_sync_background(trigger: str) -> None:
    """后台执行同步，异常仅记录日志（作业表已落 failed 状态）。"""
    try:
        await service.run_sync(trigger)
    except Exception:
        logger.exception("background gaokao sync aborted")


@router.get("/sync-jobs", response_model=PageResponse[dict])
async def list_sync_jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[dict]:
    """同步历史分页（倒序）。"""
    result = await service.get_sync_jobs(page, page_size)
    return PageResponse(**result)


@router.get("/sync-config")
async def get_sync_config() -> dict:
    """定期同步配置。"""
    return await service.get_config()


@router.put("/sync-config")
async def update_sync_config(body: GaokaoSyncConfigUpdate) -> dict:
    """更新定期同步配置（开关与间隔小时数）。"""
    return await service.update_config(body.enabled, body.interval_hours)


# ---- 业务数据浏览 ----

# 各域浏览列（college 排除 raw 兜底列，列表不返回大 JSON）
_COLLEGE_COLS = (
    "id, school_id, name, code_enroll, province_id, province_name, city_name, "
    "level_name, type_name, nature_name, f985, f211, dual_class_name, belong, "
    "num_doctor, num_master, a_subject, dualclass, nation_feature"
)
_SPECIAL_COLS = "id, special_id, name, level2_name, level3_name, code"
_COLLEGE_SPECIAL_COLS = (
    "id, school_id, special_id, special_name, level2_name, level3_name, code, "
    "limit_year, year, nation_feature, province_feature, is_important, "
    "nation_first_class, xueke_rank, xueke_rank_score, ruanke_rank, ruanke_level"
)
_SCORE_SPECIAL_COLS = (
    "id, source_id, school_id, spe_id, special_id, special_group, spname, "
    "level2_name, level3_name, local_province_name, local_type_name, "
    "local_batch_name, year, average, min, max, min_section, proscore, "
    "sg_info, sg_name, sg_type, sg_sxk, zslx_name, info"
)
_SCORE_PROVINCE_COLS = (
    "id, school_id, name, local_province_name, local_type_name, local_batch_id, "
    "local_batch_name, year, average, min, filing, diff, proscore, min_section, "
    "sg_info, sg_name, sg_type, sg_sxk, zslx_name, special_group"
)
_SECTION_COLS = (
    "id, province_id, year, type_id, level_id, batch_name, score, num, total, "
    "rank_range, controlscore, appositive_fraction"
)


async def _query_page(
    session: AsyncSession,
    table: str,
    cols: str,
    where: list[str],
    params: dict,
    page: int,
    page_size: int,
    order: str = "id",
) -> PageResponse[dict]:
    """通用分页查询：where 子句由调用方构造（参数绑定，无拼接用户输入）。"""
    where_sql = " AND ".join(where) if where else "1 = 1"
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM {table} WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {cols} FROM {table} WHERE {where_sql} "
                f"ORDER BY {order} LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[dict(r._mapping) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/colleges", response_model=PageResponse[dict])
async def list_colleges(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=100, description="院校名称关键词"),
    province: str | None = Query(default=None, max_length=50, description="省份名称"),
) -> PageResponse[dict]:
    """院校库浏览。"""
    where: list[str] = []
    params: dict = {}
    if keyword:
        where.append("name ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    if province:
        where.append("province_name = :province")
        params["province"] = province
    return await _query_page(
        session, "gaokao_college", _COLLEGE_COLS, where, params, page, page_size, "school_id"
    )


@router.get("/specials", response_model=PageResponse[dict])
async def list_specials(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=100, description="专业名称关键词"),
) -> PageResponse[dict]:
    """专业库浏览。"""
    where: list[str] = []
    params: dict = {}
    if keyword:
        where.append("name ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    return await _query_page(
        session, "gaokao_special", _SPECIAL_COLS, where, params, page, page_size, "special_id"
    )


@router.get("/college-specials", response_model=PageResponse[dict])
async def list_college_specials(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    school_id: int | None = Query(default=None, description="院校 id"),
    keyword: str | None = Query(default=None, max_length=100, description="专业名称关键词"),
) -> PageResponse[dict]:
    """院校专业目录浏览。"""
    where: list[str] = []
    params: dict = {}
    if school_id is not None:
        where.append("school_id = :sid")
        params["sid"] = school_id
    if keyword:
        where.append("special_name ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    return await _query_page(
        session, "gaokao_college_special", _COLLEGE_SPECIAL_COLS, where, params, page, page_size
    )


@router.get("/score-specials", response_model=PageResponse[dict])
async def list_score_specials(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    province: str | None = Query(default=None, max_length=50, description="招生省份"),
    year: int | None = Query(default=None, ge=2000, le=2100),
    keyword: str | None = Query(default=None, max_length=100, description="专业名称关键词"),
) -> PageResponse[dict]:
    """专业分数线浏览。"""
    where: list[str] = []
    params: dict = {}
    if province:
        where.append("local_province_name = :province")
        params["province"] = province
    if year is not None:
        where.append("year = :year")
        params["year"] = year
    if keyword:
        where.append("spname ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    return await _query_page(
        session, "gaokao_score_special", _SCORE_SPECIAL_COLS, where, params, page, page_size
    )


@router.get("/score-provinces", response_model=PageResponse[dict])
async def list_score_provinces(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    province: str | None = Query(default=None, max_length=50, description="招生省份"),
    year: int | None = Query(default=None, ge=2000, le=2100),
    keyword: str | None = Query(default=None, max_length=100, description="院校名称关键词"),
) -> PageResponse[dict]:
    """院校投档线浏览。"""
    where: list[str] = []
    params: dict = {}
    if province:
        where.append("local_province_name = :province")
        params["province"] = province
    if year is not None:
        where.append("year = :year")
        params["year"] = year
    if keyword:
        where.append("name ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    return await _query_page(
        session, "gaokao_score_province", _SCORE_PROVINCE_COLS, where, params, page, page_size
    )


@router.get("/score-sections", response_model=PageResponse[dict])
async def list_score_sections(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    province_id: int | None = Query(default=None, description="省份 id（如河北 13）"),
    year: int | None = Query(default=None, ge=2000, le=2100),
    type_id: int | None = Query(default=None, description="科类 id（物理/历史）"),
    level_id: int | None = Query(default=None, description="层次 id（本科/专科）"),
) -> PageResponse[dict]:
    """一分一段表浏览。"""
    where: list[str] = []
    params: dict = {}
    if province_id is not None:
        where.append("province_id = :pid")
        params["pid"] = province_id
    if year is not None:
        where.append("year = :year")
        params["year"] = year
    if type_id is not None:
        where.append("type_id = :tid")
        params["tid"] = type_id
    if level_id is not None:
        where.append("level_id = :lid")
        params["lid"] = level_id
    return await _query_page(
        session, "gaokao_score_section", _SECTION_COLS, where, params, page, page_size, "id"
    )
