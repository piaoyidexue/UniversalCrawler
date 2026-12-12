"""开放资源库适配器：官方开放 API → platform=direct 官方页链接。

engine：archive / gutendex / zenodo / huggingface / commons / openculture_rss。
全部为官方开放接口（默认启用渠道），只索引官方详情页链接，不碰文件。
"""

import datetime as dt
from collections.abc import AsyncIterator

from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource
from crawler.resfinder.adapters.rss import RssAdapter
from crawler.resfinder.constants import ADAPTER_OPEN_LIBRARY

# Wikimedia 要求声明式 UA（默认 python-httpx UA 会被 403 拒绝）
_COMMONS_UA = "UniversalCrawler/1.0 (resource discovery; respectful rate-limited bot)"


def _direct(
    title: str, url: str, category: str, publish: dt.datetime | None, raw_ref: str = ""
) -> UnifiedResource:
    return UnifiedResource(
        title=title[:500] or "未命名资源",
        platform="direct",
        share_url=url,
        access_code=None,
        category=category,
        publish_time=publish,
        raw_ref=raw_ref or url,
    )


def _parse_date(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)
    except ValueError:
        return None


class OpenLibraryAdapter(BaseResAdapter):
    adapter_type = ADAPTER_OPEN_LIBRARY

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        engine = self.config.get("engine", "")
        endpoint = self.config.get("endpoint")
        if not endpoint:
            return
        if engine == "archive":
            rows = int(self.config.get("rows", 50))
            for page in range(1, int(self.config.get("max_pages", 4)) + 1):
                data = await self._get_json(
                    endpoint,
                    {
                        "q": self.config.get("query", ""),
                        "fl[]": ["identifier", "title", "mediatype", "date"],
                        "rows": rows,
                        "page": page,
                        "output": "json",
                    },
                )
                docs = (
                    ((data.get("response") or {}).get("docs") or [])
                    if isinstance(data, dict)
                    else []
                )
                for doc in docs:
                    yield {"engine": engine, **doc}
                if len(docs) < rows:
                    break
        elif engine == "gutendex":
            url = endpoint
            params: dict | None = {"languages": self.config.get("languages", "zh")}
            for _ in range(int(self.config.get("max_pages", 3))):
                data = await self._get_json(url, params)
                results = data.get("results") or [] if isinstance(data, dict) else []
                for book in results:
                    yield {"engine": engine, **book}
                next_url = data.get("next") if isinstance(data, dict) else None
                if not next_url or not results:
                    break
                url, params = next_url, None  # next 已带全部参数
        elif engine == "zenodo":
            size = int(self.config.get("size", 50))
            for page in range(1, int(self.config.get("max_pages", 2)) + 1):
                data = await self._get_json(
                    endpoint, {"q": self.config.get("query", ""), "size": size, "page": page}
                )
                hits = (
                    ((data.get("hits") or {}).get("hits") or []) if isinstance(data, dict) else []
                )
                for hit in hits:
                    yield {"engine": engine, **hit}
                if len(hits) < size:
                    break
        elif engine == "huggingface":
            data = await self._get_json(
                endpoint,
                {"search": self.config.get("search", ""), "limit": self.config.get("limit", 50)},
            )
            for ds in data if isinstance(data, list) else []:
                yield {"engine": engine, **ds}
        elif engine == "commons":
            data = await self._get_json(
                endpoint,
                {
                    "action": "query",
                    "list": "search",
                    "srsearch": self.config.get("query", ""),
                    "srnamespace": 6,
                    "srlimit": self.config.get("limit", 50),
                    "format": "json",
                },
                headers={"User-Agent": _COMMONS_UA},
            )
            search = (
                ((data.get("query") or {}).get("search") or []) if isinstance(data, dict) else []
            )
            for item in search:
                yield {"engine": engine, **item}
        elif engine == "openculture_rss":
            rss = RssAdapter(
                self._client,
                {"feed_url": endpoint},
                delay=self._delay,
                max_retries=self._max_retries,
            )
            async for raw in rss.fetch_items(since):
                yield {"engine": engine, **raw}
        else:
            raise RuntimeError(f"unknown open library engine: {engine}")

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        engine = raw.get("engine")
        if engine == "archive":
            identifier = raw.get("identifier")
            if not identifier:
                return []
            category = {"audio": "音频", "texts": "电子书"}.get(raw.get("mediatype", ""), "其他")
            title = raw.get("title") or identifier
            if isinstance(title, list):
                title = title[0]
            return [
                _direct(
                    title,
                    f"https://archive.org/details/{identifier}",
                    category,
                    _parse_date(raw.get("date")),
                )
            ]
        if engine == "gutendex":
            book_id = raw.get("id")
            if not book_id:
                return []
            return [
                _direct(
                    raw.get("title") or str(book_id),
                    f"https://www.gutenberg.org/ebooks/{book_id}",
                    "电子书",
                    None,
                )
            ]
        if engine == "zenodo":
            record_id = raw.get("id")
            metadata = raw.get("metadata") or {}
            if not record_id:
                return []
            return [
                _direct(
                    metadata.get("title") or str(record_id),
                    f"https://zenodo.org/records/{record_id}",
                    "其他",
                    _parse_date(metadata.get("publication_date")),
                )
            ]
        if engine == "huggingface":
            ds_id = raw.get("id")
            if not ds_id:
                return []
            return [
                _direct(
                    ds_id,
                    f"https://huggingface.co/datasets/{ds_id}",
                    "其他",
                    _parse_date(raw.get("lastModified")),
                )
            ]
        if engine == "commons":
            title = raw.get("title")
            if not title:
                return []
            page = title.replace(" ", "_")
            return [
                _direct(
                    title,
                    f"https://commons.wikimedia.org/wiki/{page}",
                    "其他",
                    _parse_date(raw.get("timestamp")),
                )
            ]
        if engine == "openculture_rss":
            link = raw.get("link")
            if not link:
                return []
            return [_direct(raw.get("title") or link, link, "其他", raw.get("published"))]
        return []
