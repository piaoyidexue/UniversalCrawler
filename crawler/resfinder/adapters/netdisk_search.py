"""第三方网盘搜索插件适配器：统一插件协议（模板化公开搜索页）。

config 协议：
- search_url_template：含 {q} 占位的搜索 URL（空 = 未配置，fetch 直接跳过）；
- method：GET/POST（POST 时 {q} 替换进 body 模板 config.body_template）；
- parse：json（jsonpath 点路径取条目列表，逐条拼接字符串值跑 linkparse）
  / html（整页跑 linkparse）；
- pair_pattern：html 模式可选，含命名组 title/url（可选 date/code）的正则，
  用于 SSR 页内嵌 JS 对象逐条配对提取真实标题（缺省回退整页 linkparse）；
- timeout_ms：单次请求超时（默认 RES_PLUGIN_TIMEOUT_MS）。

search(query) 为公开方法，供 search_service 实时聚合并发调用；
fail_streak 熔断由编排层（collect/search service）负责，不在适配器内。
"""

import asyncio
import datetime as dt
import re
from collections.abc import AsyncIterator
from urllib.parse import quote

from crawler.core.config import settings
from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_NETDISK_SEARCH

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)


def _dig(data, path: str):
    """点路径取值：data.list → data["data"]["list"]（缺失返回 None）。"""
    node = data
    for part in path.split("."):
        if not part:
            continue
        if isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    return node


def _flatten_text(item) -> str:
    """条目内全部字符串值拼接（标题/链接/提取码文案一并交给 linkparse）。"""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return "\n".join(_flatten_text(v) for v in item.values())
    if isinstance(item, list):
        return "\n".join(_flatten_text(v) for v in item)
    return ""


class NetdiskSearchAdapter(BaseResAdapter):
    adapter_type = ADAPTER_NETDISK_SEARCH

    async def search(self, query: str) -> list[UnifiedResource]:
        """实时聚合入口：单查询词搜索，超时抛 asyncio.TimeoutError 由编排层熔断计数。"""
        template = self.config.get("search_url_template")
        if not template:
            return []
        timeout = float(self.config.get("timeout_ms", settings.res_plugin_timeout_ms)) / 1000
        url = template.replace("{q}", quote(query))
        method = (self.config.get("method") or "GET").upper()
        parse = self.config.get("parse", "html")
        if parse == "json":
            if method == "POST":
                body = (self.config.get("body_template") or '{"keyword":"{q}"}').replace(
                    "{q}", query
                )
                resp = await asyncio.wait_for(
                    self._request(
                        "POST",
                        url,
                        headers={"Content-Type": "application/json"},
                        content=body,
                    ),
                    timeout,
                )
                data = resp.json()
            else:
                data = await asyncio.wait_for(self._get_json(url), timeout)
            items = _dig(data, self.config.get("jsonpath", "data.list")) or []
            out: list[UnifiedResource] = []
            for item in items if isinstance(items, list) else []:
                out.extend(resources_from_text(_flatten_text(item), raw_ref=url))
            return out
        html = await asyncio.wait_for(self._get_text(url), timeout)
        # SSR 页常内嵌 JSON 转义链接（https:\/\/...），统一还原后再识别
        html = html.replace("\\/", "/")
        pair_pattern = self.config.get("pair_pattern")
        if pair_pattern:
            paired: list[UnifiedResource] = []
            for m in re.finditer(pair_pattern, html):
                gd = m.groupdict()
                text = gd.get("url") or ""
                if gd.get("code"):
                    text += f" 提取码: {gd['code']}"
                pub = None
                if gd.get("date"):
                    try:
                        pub = dt.datetime.fromisoformat(gd["date"].replace("Z", "+00:00"))
                    except ValueError:
                        pub = None
                paired.extend(
                    resources_from_text(
                        text,
                        title_hint=gd.get("title") or query,
                        publish_time=pub,
                        raw_ref=url,
                    )
                )
            if paired:
                return paired
        title_m = _TITLE_RE.search(html)
        return resources_from_text(
            html, title_hint=title_m.group(1).strip() if title_m else query, raw_ref=url
        )

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        """离线采集：config.queries 逐词调用 search，结果以统一结构包装回 raw。"""
        for query in self.config.get("queries") or []:
            for res in await self.search(query):
                yield {"resource": res}

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        res = raw.get("resource")
        return [res] if isinstance(res, UnifiedResource) else []
