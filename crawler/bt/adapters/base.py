"""BT 采集统一适配器基类：共享限速、退避重试与 SSRF 校验（复制 resfinder 模式）。

- fetch_items 为异步生成器，逐条 yield 原始记录；
- normalize 产出 BtItem 列表（一条记录可含多条 magnet，空列表=跳过）；
- client 由编排方注入（测试传 httpx.MockTransport 客户端，自动豁免 SSRF DNS 校验）。
"""

import asyncio
import datetime as dt
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from crawler.bt.constants import MAX_MAGNET_LEN
from crawler.bt.magnet import MagnetError, TorrentMeta, parse_magnet, parse_torrent
from crawler.core.config import settings
from crawler.core.ssrf_guard import is_safe_url_async

logger = logging.getLogger(__name__)

# .torrent 文件下载上限（元数据文件通常 <1MB，防异常大文件）
MAX_TORRENT_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class BtItem:
    """一条待入库磁力资源（magnet_uri 已归一化；或 .torrent URL 待下载解析）。"""

    title: str
    magnet_uri: str
    publish_time: dt.datetime | None
    raw_ref: str
    exact_length: int | None = None
    torrent_url: str | None = None


def items_from_magnets(
    magnets: list[str],
    *,
    title_hint: str = "",
    publish_time: dt.datetime | None = None,
    raw_ref: str = "",
) -> list[BtItem]:
    """magnet 列表 -> BtItem（非法 URI 跳过不中断整批；标题取 hint 或 dn）。"""
    items: list[BtItem] = []
    for uri in magnets:
        if len(uri) > MAX_MAGNET_LEN:
            continue
        try:
            info = parse_magnet(uri)
        except MagnetError:
            logger.debug("skip invalid magnet: %.80s", uri)
            continue
        title = title_hint or info.display_name or info.dedup_hash
        items.append(
            BtItem(
                title=title,
                magnet_uri=info.magnet_uri,
                publish_time=publish_time,
                raw_ref=raw_ref,
                exact_length=info.exact_length,
            )
        )
    return items


class BaseBtAdapter(ABC):
    """渠道适配器基类：config 即 bt_source.config（jsonb）。"""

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
        self._delay = settings.bt_collect_delay if delay is None else delay
        self._max_retries = settings.bt_collect_max_retries if max_retries is None else max_retries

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
    ) -> httpx.Response:
        """出站请求：SSRF 校验 + 请求间隔限速 + 429/5xx/网络错误指数退避。"""
        mocked = isinstance(self._client._transport, httpx.MockTransport)
        if not mocked and not await is_safe_url_async(url):
            raise ValueError(f"unsafe URL blocked by SSRF guard: {url}")
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            await asyncio.sleep(self._delay)
            try:
                resp = await self._client.request(method, url, params=params, headers=headers)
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

    async def _get_text(
        self, url: str, params: dict | None = None, headers: dict | None = None
    ) -> str:
        resp = await self._request("GET", url, params=params, headers=headers)
        return resp.text

    async def load_torrent(self, url: str) -> TorrentMeta:
        """下载 .torrent 文件并解析元数据（官方发行版源无需 DHT 即得完整文件清单）。"""
        resp = await self._request("GET", url)
        if len(resp.content) > MAX_TORRENT_BYTES:
            raise ValueError(f"torrent file too large: {len(resp.content)} bytes")
        return parse_torrent(resp.content)

    @abstractmethod
    def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        """分页拉取原始记录（since 仅增量源生效）。"""

    @abstractmethod
    def normalize(self, raw: dict) -> list[BtItem]:
        """原始记录 -> BtItem 列表（无 magnet 返回空列表跳过）。"""
