"""静态内容库 API（advisor P1）：专业百科 / 职业反推 / 生活标签。

全部只读查询 + JWT 鉴权（get_current_user），数据源为三张 seed 表
（gaokao_major_wiki / gaokao_career / gaokao_life_tag）。
"""

from fastapi import APIRouter, Depends, HTTPException, Query

from crawler.advisor import encyclopedia
from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import LifeTagMatchRequest

router = APIRouter(
    prefix="/api/v1/library",
    tags=["library"],
    dependencies=[Depends(get_current_user)],
)


# ---- 专业百科 ----


@router.get("/majors")
async def majors(
    session: DbSession,
    category: str | None = Query(default=None, max_length=50, description="门类筛选"),
    keyword: str | None = Query(default=None, max_length=50, description="专业名关键词"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    """专业百科列表（含门类统计）。"""
    return await encyclopedia.list_majors(
        session, category=category, keyword=keyword, page=page, page_size=page_size
    )


@router.get("/majors/{name}")
async def major_detail(session: DbSession, name: str) -> dict:
    """专业百科详情（百科 + 开设院校数 + 相关职业 + 特质标签）。"""
    result = await encyclopedia.get_major(session, name)
    if result is None:
        raise HTTPException(status_code=404, detail="专业百科不存在")
    return result


@router.get("/majors/{name}/colleges")
async def major_colleges(
    session: DbSession,
    name: str,
    province_id: int | None = Query(default=None, ge=1, description="按省份过滤"),
) -> dict:
    """专业开设院校（special_id 匹配不到返回空列表）。"""
    wiki = await encyclopedia.get_major(session, name)
    if wiki is None:
        raise HTTPException(status_code=404, detail="专业百科不存在")
    return await encyclopedia.major_colleges(session, name, province_id=province_id)


# ---- 职业反推 ----


@router.get("/careers")
async def careers(
    session: DbSession,
    category: str | None = Query(default=None, max_length=50, description="职业大类筛选"),
) -> dict:
    """职业列表（含大类统计与各职业匹配专业数）。"""
    return await encyclopedia.list_careers(session, category=category)


@router.get("/careers/{name}")
async def career_detail(session: DbSession, name: str) -> dict:
    """职业详情：描述 + 相关专业（附百科摘要，按推荐优先级排序）。"""
    result = await encyclopedia.get_career(session, name)
    if result is None:
        raise HTTPException(status_code=404, detail="职业不存在")
    return result


# ---- 生活标签 ----


@router.get("/life-tags")
async def life_tags(session: DbSession) -> list[dict]:
    """生活标签列表（含各标签匹配的专业数）。"""
    return await encyclopedia.list_life_tags(session)


@router.post("/life-tags/match")
async def match_life_tags(session: DbSession, body: LifeTagMatchRequest) -> dict:
    """多选标签匹配：按命中标签数降序返回专业列表。"""
    return await encyclopedia.match_life_tags(session, body.keys)
