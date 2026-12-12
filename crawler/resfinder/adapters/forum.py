"""国内论坛适配器：配置驱动 rss / page 双模式。

- mode=rss（默认，seed 五论坛均此模式）：委托 RssAdapter 解析公开 RSS；
- mode=page：公开列表页 httpx 拉取，config.link_pattern 匹配帖子链接，
  逐帖 trafilatura 抽正文 → linkparse（max_pages 上限，强限速）。
"""

import datetime as dt
import re
from collections.abc import AsyncIterator
from urllib.parse import urljoin

import trafilatura

from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.adapters.rss import RssAdapter
from crawler.resfinder.constants import ADAPTER_FORUM


class ForumAdapter(BaseResAdapter):
    adapter_type = ADAPTER_FORUM

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        mode = self.config.get("mode", "rss")
        if mode == "rss":
            rss = RssAdapter(
                self._client, self.config, delay=self._delay, max_retries=self._max_retries
            )
            async for raw in rss.fetch_items(since):
                yield raw
            return
        # mode=page：列表页 → 帖子链接 → 正文抽取
        page_url = self.config.get("page_url") or self.config.get("endpoint")
        pattern = self.config.get("link_pattern")
        if not page_url or not pattern:
            return
        max_pages = int(self.config.get("max_pages", 20))
        html = await self._get_text(page_url)
        links = list(dict.fromkeys(urljoin(page_url, m) for m in re.findall(pattern, html)))
        for link in links[:max_pages]:
            page_html = await self._get_text(link)
            text = trafilatura.extract(page_html) or ""
            if not text:
                continue
            title_m = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.S | re.I)
            yield {
                "title": (title_m.group(1).strip() if title_m else ""),
                "link": link,
                "summary": text,
                "content": "",
                "published": None,
            }

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        text = "\n".join(
            part for part in (raw.get("title"), raw.get("summary"), raw.get("content")) if part
        )
        return resources_from_text(
            text,
            title_hint=raw.get("title") or "",
            publish_time=raw.get("published"),
            raw_ref=raw.get("link") or "",
        )
