"""资源发现管理路由包（res_*，Bearer 鉴权）。"""

from fastapi import APIRouter

from crawler.api.routers.resfinder.config import router as config_router
from crawler.api.routers.resfinder.resources import router as resources_router
from crawler.api.routers.resfinder.search import router as search_router
from crawler.api.routers.resfinder.sources import router as sources_router
from crawler.api.routers.resfinder.takedowns import router as takedowns_router

router = APIRouter()
router.include_router(sources_router)
router.include_router(resources_router)
router.include_router(takedowns_router)
router.include_router(config_router)
router.include_router(search_router)

__all__ = ["router"]
