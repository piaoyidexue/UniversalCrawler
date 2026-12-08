"""志愿填报助手 API：诊断 / 推荐 / 证据链 / 组纯度 / 方案管理 / 导出 / 分享 / 招生政策。

除公开分享外全部要求 JWT 鉴权（get_current_user）。
"""

import asyncio
import logging
from io import BytesIO
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from crawler.advisor import diagnose as diagnose_mod
from crawler.advisor import purity as purity_mod
from crawler.advisor import recommend as recommend_mod
from crawler.advisor.constants import TYPE_ID_NAMES, TYPE_TO_LOCAL_TYPE
from crawler.advisor.plans import service
from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import (
    AdvisorDiagnoseRequest,
    AdvisorItemsAddRequest,
    AdvisorItemUpdate,
    AdvisorPlanCreate,
    AdvisorPlanUpdate,
    AdvisorProfileUpdate,
    MessageResponse,
)
from crawler.gaokao.policy_syncers import policy_service

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/advisor",
    tags=["advisor"],
    dependencies=[Depends(get_current_user)],
)

# 公开分享路由（不鉴权，独立注册）
share_router = APIRouter(prefix="/api/v1/advisor", tags=["advisor"])

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# 后台政策解析任务引用集合：防止 create_task 结果被 GC 回收（RUF006）
_policy_background_tasks: set[asyncio.Task] = set()


# ---- 元数据 ----


@router.get("/meta/province-modes")
async def province_modes(session: DbSession) -> list[dict]:
    """省份投档模式（seed 值，可后台修订）。"""
    rows = (
        await session.execute(
            text(
                "SELECT province_id, province_name, mode, volunteer_max, has_adjust "
                "FROM gaokao_province_mode ORDER BY province_id"
            )
        )
    ).fetchall()
    return [dict(r._mapping) for r in rows]


@router.get("/meta/type-options")
async def type_options(session: DbSession, province_id: int = Query(ge=1)) -> dict:
    """该省一分一段数据的科类/层次/批次选项（动态生成，命名走 TYPE_ID_NAMES）。"""
    rows = (
        await session.execute(
            text(
                "SELECT DISTINCT type_id, level_id, batch_name, year "
                "FROM gaokao_score_section "
                "WHERE province_id = :p AND total IS NOT NULL AND total <= 5000000 "
                "ORDER BY year DESC, type_id, level_id, batch_name"
            ),
            {"p": province_id},
        )
    ).fetchall()
    return {
        "province_id": province_id,
        "options": [
            {
                "type_id": r.type_id,
                "type_name": TYPE_ID_NAMES.get(r.type_id, f"科类{r.type_id}"),
                "level_id": r.level_id,
                "batch_name": r.batch_name,
                "year": r.year,
            }
            for r in rows
        ],
    }


# ---- 诊断与推荐 ----


@router.post("/diagnose")
async def diagnose(session: DbSession, body: AdvisorDiagnoseRequest) -> dict:
    """位次诊断：位次 / 百分位 / 等位分 / 标杆院校。"""
    return await diagnose_mod.diagnose(
        session,
        province_id=body.province_id,
        type_id=body.type_id,
        level_id=body.level_id,
        score=body.score,
        batch_name=body.batch_name,
    )


