"""网盘官方分享页解析器：公开元数据 + 有效性判定（兼探活探针）。

- probe(share_url, platform) 为探活入口（resfinder_worker 周期调用）：
  dead 标记命中 → dead；HTTP 404/410 → dead；
  alive 标记命中 → alive；其余（SPA 空壳/无法判定）→ unknown（保守不误杀）；
- 只解析公开分享页，不登录、不下载文件；按平台限速由基类保证。
"""

import datetime as dt
import re
from collections.abc import AsyncIterator

import httpx

from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource
from crawler.resfinder.constants import (
    ADAPTER_NETDISK_OFFICIAL,
    ALIVE_ALIVE,
    ALIVE_DEAD,
    ALIVE_UNKNOWN,
)
from crawler.resfinder.linkparse import classify_platform

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)

# 各平台失效文案标记（命中即 dead）
_DEAD_MARKERS: dict[str, list[str]] = {
    "baidu": ["啊哦，你来晚了", "分享的文件已经被取消", "你访问的页面不存在", "分享已过期"],
    "quark": ["分享地址已失效", "文件已被取消", "分享已过期", "链接已失效"],
    "alipan": ["分享已失效", "来晚了，分享已失效", "分享链接已取消"],
    "115": ["分享已取消", "链接已失效", "分享的链接不存在"],
    "xunlei": ["分享已失效", "链接不存在", "分享已取消"],
    "uc": ["分享地址已失效", "分享已过期", "链接已失效"],
    "tianyi": ["分享已过期", "分享已被取消", "链接不存在", "访问的页面不存在"],
    "123": ["分享链接已失效", "分享已取消", "链接不存在"],
    "cmcc": ["分享已失效", "链接已过期", "分享不存在"],
}

# 有效分享页标记（命中才判 alive，避免 SPA 空壳误判）
_ALIVE_MARKERS: dict[str, list[str]] = {
    "baidu": ["share-title", "文件名", "setMeta", "shareData"],
    "quark": ["share-title", "fileName", "file_name"],
    "alipan": ["share-name", "file_name", "shareTitle"],
    "115": ["file_name", "分享文件"],
    "xunlei": ["fileName", "file_name"],
    "uc": ["fileName", "file_name"],
    "tianyi": ["fileName", "shareName", "文件列表"],
    "123": ["fileName", "file_name", "shareName"],
    "cmcc": ["fileName", "file_name", "shareName"],
}


class NetdiskOfficialAdapter(BaseResAdapter):
    adapter_type = ADAPTER_NETDISK_OFFICIAL

    async def probe(self, share_url: str, platform: str) -> dict:
        """返回 {alive_status, title, http_status}；网络异常向上抛由作业计数。"""
        try:
            resp = await self._request(
                "GET", share_url, headers={"User-Agent": "Mozilla/5.0 UniversalCrawler/1.0"}
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (404, 410):
                return {"alive_status": ALIVE_DEAD, "title": None, "http_status": 404}
            raise
        html = resp.text
        title_m = _TITLE_RE.search(html)
        title = title_m.group(1).strip() if title_m else None
        for marker in _DEAD_MARKERS.get(platform, []):
            if marker in html:
                return {"alive_status": ALIVE_DEAD, "title": title, "http_status": 200}
        for marker in _ALIVE_MARKERS.get(platform, []):
            if marker in html:
                return {"alive_status": ALIVE_ALIVE, "title": title, "http_status": 200}
        return {"alive_status": ALIVE_UNKNOWN, "title": title, "http_status": 200}

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        """解析器无发现职责：仅当 config.share_urls 显式给出时解析（管理台调试用）。"""
        for url in self.config.get("share_urls") or []:
            platform = classify_platform(url)
            result = await self.probe(url, platform)
            yield {"url": url, "platform": platform, **result}

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        # 探活结果不产生新资源（更新既有 res_resource.alive_status 由 worker 负责）
        return []
