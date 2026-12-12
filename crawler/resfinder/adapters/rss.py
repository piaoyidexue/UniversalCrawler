"""RSS 订阅适配器：httpx 拉取 + feedparser 解析（MockTransport 可注入）。

- config.feed_url（或 endpoint）指向公开 feed；
- 增量：published/updated <= since 的条目跳过（feed 通常新→旧排序）；
- 正文含 HTML 时链接正则仍可命中 href 内的分享 URL。
"""

import datetime as dt
import time
from collections.abc import AsyncIterator

import feedparser

from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_RSS


def _parsed_time(entry: dict) -> dt.datetime | None:
    """feedparser 的 *_parsed（UTC struct_time）-> aware datetime。"""
    for key in ("published_parsed", "updated_parsed"):
        value = entry.get(key)
        if isinstance(value, time.struct_time):
            return dt.datetime(*value[:6], tzinfo=dt.UTC)
    return None


class RssAdapter(BaseResAdapter):
    adapter_type = ADAPTER_RSS

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        feed_url = self.config.get("feed_url") or self.config.get("endpoint")
        if not feed_url:
            return
        xml = await self._get_text(feed_url)
        parsed = feedparser.parse(xml)
        for entry in parsed.entries:
            published = _parsed_time(entry)
            if since and published and published <= since:
                continue
            content = " ".join(
                block.get("value", "") for block in entry.get("content", []) if block.get("value")
            )
            yield {
                "title": entry.get("title", ""),
                "link": entry.get("link", ""),
                "summary": entry.get("summary", ""),
                "content": content,
                "published": published,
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
