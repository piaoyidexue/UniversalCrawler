"""Telegram 频道适配器：Telethon StringSession 历史回填 + 增量游标。

- config.channels 为已核验公开频道用户名列表（seed 留空，启用前管理台填入）；
- 增量：config.last_ids 记录每频道最大消息 ID，iter_messages(min_id) 只拉新消息；
  首次运行按 backfill_limit 回填历史；
- FloodWait 退避：≤60s 就地等待重试，更长直接抛错交由作业失败计数；
- 长驻实时监听在 resfinder_worker（本适配器只做批量拉取）；
- telegram_client 可注入 fake（单测不出网）。
"""

import asyncio
import datetime as dt
import logging
from collections.abc import AsyncIterator

from crawler.core.config import settings
from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_TELEGRAM

logger = logging.getLogger(__name__)

_FLOOD_WAIT_MAX_SECONDS = 60


class TelegramAdapter(BaseResAdapter):
    adapter_type = ADAPTER_TELEGRAM

    def __init__(self, *args, telegram_client=None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._tg = telegram_client

    def _make_client(self):
        """凭据缺失直接报错（源启用前置校验之外的兜底）。"""
        if not (
            settings.res_tg_api_id and settings.res_tg_api_hash and settings.res_tg_string_session
        ):
            raise RuntimeError("Telegram credentials missing (RES_TG_API_ID/HASH/STRING_SESSION)")
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        return TelegramClient(
            StringSession(settings.res_tg_string_session),
            settings.res_tg_api_id,
            settings.res_tg_api_hash,
        )

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        channels = self.config.get("channels") or []
        if not channels:
            return
        backfill_limit = int(self.config.get("backfill_limit", 500))
        last_ids: dict = dict(self.config.get("last_ids") or {})
        client = self._tg or self._make_client()
        owns_client = self._tg is None
        try:
            if owns_client:
                await client.connect()
            for channel in channels:
                min_id = int(last_ids.get(channel, 0))
                kwargs: dict = {"min_id": min_id} if min_id else {"limit": backfill_limit}
                max_seen = min_id
                try:
                    async for msg in client.iter_messages(channel, **kwargs):
                        text = getattr(msg, "message", None) or ""
                        if not text:
                            continue
                        date = getattr(msg, "date", None)
                        if since and date and date <= since:
                            continue
                        max_seen = max(max_seen, msg.id)
                        yield {"channel": channel, "id": msg.id, "date": date, "text": text}
                except Exception as exc:  # FloodWait 就地退避，其余按频道跳过
                    seconds = getattr(exc, "seconds", None)
                    if seconds is not None and seconds <= _FLOOD_WAIT_MAX_SECONDS:
                        logger.warning("telegram flood wait %ss on %s", seconds, channel)
                        await asyncio.sleep(seconds)
                        continue
                    raise
                if max_seen > min_id:
                    last_ids[channel] = max_seen
        finally:
            if owns_client:
                await client.disconnect()
        self.state["last_ids"] = last_ids

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        return resources_from_text(
            raw.get("text", ""),
            publish_time=raw.get("date"),
            raw_ref=f"https://t.me/{raw.get('channel', '')}/{raw.get('id', '')}",
        )
