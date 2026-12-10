"""统一采集适配器基类：每个数据源只实现自己的适配器。

约定（商业计划第六节）：
- fetch_books 为异步生成器，内部完成分页与限速，逐条 yield 原始记录；
- normalize 委托 normalize.py 纯函数，产出统一结构；
- get_source_detail 只访问允许访问的元数据详情接口；
- 音频文件下载不在适配器职责内，必须走单独的授权交付流程。
"""

import asyncio
import datetime as dt
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

import httpx

from crawler.core.config import settings

logger = logging.getLogger(__name__)


class BaseAudiobookSource(ABC):
    """数据源适配器基类：共享限速、重试与 JSON 拉取逻辑。

    client 由编排方注入（测试可传 httpx.MockTransport 构造的客户端）。
    """

    source_code: str = ""

    def __init__(
        self,
        client: httpx.AsyncClient,
        policy: dict | None = None,
        delay: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self._client = client
        self._policy = policy or {}
        self._delay = settings.ab_collect_delay if delay is None else delay
        self._max_retries = settings.ab_collect_max_retries if max_retries is None else max_retries

    @property
    def policy(self) -> dict:
        return self._policy

    async def _get_json(self, url: str, params: dict | None = None) -> dict:
        """GET JSON：请求间隔限速 + 429/5xx/网络错误指数退避重试。"""
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            await asyncio.sleep(self._delay)
            try:
                resp = await self._client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()
                return data if isinstance(data, dict) else {}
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
                    self.source_code,
                    exc,
                    attempt + 1,
                    self._max_retries,
                    backoff,
                )
                await asyncio.sleep(backoff)
        raise last_exc  # pragma: no cover - 循环必然 return 或 raise

    @abstractmethod
    def fetch_books(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        """分页拉取原始元数据记录（since 仅增量源生效）。"""

    @abstractmethod
    def normalize(self, raw: dict) -> dict | None:
        """原始记录 -> 统一结构（非法记录返回 None 跳过）。"""

    @abstractmethod
    async def get_source_detail(self, external_id: str) -> dict:
        """单条元数据详情（仅允许访问的详情接口）。"""
