"""管理端搜索预览 API：与公开搜索同引擎，默认绕过缓存，支持实时聚合开关对照。"""

from fastapi import APIRouter, Depends, Query

from crawler.api.deps import get_current_user
from crawler.resfinder.search_service import service

router = APIRouter(
    prefix="/api/v1/res/search",
    tags=["resfinder-search"],
    dependencies=[Depends(get_current_user)],
)


@router.get("")
async def search_preview(
    q: str = Query(min_length=1, max_length=100),
    platform: str | None = Query(default=None, max_length=16),
    category: str | None = Query(default=None, max_length=16),
    alive: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=50, ge=1, le=100),
    realtime: bool | None = None,
    use_cache: bool = False,
) -> dict:
    return await service.search(
        q,
        platform=platform,
        category=category,
        alive=alive,
        limit=limit,
        realtime=realtime,
        use_cache=use_cache,
    )
