"""Discord 社区适配器：REST 消息历史（Bot Token，须已受邀进目标服务器）。

- 只用 GET /channels/{id}/messages（不接 gateway 长连接）；
- config.channel_ids 待管理台填入；config.last_ids 增量游标（after 参数，
  Discord 按 ID 升序返回），首次运行拉最近 limit 条；
- RES_DISCORD_BOT_TOKEN 缺失直接报错（源启用前置校验之外的兜底）。
"""

import datetime as dt
from collections.abc import AsyncIterator

from crawler.core.config import settings
from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_DISCORD


class DiscordAdapter(BaseResAdapter):
    adapter_type = ADAPTER_DISCORD

    BASE_URL = "https://discord.com/api/v10"

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        channel_ids = self.config.get("channel_ids") or []
        if not channel_ids:
            return
        if not settings.res_discord_bot_token:
            raise RuntimeError("Discord credentials missing (RES_DISCORD_BOT_TOKEN)")
        headers = {"Authorization": f"Bot {settings.res_discord_bot_token}"}
        limit = min(int(self.config.get("limit", 100)), 100)
        max_pages = int(self.config.get("max_pages", 5))
        last_ids: dict = dict(self.config.get("last_ids") or {})
        for channel_id in channel_ids:
            after = str(last_ids.get(str(channel_id), ""))
            max_seen = int(after or 0)
            for _ in range(max_pages):
                params: dict = {"limit": limit}
                if after:
                    params["after"] = after
                data = await self._get_json(
                    f"{self.BASE_URL}/channels/{channel_id}/messages", params, headers
                )
                messages = data if isinstance(data, list) else []
                if not messages:
                    break
                for msg in messages:
                    if not isinstance(msg, dict) or not msg.get("content"):
                        continue
                    ts = msg.get("timestamp")
                    publish = dt.datetime.fromisoformat(ts) if ts else None
                    if since and publish and publish <= since:
                        continue
                    yield {
                        "channel_id": str(channel_id),
                        "id": str(msg.get("id", "")),
                        "timestamp": ts,
                        "content": msg["content"],
                    }
                # after 游标取本批最大雪花 ID（整型比较，升序翻页）
                batch_max = max(
                    (int(m.get("id", 0)) for m in messages if isinstance(m, dict)), default=0
                )
                if batch_max <= int(after or 0):
                    break
                after = str(batch_max)
                max_seen = batch_max
                if len(messages) < limit:
                    break
            if max_seen > int(last_ids.get(str(channel_id), 0) or 0):
                last_ids[str(channel_id)] = max_seen
        self.state["last_ids"] = last_ids

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        ts = raw.get("timestamp")
        publish = dt.datetime.fromisoformat(ts) if ts else None
        return resources_from_text(
            raw.get("content", ""),
            publish_time=publish,
            raw_ref=f"discord:{raw.get('channel_id', '')}/{raw.get('id', '')}",
        )
