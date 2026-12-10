"""Google Books API 适配器：补充 ISBN、作者、出版社、封面等书目元数据。

volumes 检索接口按 collection_policy.queries 逐查询词分页拉取，
langRestrict 默认 zh（平台定位中文内容）。GOOGLE_BOOKS_API_KEY 可选，
缺省走匿名配额。纯书目源：不产生 audiobook 行。
"""

import datetime as dt
from collections.abc import AsyncIterator

from crawler.audiobook.constants import DEFAULT_GOOGLE_BOOKS_QUERIES
from crawler.audiobook.normalize import transform_google_books
from crawler.audiobook.sources.base import BaseAudiobookSource
from crawler.core.config import settings


class GoogleBooksSource(BaseAudiobookSource):
    source_code = "google_books"

    BASE_URL = "https://www.googleapis.com/books/v1/volumes"

    async def fetch_books(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        queries = self.policy.get("queries") or list(DEFAULT_GOOGLE_BOOKS_QUERIES)
        page_size = min(int(self.policy.get("page_size", 40)), 40)
        max_pages = int(self.policy.get("max_pages", 3))
        lang = self.policy.get("lang_restrict", "zh")
        for query in queries:
            start = 0
            for _ in range(max_pages):
                params: dict = {
                    "q": query,
                    "startIndex": start,
                    "maxResults": page_size,
                }
                if lang:
                    params["langRestrict"] = lang
                if settings.google_books_api_key:
                    params["key"] = settings.google_books_api_key
                data = await self._get_json(self.BASE_URL, params)
                items = data.get("items") or []
                if not isinstance(items, list) or not items:
                    break
                for item in items:
                    if isinstance(item, dict):
                        yield item
                total = data.get("totalItems") or 0
                start += len(items)
                if len(items) < page_size or (isinstance(total, int) and start >= total):
                    break

    def normalize(self, raw: dict) -> dict | None:
        return transform_google_books(raw)

    async def get_source_detail(self, external_id: str) -> dict:
        params: dict = {}
        if settings.google_books_api_key:
            params["key"] = settings.google_books_api_key
        return await self._get_json(f"{self.BASE_URL}/{external_id}", params or None)
