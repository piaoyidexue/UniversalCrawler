"""LibriVox 官方 API 适配器：公版作品朗读录音目录与元数据。

官方接口 https://librivox.org/api/feed/audiobooks 支持 title/author/genre/since/
limit/offset/extended 参数。内容虽为公版朗读，进入商业播放前仍须逐条核验
原作、朗读录音与相关地域权利（入库一律 UNKNOWN，走审核流程）。
"""

import datetime as dt
import logging
from collections.abc import AsyncIterator

import httpx

from crawler.audiobook.normalize import transform_librivox
from crawler.audiobook.sources.base import BaseAudiobookSource

logger = logging.getLogger(__name__)


class LibriVoxSource(BaseAudiobookSource):
    source_code = "librivox"

    BASE_URL = "https://librivox.org/api/feed/audiobooks"

    async def fetch_books(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        page_size = min(int(self.policy.get("page_size", 50)), 500)
        max_pages = int(self.policy.get("max_pages", 20))
        offset = 0
        for _ in range(max_pages):
            params: dict = {
                "format": "json",
                "extended": "1",
                "limit": page_size,
                "offset": offset,
            }
            # 增量：since 为 Unix 时间戳（读 ab_resource_source.last_crawl_at）
            incremental = since is not None and self.policy.get("incremental", True)
            if incremental:
                params["since"] = int(since.timestamp())
            try:
                data = await self._get_json(self.BASE_URL, params)
            except httpx.HTTPStatusError as exc:
                # 实测：since 窗口内无新条目时官方 API 返回 404，视为空页而非故障
                if incremental and exc.response.status_code == 404:
                    logger.info("librivox incremental window empty (404), nothing to collect")
                    return
                raise
            books = data.get("books") or []
            if not isinstance(books, list) or not books:
                return
            for book in books:
                if isinstance(book, dict):
                    yield book
            if len(books) < page_size:
                return
            offset += page_size

    def normalize(self, raw: dict) -> dict | None:
        return transform_librivox(raw)

    async def get_source_detail(self, external_id: str) -> dict:
        data = await self._get_json(
            self.BASE_URL, {"format": "json", "extended": "1", "id": external_id}
        )
        books = data.get("books") or []
        return books[0] if books and isinstance(books[0], dict) else {}
