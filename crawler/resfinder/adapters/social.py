"""社交媒体适配器：Bilibili 公开搜索（buvid3 + WBI 签名）+ 微博公开容器接口。

小红书/抖音/X 无公开 API，seed 中为 manual 台账（不经本适配器）。
"""

import datetime as dt
import hashlib
import re
import time
from collections.abc import AsyncIterator
from urllib.parse import urlencode

from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_SOCIAL

# WBI 混淆表（B 站公开签名算法的固定置换表）
_MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40, 61,
    26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36,
    20, 34, 44, 52,
]  # fmt: skip

_TAG_RE = re.compile(r"<[^>]+>")
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) UniversalCrawler/1.0"


def _strip_tags(text: str) -> str:
    return _TAG_RE.sub("", text or "")


def _mixin_key(img_key: str, sub_key: str) -> str:
    orig = img_key + sub_key
    return "".join(orig[i] for i in _MIXIN_KEY_ENC_TAB if i < len(orig))[:32]


def _wbi_sign(params: dict, mixin_key: str) -> dict:
    """WBI 签名：wts 时间戳 + 排序 urlencode + md5(query+mixin_key)。"""
    signed = dict(params, wts=int(time.time()))
    query = urlencode(sorted(signed.items()))
    query = re.sub(r"[!'()*]", "", query)
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode()).hexdigest()
    return signed


class SocialAdapter(BaseResAdapter):
    adapter_type = ADAPTER_SOCIAL

    async def _bilibili_mixin_key(self) -> str:
        # buvid3 bootstrap：访问首页拿 cookie，再取 nav 的 wbi_img
        await self._request("GET", "https://www.bilibili.com", headers={"User-Agent": _UA})
        nav = await self._get_json(
            "https://api.bilibili.com/x/web-interface/nav", headers={"User-Agent": _UA}
        )
        wbi = (nav.get("data") or {}).get("wbi_img") or {} if isinstance(nav, dict) else {}
        img_key = (wbi.get("img_url") or "").rsplit("/", 1)[-1].split(".")[0]
        sub_key = (wbi.get("sub_url") or "").rsplit("/", 1)[-1].split(".")[0]
        if not img_key or not sub_key:
            raise RuntimeError("bilibili wbi_img missing from nav response")
        return _mixin_key(img_key, sub_key)

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        engine = self.config.get("engine", "")
        queries = self.config.get("queries") or []
        if not queries:
            return
        if engine == "bilibili":
            mixin_key = await self._bilibili_mixin_key()
            for query in queries:
                params = _wbi_sign({"search_type": "video", "keyword": query, "page": 1}, mixin_key)
                data = await self._get_json(
                    "https://api.bilibili.com/x/web-interface/wbi/search/type",
                    params,
                    {"User-Agent": _UA, "Referer": "https://search.bilibili.com/"},
                )
                payload = (data.get("data") or {}) if isinstance(data, dict) else {}
                for video in payload.get("result") or []:
                    pubdate = video.get("pubdate")
                    yield {
                        "engine": "bilibili",
                        "title": _strip_tags(video.get("title", "")),
                        "description": video.get("description", ""),
                        "url": video.get("arcurl", ""),
                        "published": (
                            dt.datetime.fromtimestamp(pubdate, dt.UTC) if pubdate else None
                        ),
                    }
        elif engine == "weibo":
            for query in queries:
                containerid = f"100103type=1&q={query}"
                data = await self._get_json(
                    "https://m.weibo.cn/api/container/getIndex",
                    {"containerid": containerid, "page_type": "searchall", "page": 1},
                    {"User-Agent": _UA, "Referer": "https://m.weibo.cn/"},
                )
                payload = (data.get("data") or {}) if isinstance(data, dict) else {}
                for card in payload.get("cards") or []:
                    mblog = card.get("mblog") or {}
                    if not mblog:
                        continue
                    yield {
                        "engine": "weibo",
                        "title": "",
                        "description": _strip_tags(mblog.get("text", "")),
                        "url": f"https://m.weibo.cn/detail/{mblog.get('id', '')}",
                        "published": None,  # created_at 为微博自定义格式，不强行解析
                    }
        else:
            raise RuntimeError(f"unknown social engine: {engine}")

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        text = "\n".join(part for part in (raw.get("title"), raw.get("description")) if part)
        return resources_from_text(
            text,
            title_hint=raw.get("title") or "",
            publish_time=raw.get("published"),
            raw_ref=raw.get("url") or "",
        )
