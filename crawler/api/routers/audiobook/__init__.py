"""有声书平台 API 路由包：目录 / 版权中心 / 数据源注册中心。"""

from fastapi import APIRouter

from crawler.api.routers.audiobook.catalog import router as catalog_router
from crawler.api.routers.audiobook.licensing import router as licensing_router
from crawler.api.routers.audiobook.sources import router as sources_router

router = APIRouter()
router.include_router(sources_router)
router.include_router(catalog_router)
router.include_router(licensing_router)

__all__ = ["router"]
