"""Open Library 适配器：图书/作者/版本/封面书目元数据。

条款约束：官方明确 API 并非为第三方商业服务提供批量数据后端，
因此默认低频（请求间隔 >=1s）、小页数（max_pages 默认 5）、仅元数据，
查询默认 language:chi 聚焦中文书目。纯书目源：不产生 audiobook 行。
"""

import datetime as dt
from collections.abc import AsyncIterator

from crawler.audiobook.normalize import transform_open_library
from crawler.audiobook.sources.base import BaseAudiobookSource

_SEARCH_FIELDS = "key,title,author_name,language,isbn,publisher,first_publish_year,cover_i"


class OpenLibrarySource(BaseAudiobookSource):
    source_code = "open_library"

    BASE_URL = "https://openlibrary.org/search.json"

    async def fetch_books(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        query = self.policy.get("query", "language:chi")
        page_size = min(int(self.policy.get("page_size", 100)), 100)
        max_pages = int(self.policy.get("max_pages", 5))
        page = 1
        fetched = 0
        for _ in range(max_pages):
            params = {
                "q": query,
                "fields": _SEARCH_FIELDS,
                "limit": page_size,
                "page": page,
            }
            data = await self._get_json(self.BASE_URL, params)
            docs = data.get("docs") or []
            if not isinstance(docs, list) or not docs:
                return
            for doc in docs:
                if isinstance(doc, dict):
                    yield doc
            fetched += len(docs)
            num_found = data.get("numFound") or 0
            if len(docs) < page_size or (isinstance(num_found, int) and fetched >= num_found):
                return
            page += 1

    def normalize(self, raw: dict) -> dict | None:
        return transform_open_library(raw)

    async def get_source_detail(self, external_id: str) -> dict:
        # external_id 为 /works/OLxxxW 形态的 key
        key = external_id if external_id.startswith("/") else f"/works/{external_id}"
        return await self._get_json(f"https://openlibrary.org{key}.json")
