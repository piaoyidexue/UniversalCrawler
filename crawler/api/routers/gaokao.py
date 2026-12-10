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

from crawler.advisor.constants import TYPE_ID_NAMES, TYPE_TO_LOCAL_TYPE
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


# ---- 快速查找（院校/专业关键词 → 分数、学科排名、相关政策聚合） ----

_QUICK_COLLEGE_LIMIT = 8
_QUICK_MAJOR_LIMIT = 10


@router.get("/quick-search")
async def quick_search(
    session: DbSession,
    q: str = Query(min_length=1, max_length=50, description="院校名或专业名关键词"),
    province_id: int | None = Query(
        default=None, ge=1, description="招生省份（gaokao_province_mode，缺省为多省混排）"
    ),
) -> dict:
    """快速查找：匹配院校/专业并聚合分数、学科排名、相关政策。

    指定 province_id 时，投档线/专业分数线/开设院校分数均按该招生省份过滤
    （local_province_name），避免多省分数混排误导；缺省保持多省最新年混排。

    响应结构：
    - colleges[i]：院校信息 + admissions（最新年投档线）+ catalog_majors（专业目录
      含学科评估）+ scores（专业分数线）+ rules（专业级/院校级政策规则含原文）；
    - majors[i]：专业维表行 + schools（开设院校按学科评估优先）+ scores（各校最新年）。
    """
    kw = f"%{q}%"

    province_name: str | None = None
    if province_id is not None:
        row = (
            await session.execute(
                text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
                {"p": province_id},
            )
        ).fetchone()
        province_name = row[0] if row else None
    prov = "AND local_province_name = :prov" if province_name else ""
    prov_params = {"prov": province_name} if province_name else {}

    college_rows = (
        await session.execute(
            text(
                """
                SELECT school_id, name, province_name, city_name, level_name, type_name,
                       nature_name, f985, f211, dual_class_name, belong, a_subject
                FROM gaokao_college
                WHERE name ILIKE :kw
                ORDER BY (f985 IS TRUE) DESC, (f211 IS TRUE) DESC, school_id
                LIMIT :limit
                """
            ),
            {"kw": kw, "limit": _QUICK_COLLEGE_LIMIT},
        )
    ).fetchall()
    college_ids = [r.school_id for r in college_rows]

    major_rows = (
        await session.execute(
            text(
                """
                SELECT special_id, name, level2_name, level3_name, code
                FROM gaokao_special
                WHERE name ILIKE :kw OR level2_name ILIKE :kw OR level3_name ILIKE :kw
                ORDER BY special_id
                LIMIT :limit
                """
            ),
            {"kw": kw, "limit": _QUICK_MAJOR_LIMIT},
        )
    ).fetchall()
    major_ids = [r.special_id for r in major_rows]

    colleges: list[dict] = [dict(r._mapping) for r in college_rows]
    majors: list[dict] = [dict(r._mapping) for r in major_rows]

    if college_ids:
        # 投档线：每校最新年（多省多条，最多 3 条）
        admission_rows = (
            await session.execute(
                text(
                    f"""
                    WITH ranked AS (
                        SELECT school_id, year, local_province_name, local_type_name,
                               local_batch_name, min, min_section,
                               ROW_NUMBER() OVER (
                                   PARTITION BY school_id
                                   ORDER BY year DESC, min_section ASC NULLS LAST
                               ) AS rn
                        FROM gaokao_score_province
                        WHERE school_id = ANY(:ids) {prov}
                    )
                    SELECT school_id, year, local_province_name, local_type_name,
                           local_batch_name, min, min_section
                    FROM ranked WHERE rn <= 3
                    """
                ),
                {"ids": college_ids, **prov_params},
            )
        ).fetchall()
        # 专业目录：学科评估/特色专业标注（有排名优先）
        catalog_rows = (
            await session.execute(
                text(
                    """
                    SELECT school_id, special_name, level2_name, level3_name,
                           xueke_rank, xueke_rank_score, nation_feature,
                           nation_first_class, ruanke_rank, ruanke_level, limit_year
                    FROM gaokao_college_special
                    WHERE school_id = ANY(:ids)
                    ORDER BY school_id,
                             (xueke_rank_score IS NOT NULL) DESC,
                             (nation_first_class IS NOT NULL) DESC,
                             special_name
                    """
                ),
                {"ids": college_ids},
            )
        ).fetchall()
        # 专业分数线：每校最新年 top 10（位次升序）
        score_rows = (
            await session.execute(
                text(
                    f"""
                    WITH ranked AS (
                        SELECT school_id, spname, year, min, min_section, sg_info,
                               local_province_name, local_type_name,
                               ROW_NUMBER() OVER (
                                   PARTITION BY school_id
                                   ORDER BY year DESC, min_section ASC NULLS LAST
                               ) AS rn
                        FROM gaokao_score_special
                        WHERE school_id = ANY(:ids) {prov}
                    )
                    SELECT school_id, spname, year, min, min_section, sg_info,
                           local_province_name, local_type_name
                    FROM ranked WHERE rn <= 10
                    """
                ),
                {"ids": college_ids, **prov_params},
            )
        ).fetchall()
        # 政策规则：专业级（rule_key 带冒号）+ 院校级，quote 为章程原文
        rule_rows = (
            await session.execute(
                text(
                    """
                    SELECT school_id, policy_type, policy_name, rule_key,
                           rule_content, confidence, effective_year
                    FROM gaokao_policy_rule
                    WHERE school_id = ANY(:ids)
                    ORDER BY school_id, policy_type, rule_key
                    LIMIT 300
                    """
                ),
                {"ids": college_ids},
            )
        ).fetchall()

        adm_by_school: dict[int, list[dict]] = {}
        for r in admission_rows:
            adm_by_school.setdefault(r.school_id, []).append(dict(r._mapping))
        catalog_by_school: dict[int, list[dict]] = {}
        for r in catalog_rows:
            catalog_by_school.setdefault(r.school_id, []).append(dict(r._mapping))
        scores_by_school: dict[int, list[dict]] = {}
        for r in score_rows:
            scores_by_school.setdefault(r.school_id, []).append(dict(r._mapping))
        rules_by_school: dict[int, list[dict]] = {}
        for r in rule_rows:
            content = r.rule_content or {}
            rules_by_school.setdefault(r.school_id, []).append(
                {
                    "policy_type": r.policy_type,
                    "policy_name": r.policy_name,
                    "rule_key": r.rule_key,
                    "effective_year": r.effective_year,
                    "confidence": float(r.confidence) if r.confidence is not None else None,
                    "major_name": content.get("major_name"),
                    "quote": content.get("quote") or "",
                    "content": {k: v for k, v in content.items() if k != "quote"},
                }
            )
        for college in colleges:
            sid = college["school_id"]
            college["admissions"] = adm_by_school.get(sid, [])
            college["catalog_majors"] = catalog_by_school.get(sid, [])
            college["scores"] = scores_by_school.get(sid, [])
            college["rules"] = rules_by_school.get(sid, [])

    if major_ids:
        # 开设院校（学科评估优先、985 优先）
        major_school_rows = (
            await session.execute(
                text(
                    """
                    SELECT cs.special_id, cs.school_id, c.name AS school_name,
                           c.province_name, c.f985, c.f211, c.dual_class_name,
                           cs.xueke_rank, cs.xueke_rank_score, cs.nation_feature,
                           cs.nation_first_class, cs.limit_year
                    FROM gaokao_college_special cs
                    JOIN gaokao_college c ON c.school_id = cs.school_id
                    WHERE cs.special_id = ANY(:ids)
                    ORDER BY cs.special_id,
                             (cs.xueke_rank_score IS NOT NULL) DESC,
                             (c.f985 IS TRUE) DESC,
                             c.school_id
                    LIMIT 200
                    """
                ),
                {"ids": major_ids},
            )
        ).fetchall()
        # 该专业各校最新年分数线（一行/校）
        major_score_rows = (
            await session.execute(
                text(
                    f"""
                    WITH ranked AS (
                        SELECT special_id, school_id, spname, year, min, min_section,
                               local_province_name,
                               ROW_NUMBER() OVER (
                                   PARTITION BY school_id, special_id
                                   ORDER BY year DESC, min_section ASC NULLS LAST
                               ) AS rn
                        FROM gaokao_score_special
                        WHERE special_id = ANY(:ids) {prov}
                    )
                    SELECT special_id, school_id, spname, year, min, min_section,
                           local_province_name
                    FROM ranked WHERE rn = 1
                    """
                ),
                {"ids": major_ids, **prov_params},
            )
        ).fetchall()

        schools_by_major: dict[int, list[dict]] = {}
        for r in major_school_rows:
            schools_by_major.setdefault(r.special_id, []).append(dict(r._mapping))
        scores_by_major: dict[int, dict] = {}
        for r in major_score_rows:
            scores_by_major.setdefault(r.special_id, {}).setdefault(r.school_id, dict(r._mapping))
        for major in majors:
            sid = major["special_id"]
            school_list = schools_by_major.get(sid, [])
            # 把各校最新年分数合并进开设院校行（无分数线则缺省）
            for school in school_list:
                school["latest_score"] = scores_by_major.get(sid, {}).get(school["school_id"])
            major["schools"] = school_list

    return {
        "query": q,
        "province_id": province_id,
        "province_name": province_name,
        "colleges": colleges,
        "majors": majors,
    }


