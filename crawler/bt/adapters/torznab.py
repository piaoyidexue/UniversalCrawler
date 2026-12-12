"""Torznab/Newznab 兼容 API 适配器（Jackett 等公开索引代理的标准接口）。

- config.endpoint 指向 /api 端点，config.api_key 为站点密钥（secrets 建议经
  bt_source.config 由管理员配置，不落日志）；
- t=search 返回 RSS 2.0：magnet 在 enclosure url / link / comments 中；
- 无 magnet 时降级识别 .torrent enclosure（交给编排层下载解析）；
- 复用 feedparser 解析（避免自维护 XML 解析器），enclosure 走 entry.links。
"""

import datetime as dt
from collections.abc import AsyncIterator

import feedparser

from crawler.bt.adapters.base import BaseBtAdapter, BtItem, items_from_magnets
from crawler.bt.adapters.rss import _parsed_time
from crawler.bt.constants import ADAPTER_TORZNAB
from crawler.bt.magnet import extract_magnets, extract_torrent_urls
from crawler.bt.normalize import clean_name


class TorznabAdapter(BaseBtAdapter):
    adapter_type = ADAPTER_TORZNAB

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        endpoint = self.config.get("endpoint")
        if not endpoint:
            return
        params = {
            "t": "search",
            "q": self.config.get("query", ""),
            "limit": int(self.config.get("limit", 100)),
        }
        api_key = self.config.get("api_key")
        if api_key:
            params["apikey"] = api_key
        if self.config.get("categories"):
            params["cat"] = ",".join(str(c) for c in self.config["categories"])
        xml = await self._get_text(endpoint, params=params)
        parsed = feedparser.parse(xml)
        for entry in parsed.entries:
            published = _parsed_time(entry)
            if since and published and published <= since:
                continue
            enclosures = [
                link.get("href", "")
                for link in entry.get("links", [])
                if link.get("rel") == "enclosure" and link.get("href")
            ]
            yield {
                "title": entry.get("title", ""),
                "link": entry.get("link", ""),
                "summary": entry.get("summary", ""),
                "comments": entry.get("comments", ""),
                "enclosures": enclosures,
                "published": published,
            }

    def normalize(self, raw: dict) -> list[BtItem]:
        candidates = list(raw.get("enclosures") or [])
        candidates.append(raw.get("link") or "")
        text = "\n".join(
            part for part in (raw.get("summary"), raw.get("comments"), raw.get("title")) if part
        )
        magnets = [c for c in candidates if c.lower().startswith("magnet:?")]
        magnets.extend(extract_magnets(text))
        magnets = list(dict.fromkeys(magnets))
        if magnets:
            return items_from_magnets(
                magnets,
                title_hint=clean_name(raw.get("title")),
                publish_time=raw.get("published"),
                raw_ref=(raw.get("link") or raw.get("comments") or "")[:500],
            )
        # .torrent enclosure：下载解析即得完整元数据
        title = clean_name(raw.get("title"))
        raw_ref = (raw.get("link") or raw.get("comments") or "")[:500]
        return [
            BtItem(
                title=title or url.rsplit("/", 1)[-1],
                magnet_uri="",
                publish_time=raw.get("published"),
                raw_ref=raw_ref or url[:500],
                torrent_url=url,
            )
            for url in extract_torrent_urls("\n".join(candidates))
        ]
