"""Reddit 社区适配器：公开 JSON 检索（可选 OAuth 提升限额）。

- config.queries 非空走 /r/{sub}/search.json（restrict_sr=1&sort=new），
  为空走 /r/{sub}/new.json 时间线；
- 匿名请求声明 UA；配置 RES_REDDIT_CLIENT_ID/SECRET 时走
  application-only OAuth（oauth.reddit.com 限额更高），失败回退公开接口；
- since 增量：created_utc <= since 即停止翻页（结果按 new 排序）。
"""

import datetime as dt
import logging
from collections.abc import AsyncIterator

import httpx

from crawler.core.config import settings
from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_REDDIT

logger = logging.getLogger(__name__)

_UA = "UniversalCrawler/1.0 (public resource index; respectful rate limit)"


class RedditAdapter(BaseResAdapter):
    adapter_type = ADAPTER_REDDIT

    BASE_URL = "https://www.reddit.com"
    OAUTH_URL = "https://oauth.reddit.com"

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._token: str | None = None
        self._token_tried = False

    async def _oauth_token(self) -> str | None:
        """application-only token（凭据缺失或失败返回 None 走公开接口）。"""
        if self._token_tried:
            return self._token
        self._token_tried = True
        if not (settings.res_reddit_client_id and settings.res_reddit_client_secret):
            return None
        try:
            resp = await self._client.post(
                f"{self.BASE_URL}/api/v1/access_token",
                auth=(settings.res_reddit_client_id, settings.res_reddit_client_secret),
                data={"grant_type": "client_credentials"},
                headers={"User-Agent": _UA},
            )
            resp.raise_for_status()
            self._token = resp.json().get("access_token")
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("reddit oauth failed, fallback to public json: %s", exc)
            self._token = None
        return self._token

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        sub = self.config.get("subreddit")
        if not sub:
            return
        queries = self.config.get("queries") or [""]
        max_pages = int(self.config.get("max_pages", 3))
        token = await self._oauth_token()
        base = self.OAUTH_URL if token else self.BASE_URL
        headers = {"User-Agent": _UA}
        if token:
            headers["Authorization"] = f"bearer {token}"
        for query in queries:
            path = f"/r/{sub}/search.json" if query else f"/r/{sub}/new.json"
            after: str | None = None
            for _ in range(max_pages):
                params: dict = {"limit": 100, "raw_json": 1}
                if query:
                    params.update({"q": query, "restrict_sr": 1, "sort": "new"})
                if after:
                    params["after"] = after
                data = await self._get_json(f"{base}{path}", params, headers)
                listing = data.get("data") or {} if isinstance(data, dict) else {}
                children = listing.get("children") or []
                stop = False
                for child in children:
                    post = child.get("data") or {}
                    created = post.get("created_utc")
                    if since and created and created <= since.timestamp():
                        stop = True
                        break
                    yield post
                after = listing.get("after")
                if stop or not after or not children:
                    break

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        text = "\n".join(
            part for part in (raw.get("title"), raw.get("selftext"), raw.get("url")) if part
        )
        created = raw.get("created_utc")
        publish = dt.datetime.fromtimestamp(created, dt.UTC) if created else None
        permalink = raw.get("permalink") or ""
        return resources_from_text(
            text,
            title_hint=raw.get("title") or "",
            publish_time=publish,
            raw_ref=f"{self.BASE_URL}{permalink}" if permalink else "",
        )