@router.get("/recommend")
async def recommend(
    session: DbSession,
    province_id: int = Query(ge=1),
    type_id: int = Query(ge=1),
    rank: int = Query(ge=1, description="诊断位次"),
    tags: str | None = Query(default=None, description="标签过滤，逗号分隔"),
    keyword: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    """冲稳保推荐池（选科硬屏蔽自动读防雷档案三科）。"""
    tag_set = {t.strip() for t in tags.split(",") if t.strip()} if tags else set()
    profile = await service.get_profile()
    subjects = {
        s for s in (profile.get("subject1"), profile.get("subject2"), profile.get("subject3")) if s
    }
    return await recommend_mod.recommend(
        session,
        province_id=province_id,
        type_id=type_id,
        rank=rank,
        tags=tag_set,
        keyword=keyword,
        user_subjects=subjects or None,
        page=page,
        page_size=page_size,
    )


@router.get("/colleges/{school_id}/evidence")
async def evidence(
    session: DbSession,
    school_id: int,
    province_id: int = Query(ge=1),
    type_id: int = Query(ge=1),
) -> dict:
    """院校证据链：近 3 年位次数组 + 大小年标注。"""
    result = await recommend_mod.college_evidence(
        session, school_id=school_id, province_id=province_id, type_id=type_id
    )
    if result is None:
        raise HTTPException(status_code=404, detail="院校在该省暂无投档线数据")
    return result


@router.get("/colleges/{school_id}/group-purity")
async def group_purity(
    session: DbSession,
    school_id: int,
    province_id: int = Query(ge=1),
    year: int | None = Query(default=None),
) -> dict:
    """专业组纯度：组内王牌/冷门占比（防雷）。"""
    province_name = (
        await session.execute(
            text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
            {"p": province_id},
        )
    ).scalar_one_or_none()
    if province_name is None:
        raise HTTPException(status_code=404, detail="省份投档模式未配置")
    return await purity_mod.group_purity(session, school_id, province_name, year)


@router.get("/colleges/{school_id}/majors")
async def school_majors(
    session: DbSession,
    school_id: int,
    province_id: int = Query(ge=1),
    type_id: int = Query(ge=1),
    year: int | None = Query(default=None, description="指定年份（缺省取该省科类最新年）"),
) -> dict:
    """院校招生专业双源查询：score_special 分数线源优先，college_special 目录兜底。

    响应 {items, source, total}：source="score" 时含位次/选科要求，
    source="catalog" 时含学制/特色/学科评估等目录信息（无位次/选科）。
    """
    province_name = (
        await session.execute(
            text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
            {"p": province_id},
        )
    ).scalar_one_or_none()
    local_type = TYPE_TO_LOCAL_TYPE.get(type_id)

    # 1) 分数线源：该省（科类）最新年专业分数线（spname/special_group/min_section/sg_info）
    if province_name is not None:
        params: dict = {"sid": school_id, "prov": province_name}
        type_sql = ""
        if local_type:
            type_sql = "AND local_type_name = :lt"
            params["lt"] = local_type
        if year is not None:
            year_sql = "AND year = :yr"
            params["yr"] = year
        else:
            year_sql = (
                "AND year = (SELECT MAX(year) FROM gaokao_score_special "
                "WHERE school_id = :sid AND local_province_name = :prov "
                f"{type_sql})"
            )
        rows = (
            await session.execute(
                text(
                    "SELECT spname, special_group, min_section, sg_info, sg_sxk, "
                    "special_id, year "
                    "FROM gaokao_score_special "
                    "WHERE school_id = :sid AND local_province_name = :prov "
                    f"{type_sql} {year_sql} "
                    "ORDER BY min_section NULLS LAST, spname"
                ),
                params,
            )
        ).fetchall()
        if rows:
            items = [dict(r._mapping) | {"source": "score"} for r in rows]
            return {
                "school_id": school_id,
                "source": "score",
                "year": rows[0]._mapping["year"],
                "items": items,
                "total": len(items),
            }

    # 2) 目录兜底：开设专业目录（按 special_id 取最新年，无位次/选科）
    params = {"sid": school_id}
    year_sql = ""
    if year is not None:
        year_sql = "AND (year IS NULL OR year = :yr)"
        params["yr"] = year
    rows = (
        await session.execute(
            text(
                "SELECT DISTINCT ON (special_id) special_id, special_name, limit_year, "
                "nation_feature, province_feature, is_important, nation_first_class, "
                "xueke_rank, xueke_rank_score, ruanke_rank, ruanke_level, "
                "level2_name, level3_name, code, year "
                "FROM gaokao_college_special WHERE school_id = :sid "
                f"{year_sql} ORDER BY special_id, year DESC"
            ),
            params,
        )
    ).fetchall()
    items = [dict(r._mapping) | {"source": "catalog"} for r in rows]
    return {
        "school_id": school_id,
        "source": "catalog",
        "note": "该省科类暂无专业分数线数据，展示开设专业目录（无位次/选科要求）",
        "items": items,
        "total": len(items),
    }


# ---- 防雷档案 ----


@router.get("/profile")
async def get_profile() -> dict:
    """防雷档案（单行）。"""
    return await service.get_profile()


@router.put("/profile")
async def update_profile(body: AdvisorProfileUpdate) -> dict:
    """更新防雷档案（仅更新非空字段）。"""
    return await service.update_profile(body.model_dump(exclude_none=True))


# ---- 方案管理 ----


@router.get("/plans")
async def list_plans() -> list[dict]:
    return await service.list_plans()


@router.post("/plans", status_code=201)
async def create_plan(body: AdvisorPlanCreate) -> dict:
    return await service.create_plan(body.model_dump())


@router.get("/plans/{plan_id}")
async def get_plan(plan_id: int) -> dict:
    return await service.get_plan(plan_id)


@router.put("/plans/{plan_id}")
async def update_plan(plan_id: int, body: AdvisorPlanUpdate) -> dict:
    return await service.update_plan(plan_id, body.model_dump(exclude_none=True))


@router.delete("/plans/{plan_id}", status_code=204)
async def delete_plan(plan_id: int) -> None:
    await service.delete_plan(plan_id)


@router.post("/plans/{plan_id}/items", status_code=201)
async def add_items(plan_id: int, body: AdvisorItemsAddRequest) -> list[dict]:
    return await service.add_items(plan_id, [item.model_dump() for item in body.items])


@router.put("/plans/{plan_id}/items/{item_id}")
async def update_item(plan_id: int, item_id: int, body: AdvisorItemUpdate) -> dict:
    return await service.update_item(plan_id, item_id, body.model_dump(exclude_none=True))


@router.delete("/plans/{plan_id}/items/{item_id}", status_code=204)
async def delete_item(plan_id: int, item_id: int) -> None:
    await service.delete_item(plan_id, item_id)


@router.post("/plans/{plan_id}/sort")
async def sort_plan(plan_id: int) -> dict:
    """一键理顺：按位次升序重排志愿顺序。"""
    return await service.sort_plan(plan_id)


@router.get("/plans/{plan_id}/health")
async def plan_health(plan_id: int) -> dict:
    """志愿表体检。"""
    return await service.health(plan_id)


@router.get("/plans/{plan_id}/simulate")
async def simulate_plan(plan_id: int) -> dict:
    """投档模拟（参考口径，非官方投档系统复刻）：预测首个出档志愿。"""
    return await service.simulate_plan(plan_id)


@router.get("/plans/{plan_id}/export")
async def export_plan(plan_id: int) -> StreamingResponse:
    """官方格式导出（xlsx）。"""
    content, filename = await service.export_plan(plan_id)
    encoded = quote(filename)
    return StreamingResponse(
        BytesIO(content),
        media_type=_XLSX_MIME,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.post("/plans/{plan_id}/share")
async def create_share(plan_id: int) -> dict:
    """生成分享 token（可重复调用刷新）。"""
    token = await service.create_share(plan_id)
    return {"token": token, "url": f"/share/plan/{token}"}


# ---- 公开分享（不鉴权）----


@share_router.get("/share/plan/{token}")
async def shared_plan(token: str) -> dict:
    """公开只读分享页数据。"""
    result = await service.get_shared_plan(token)
    if result is None:
        raise HTTPException(status_code=404, detail="分享链接不存在或已失效")
    return result


# ---- 招生政策 ----

_POLICY_RULE_COLS = (
    "id, school_id, province_id, policy_type, policy_name, effective_year, "
    "rule_key, rule_content, source_document_id, confidence, review_status, "
    "created_at, updated_at"
)
_POLICY_DOC_COLS = (
    "id, source_id, url, title, doc_type, school_id, news_type, effective_year, "
    "publish_date, file_hash, origin_page_id, fetched_at"
)
_POLICY_SOURCE_COLS = "id, name, url, source_level, source_type, province_id, school_id, note"


@router.get("/policy/sources")
async def policy_sources(session: DbSession) -> list[dict]:
    """政策来源目录（迁移 0009 seed：国家级 + 31 省考试院）。"""
    rows = (
        await session.execute(
            text(f"SELECT {_POLICY_SOURCE_COLS} FROM gaokao_policy_source ORDER BY id")
        )
    ).fetchall()
    return [dict(r._mapping) for r in rows]


@router.get("/policy/rules")
async def policy_rules(
    session: DbSession,
    school_id: int | None = Query(default=None, description="院校 id"),
    province_id: int | None = Query(default=None, description="省份 id"),
    policy_type: str | None = Query(default=None, description="规则类型"),
    year: int | None = Query(default=None, description="生效年份"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    """结构化规则浏览（含原文引用 quote 与溯源 document id）。"""
    where: list[str] = []
    params: dict = {}
    if school_id is not None:
        where.append("school_id = :sid")
        params["sid"] = school_id
    if province_id is not None:
        where.append("province_id = :pid")
        params["pid"] = province_id
    if policy_type:
        where.append("policy_type = :pt")
        params["pt"] = policy_type
    if year is not None:
        where.append("(effective_year IS NULL OR effective_year = :yr)")
        params["yr"] = year
    where_sql = " AND ".join(where) if where else "1 = 1"
    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM gaokao_policy_rule WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_POLICY_RULE_COLS} FROM gaokao_policy_rule "
                f"WHERE {where_sql} ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return {
        "items": [dict(r._mapping) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/policy/documents")
async def policy_documents(
    session: DbSession,
    school_id: int | None = Query(default=None, description="院校 id"),
    news_type: str | None = Query(default=None, description="新闻类型（68002 章程等）"),
    keyword: str | None = Query(default=None, max_length=100, description="标题关键词"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    """政策文档浏览（溯源：origin_page_id 指向 crawl_page_content）。"""
    where: list[str] = []
    params: dict = {}
    if school_id is not None:
        where.append("school_id = :sid")
        params["sid"] = school_id
    if news_type:
        where.append("news_type = :nt")
        params["nt"] = news_type
    if keyword:
        where.append("title ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    where_sql = " AND ".join(where) if where else "1 = 1"
    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM gaokao_policy_document WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_POLICY_DOC_COLS} FROM gaokao_policy_document "
                f"WHERE {where_sql} ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return {
        "items": [dict(r._mapping) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/policy/sync", response_model=MessageResponse, status_code=202)
async def trigger_policy_sync() -> MessageResponse:
    """触发存量政策解析（后台执行，运行中重复触发返 409）。"""
    if policy_service.is_running:
        raise HTTPException(status_code=409, detail="policy sync already running")
    task = asyncio.create_task(_run_policy_sync_background("policy_manual"))
    _policy_background_tasks.add(task)
    task.add_done_callback(_policy_background_tasks.discard)
    return MessageResponse(message="policy sync started")


async def _run_policy_sync_background(trigger: str) -> None:
    """后台执行存量政策解析，异常仅记录日志（作业表已落 failed 状态）。"""
    try:
        await policy_service.run_sync(trigger)
    except Exception:
        logger.exception("background policy sync aborted")
