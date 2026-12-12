"""资源发现统一适配器基类：共享限速、退避重试、SSRF 校验与文本解析。

约定（复制 audiobook sources/base.py 模式）：
- fetch_items 为异步生成器，内部完成分页与限速，逐条 yield 原始记录；
- normalize 产出 UnifiedResource 列表（一条原始记录可含多条分享链接，空列表=跳过）；
- client 由编排方注入（测试传 httpx.MockTransport 构造的客户端，自动豁免 SSRF DNS 校验）；
- state 为适配器运行期增量游标（如 last_ids），由 collect_service 合并回 source.config。
"""

import asyncio
import datetime as dt
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx

from crawler.core.config import settings
from crawler.core.ssrf_guard import is_safe_url_async
from crawler.resfinder import linkparse

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UnifiedResource:
    """一条待入库资源（share_url 已归一化；quality_score 由 collect_service 计算）。"""

    title: str
    platform: str
    share_url: str
    access_code: str | None
    category: str
    publish_time: dt.datetime | None
    raw_ref: str
    extra: dict = field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        return linkparse.fingerprint(self.share_url)


def resources_from_text(
    text: str,
    *,
    title_hint: str = "",
    publish_time: dt.datetime | None = None,
    raw_ref: str = "",
) -> list[UnifiedResource]:
    """文本类渠道共用：识别全部分享链接 -> 统一结构（标题取 hint 或首行）。"""
    links = linkparse.extract_links(text or "")
    if not links:
        return []
    first_line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    title = linkparse.clean_title(title_hint or first_line) or "未命名资源"
    category = linkparse.guess_category(title)
    return [
        UnifiedResource(
            title=title,
            platform=link.platform,
            share_url=link.url,
            access_code=link.access_code,
            category=category,
            publish_time=publish_time,
            raw_ref=raw_ref,
        )
        for link in links
    ]


class BaseResAdapter(ABC):
    """渠道适配器基类：config 即 res_source.config（jsonb）。"""

    adapter_type: str = ""

    def __init__(
        self,
        client: httpx.AsyncClient,
        config: dict | None = None,
        delay: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self._client = client
        self._config = config or {}
        self._delay = settings.res_collect_delay if delay is None else delay
        self._max_retries = settings.res_collect_max_retries if max_retries is None else max_retries
        self.state: dict = {}

    @property
    def config(self) -> dict:
        return self._config

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        headers: dict | None = None,
        data: dict | None = None,
        content: str | None = None,
    ) -> httpx.Response:
        """出站请求：SSRF 校验 + 请求间隔限速 + 429/5xx/网络错误指数退避。"""
        # MockTransport 注入 = 测试不出网，豁免 DNS 校验（生产客户端一律校验）
        mocked = isinstance(self._client._transport, httpx.MockTransport)
        if not mocked and not await is_safe_url_async(url):
            raise ValueError(f"unsafe URL blocked by SSRF guard: {url}")
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            await asyncio.sleep(self._delay)
            try:
                resp = await self._client.request(
                    method, url, params=params, headers=headers, data=data, content=content
                )
                resp.raise_for_status()
                return resp
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                last_exc = exc
                retryable = isinstance(exc, httpx.TransportError) or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and (exc.response.status_code == 429 or exc.response.status_code >= 500)
                )
                if not retryable or attempt >= self._max_retries:
                    raise
                backoff = self._delay * (2 ** (attempt + 1))
                logger.warning(
                    "%s request failed (%s), retry %s/%s in %.1fs",
                    self.adapter_type,
                    exc,
                    attempt + 1,
                    self._max_retries,
                    backoff,
                )
                await asyncio.sleep(backoff)
        raise last_exc  # pragma: no cover - 循环必然 return 或 raise

    async def _get_json(
        self, url: str, params: dict | None = None, headers: dict | None = None
    ) -> dict | list:
        resp = await self._request("GET", url, params=params, headers=headers)
        data = resp.json()
        return data if isinstance(data, (dict, list)) else {}

    async def _get_text(
        self, url: str, params: dict | None = None, headers: dict | None = None
    ) -> str:
        resp = await self._request("GET", url, params=params, headers=headers)
        return resp.text

    @abstractmethod
    def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        """分页拉取原始记录（since 仅增量源生效）。"""

    @abstractmethod
    def normalize(self, raw: dict) -> list[UnifiedResource]:
        """原始记录 -> 统一资源列表（无分享链接返回空列表跳过）。"""
