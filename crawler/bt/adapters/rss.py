"""RSS 订阅适配器：httpx 拉取 + feedparser 解析（MockTransport 可注入）。

- config.feed_url（或 endpoint）指向公开 feed；
- 增量：published/updated <= since 的条目跳过；
- magnet 可出现在 link / summary / content 任意位置（正则提取）；
- 无 magnet 时降级：Academic Torrents 详情 URL 提取 hash 构造 magnet，
  或 .torrent 文件 URL（官方发行版 RSS 形态，交给编排层下载解析）。
"""

import datetime as dt
import time
from collections.abc import AsyncIterator

import feedparser

from crawler.bt.adapters.base import BaseBtAdapter, BtItem, items_from_magnets
from crawler.bt.constants import ADAPTER_RSS
from crawler.bt.magnet import (
    build_magnet,
    extract_academic_hashes,
    extract_magnets,
    extract_torrent_urls,
)
from crawler.bt.normalize import clean_name


def _parsed_time(entry: dict) -> dt.datetime | None:
    """feedparser 的 *_parsed（UTC struct_time）-> aware datetime。"""
    for key in ("published_parsed", "updated_parsed"):
        value = entry.get(key)
        if isinstance(value, time.struct_time):
            return dt.datetime(*value[:6], tzinfo=dt.UTC)
    return None


class RssAdapter(BaseBtAdapter):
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

    def normalize(self, raw: dict) -> list[BtItem]:
        text = "\n".join(
            part
            for part in (raw.get("link"), raw.get("title"), raw.get("summary"), raw.get("content"))
            if part
        )
        title = clean_name(raw.get("title"))
        published = raw.get("published")
        raw_ref = (raw.get("link") or "")[:500]
        magnets = extract_magnets(text)
        if not magnets:
            # Academic Torrents 详情 URL 路径段即 v1 info hash
            magnets = [build_magnet(h) for h in extract_academic_hashes(text)]
        if magnets:
            return items_from_magnets(
                magnets, title_hint=title, publish_time=published, raw_ref=raw_ref
            )
        # .torrent 文件 URL：下载解析即得完整元数据，无需 DHT
        return [
            BtItem(
                title=title or url.rsplit("/", 1)[-1],
                magnet_uri="",
                publish_time=published,
                raw_ref=raw_ref or url[:500],
                torrent_url=url,
            )
            for url in extract_torrent_urls(text)
        ]
