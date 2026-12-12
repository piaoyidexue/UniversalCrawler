"""博客/资源站适配器：sitemap.xml 发现 + trafilatura 正文抽取 → linkparse。

- config.sitemap_url（或 endpoint）；支持一层 sitemap index 嵌套；
- lastmod 存在时按新→旧排序并做 since 增量过滤；
- 每轮最多抓 max_pages 篇文章页（限速由基类保证）。
"""

import datetime as dt
import re
from collections.abc import AsyncIterator
from xml.etree import ElementTree

import trafilatura

from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_BLOG

_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def _parse_sitemap(xml: str) -> list[tuple[str, str | None]]:
    """返回 [(loc, lastmod)]；sitemap index 返回子 sitemap 列表（loc 以 .xml 结尾）。"""
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return []
    out: list[tuple[str, str | None]] = []
    for node in root.findall("sm:url", _NS) + root.findall("sm:sitemap", _NS):
        loc = node.findtext("sm:loc", default="", namespaces=_NS).strip()
        lastmod = node.findtext("sm:lastmod", default=None, namespaces=_NS)
        if loc:
            out.append((loc, lastmod))
    return out


class BlogAdapter(BaseResAdapter):
    adapter_type = ADAPTER_BLOG

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        sitemap_url = self.config.get("sitemap_url") or self.config.get("endpoint")
        if not sitemap_url:
            return
        max_pages = int(self.config.get("max_pages", 20))
        entries = _parse_sitemap(await self._get_text(sitemap_url))
        # 一层 sitemap index：展开子 sitemap（只取第一个，控制请求量）
        if entries and all(loc.endswith(".xml") for loc, _ in entries):
            entries = _parse_sitemap(await self._get_text(entries[0][0]))
        # lastmod 新→旧
        entries.sort(key=lambda e: e[1] or "", reverse=True)
        fetched = 0
        for loc, lastmod in entries:
            if fetched >= max_pages:
                break
            if loc.endswith(".xml"):
                continue
            publish = None
            if lastmod:
                try:
                    publish = dt.datetime.fromisoformat(lastmod.replace("Z", "+00:00"))
                    if publish.tzinfo is None:
                        publish = publish.replace(tzinfo=dt.UTC)
                except ValueError:
                    publish = None
            if since and publish and publish <= since:
                continue
            html = await self._get_text(loc)
            fetched += 1
            text = trafilatura.extract(html) or ""
            if not text:
                continue
            title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
            yield {
                "url": loc,
                "title": title_m.group(1).strip() if title_m else "",
                "text": text,
                "published": publish,
            }

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        return resources_from_text(
            raw.get("text", ""),
            title_hint=raw.get("title") or "",
            publish_time=raw.get("published"),
            raw_ref=raw.get("url") or "",
        )
