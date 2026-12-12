"""搜索引擎适配器：Brave / Google CSE 官方 API + 百度 SERP best-effort。

- brave：X-Subscription-Token（RES_BRAVE_KEY），web.results；
- google_cse：key（RES_GOOGLE_CSE_KEY）+ cx（config.cx，启用前必填）；
- baidu_serp：无官方 API，公开 SERP HTML 直接跑 linkparse（默认禁用、
  三倍限速间隔）；结果链接多为跳转页，仅提取文案中直露的分享 URL。
"""

import datetime as dt
from collections.abc import AsyncIterator

from crawler.core.config import settings
from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_SEARCH_ENGINE


class SearchEngineAdapter(BaseResAdapter):
    adapter_type = ADAPTER_SEARCH_ENGINE

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        engine = self.config.get("engine", "")
        endpoint = self.config.get("endpoint")
        queries = self.config.get("queries") or []
        if not endpoint or not queries:
            return
        if engine == "brave":
            if not settings.res_brave_key:
                raise RuntimeError("Brave credentials missing (RES_BRAVE_KEY)")
            headers = {
                "X-Subscription-Token": settings.res_brave_key,
                "Accept": "application/json",
            }
            for query in queries:
                data = await self._get_json(endpoint, {"q": query, "count": 20}, headers)
                web = (data.get("web") or {}) if isinstance(data, dict) else {}
                for item in web.get("results") or []:
                    yield {
                        "title": item.get("title", ""),
                        "url": item.get("url", ""),
                        "description": item.get("description", ""),
                    }
        elif engine == "google_cse":
            cx = self.config.get("cx")
            if not settings.res_google_cse_key or not cx:
                raise RuntimeError(
                    "Google CSE credentials missing (RES_GOOGLE_CSE_KEY + config.cx)"
                )
            for query in queries:
                data = await self._get_json(
                    endpoint, {"key": settings.res_google_cse_key, "cx": cx, "q": query, "num": 10}
                )
                items = data.get("items") or [] if isinstance(data, dict) else []
                for item in items:
                    yield {
                        "title": item.get("title", ""),
                        "url": item.get("link", ""),
                        "description": item.get("snippet", ""),
                    }
        elif engine == "baidu_serp":
            # best-effort：三倍限速间隔，HTML 直跑 linkparse
            self._delay = max(self._delay, settings.res_collect_delay * 3)
            for query in queries:
                html = await self._get_text(
                    endpoint,
                    {"wd": query},
                    {"User-Agent": "Mozilla/5.0 (compatible; UniversalCrawler/1.0)"},
                )
                yield {"title": query, "url": endpoint, "description": html}
        else:
            raise RuntimeError(f"unknown search engine: {engine}")

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        text = "\n".join(
            part for part in (raw.get("title"), raw.get("description"), raw.get("url")) if part
        )
        return resources_from_text(
            text,
            title_hint=raw.get("title") or "",
            raw_ref=raw.get("url") or "",
        )