# ---- 分数/位次反查（输入分数或位次 → 冲稳保院校专业） ----

_REVERSE_LIMIT = 500  # 返回行数上限（超出仅截断，counts 仍为全量统计）
# 分数口径分档（diff = 专业最低分 - 考生分）：冲 [10,25) 稳 [-10,10) 保 <-10，≥25 排除
_RUSH_DIFF = (10.0, 25.0)
_STEADY_DIFF = (-10.0, 10.0)
# 位次口径分档（ratio = 专业最低位次 / 考生位次）：冲 [0.7,0.9) 稳 [0.9,1.1) 保 ≥1.1，<0.7 排除
_RUSH_RATIO = (0.7, 0.9)
_STEADY_RATIO = (0.9, 1.1)


@router.get("/reverse-search")
async def reverse_search(
    session: DbSession,
    mode: str = Query(pattern="^(score|rank)$", description="score=按分数反查 rank=按位次反查"),
    value: float = Query(gt=0, description="分数或位次数值"),
    province_id: int = Query(ge=1, description="省份（gaokao_province_mode）"),
    type_id: int | None = Query(default=None, description="科类（一分一段口径，缺省不过滤）"),
    year: int | None = Query(default=None, ge=1990, le=2100, description="年份（缺省取最新年）"),
) -> dict:
    """按分数/位次反查可报院校专业：冲/稳/保三档，专业分数线粒度。

    数据源 gaokao_score_special（该省该年本科批专业分数线），score 模式按
    最低分差值分档，rank 模式按最低位次倍率分档；与 advisor 推荐的概率口径
    （rank ≤ 0.9·lo 保 / (lo, mid] 稳 / > mid 冲）保持同向。
    """
    province_row = (
        await session.execute(
            text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
            {"p": province_id},
        )
    ).fetchone()
    province_name = province_row[0] if province_row else None
    local_type = TYPE_TO_LOCAL_TYPE.get(type_id) if type_id is not None else None
    type_limited = type_id is not None and local_type is None

    empty = {
        "mode": mode,
        "value": value,
        "province_id": province_id,
        "province_name": province_name,
        "type_id": type_id,
        "type_name": TYPE_ID_NAMES.get(type_id) if type_id is not None else None,
        "type_limited": type_limited,
        "year": None,
        "total": 0,
        "counts": {"冲": 0, "稳": 0, "保": 0},
        "items": [],
        "truncated": False,
        "notes": [],
    }
    if province_name is None:
        empty["notes"] = ["省份投档模式未配置，无法反查"]
        return empty

    max_year = (
        await session.execute(
            text("SELECT MAX(year) FROM gaokao_score_special WHERE local_province_name = :prov"),
            {"prov": province_name},
        )
    ).scalar_one_or_none()
    if max_year is None:
        empty["notes"] = ["该省暂无专业分数线数据"]
        return empty

    # 年份缺省时从最新年起逐年回退（最多 3 年）：最新年可能因当年数据未发布
    # 或爬取中断而不完整，回退到首个能产出冲稳保结果的年份；显式指定年份不回退。
    if year is not None:
        year_candidates = [year]
    else:
        year_candidates = [y for y in range(max_year, max(1990, max_year - 3), -1)]

    # 候选：该省该年本科批专业分数线，每校每专业取一行（DISTINCT ON 防同年多批次重复）；
    # 分档（冲 → 稳 → 保，组内按线升序贴近考生水平）随年份循环执行，
    # 以便年份回退以“分档后有结果”为判据（最新年数据不完整时回退旧年）。
    items: list[dict] = []
    counts = {"冲": 0, "稳": 0, "保": 0}
    target_year: int | None = None
    for target_year in year_candidates:
        sql = (
            "SELECT DISTINCT ON (s.school_id, s.spname) "
            "s.school_id, c.name AS school_name, s.spname, s.year, s.min, s.min_section, "
            "s.sg_info, s.special_group, s.local_batch_name, s.zslx_name, "
            "c.province_name AS college_province, c.city_name, c.nature_name, "
            "c.f985, c.f211, c.dual_class_name "
            "FROM gaokao_score_special s "
            "JOIN gaokao_college c ON c.school_id = s.school_id "
            "WHERE s.local_province_name = :prov AND s.year = :yr "
            # 新高考省本科批次命名不含“本科”（如山东“普通类一段”、浙江“平行录取一段”），
            # 按 %本科% 过滤会整体漏掉；反选排除专科批/专科提前批/普通类二段。
            "AND (s.local_batch_name IS NULL OR "
            "     (s.local_batch_name NOT LIKE '%专科%' "
            "      AND s.local_batch_name NOT LIKE '%二段%')) "
            # 体育/艺术类 min 为综合分（如 1158），值域与普通文化分不同，
            # 混入会污染冲稳保分档，直接排除。
            "AND (s.local_type_name IS NULL "
            "     OR s.local_type_name NOT IN ('体育类', '艺术类')) "
        )
        params: dict = {"prov": province_name, "yr": target_year}
        if local_type:
            sql += "AND s.local_type_name = :lt "
            params["lt"] = local_type
        if mode == "score":
            sql += "AND s.min IS NOT NULL "
        else:
            sql += "AND s.min_section IS NOT NULL AND s.min_section > 0 "
        sql += "ORDER BY s.school_id, s.spname, s.year DESC, s.id"
        rows = (await session.execute(text(sql), params)).fetchall()
        items = []
        counts = {"冲": 0, "稳": 0, "保": 0}
        for r in rows:
            item = dict(r._mapping)
            if mode == "score":
                diff = round(float(item["min"]) - value, 1)
                if diff >= _RUSH_DIFF[1]:  # 线高于考生分 25+，希望渺茫
                    continue
                tag = "冲" if diff >= _RUSH_DIFF[0] else ("稳" if diff >= _STEADY_DIFF[0] else "保")
                item["diff"] = diff
            else:
                ratio = float(item["min_section"]) / value
                if ratio < _RUSH_RATIO[0]:
                    continue
                tag = (
                    "冲"
                    if ratio < _STEADY_RATIO[0]
                    else ("稳" if ratio < _STEADY_RATIO[1] else "保")
                )
                item["ratio"] = round(ratio, 2)
            item["tag"] = tag
            counts[tag] += 1
            items.append(item)
        if items or year is not None:
            break

    tag_order = {"冲": 0, "稳": 1, "保": 2}
    if mode == "score":
        items.sort(key=lambda it: (tag_order[it["tag"]], abs(it["diff"])))
    else:
        items.sort(key=lambda it: (tag_order[it["tag"]], abs(it["ratio"] - 1.0)))

    return {
        **empty,
        "year": target_year,
        "max_year": max_year,
        "total": sum(counts.values()),
        "counts": counts,
        "items": items[:_REVERSE_LIMIT],
        "truncated": len(items) > _REVERSE_LIMIT,
        "notes": ["科类区分数据不完整，反查未按文理过滤"] if type_limited else [],
    }
