"""资源发现常驻 worker：Telegram 长驻监听 + 周期采集 tick + 探活 tick。

- compose 服务 resfinder-worker（profile worker，共用 app 镜像）；
- API lifespan 不跑采集（仅搜索服务），避免与 worker 竞争；
- 熔断恢复无需独立任务：circuit_open_until 到期后 tick_schedule 自动放行；
- Telegram 凭据缺失时监听任务跳过（周期采集/探活不受影响）。
"""

import asyncio
import contextlib
import datetime as dt
import logging
import signal

from sqlalchemy import text

from crawler.core.config import settings
from crawler.resfinder.adapters.base import resources_from_text
from crawler.resfinder.collect_service import CollectBusyError, ResCollectService
from crawler.resfinder.constants import ADAPTER_TELEGRAM, CHANNEL_TELEGRAM
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

COLLECT_TICK_SECONDS = 60


class ResfinderWorker:
    def __init__(self, service: ResCollectService | None = None) -> None:
        self.service = service or ResCollectService()
        self._session_factory = default_session_factory
        self._last_collect_tick = 0.0
        self._last_alive_at: dt.datetime | None = None

    async def _collect_tick(self) -> None:
        try:
            await self.service.tick_schedule()
        except CollectBusyError:
            pass  # 上一轮仍在跑，下个 tick 再试
        except Exception:
            logger.exception("resfinder collect tick failed")

    async def _alive_tick(self) -> None:
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text("SELECT alive_interval_hours FROM res_config WHERE id = 1")
                )
            ).fetchone()
        interval_hours = row[0] if row else settings.res_alive_interval_hours
        now = dt.datetime.now(dt.UTC)
        if self._last_alive_at and now < self._last_alive_at + dt.timedelta(hours=interval_hours):
            return
        self._last_alive_at = now
        try:
            stats = await self.service.alive_check(settings.res_alive_batch_size)
            logger.info("resfinder alive check: %s", stats)
        except Exception:
            logger.exception("resfinder alive tick failed")

    async def _telegram_listener(self) -> None:
        """长驻监听启用 Telegram 源的频道新消息（凭据缺失时静默跳过）。"""
        if not (
            settings.res_tg_api_id and settings.res_tg_api_hash and settings.res_tg_string_session
        ):
            logger.info("telegram credentials missing, listener disabled")
            return
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, config FROM res_source "
                        "WHERE enabled = TRUE AND channel_type = :channel "
                        "AND adapter_type = :adapter"
                    ),
                    {"channel": CHANNEL_TELEGRAM, "adapter": ADAPTER_TELEGRAM},
                )
            ).fetchall()
        channel_map: dict[str, int] = {}
        for source_id, config in rows:
            for channel in (config or {}).get("channels") or []:
                channel_map[channel] = source_id
        if not channel_map:
            logger.info("no enabled telegram channels, listener idle")
            return

        from telethon import TelegramClient, events
        from telethon.sessions import StringSession

        client = TelegramClient(
            StringSession(settings.res_tg_string_session),
            settings.res_tg_api_id,
            settings.res_tg_api_hash,
        )
        await client.connect()
        if not await client.is_user_authorized():
            logger.error("telegram session not authorized, listener disabled")
            await client.disconnect()
            return

        @client.on(events.NewMessage(chats=list(channel_map)))
        async def _on_message(event) -> None:
            try:
                username = getattr(event.chat, "username", None)
                source_id = channel_map.get(username) or next(iter(channel_map.values()))
                resources = resources_from_text(
                    event.raw_text or "",
                    publish_time=event.date,
                    raw_ref=f"https://t.me/{username or event.chat_id}/{event.id}",
                )
                if resources:
                    stats = await self.service.ingest_resources(source_id, resources)
                    logger.info("telegram live ingest source=%s %s", source_id, stats)
            except Exception:
                logger.exception("telegram live ingest failed")

        logger.info("telegram listener started: %s channels", len(channel_map))
        try:
            await client.run_until_disconnected()
        finally:
            await client.disconnect()

    async def run_forever(self) -> None:
        logger.info(
            "ResfinderWorker started: poll=%.1fs alive_batch=%s",
            settings.res_worker_poll_interval,
            settings.res_alive_batch_size,
        )
        listener: asyncio.Task | None = asyncio.create_task(self._telegram_listener())
        listener_started = asyncio.get_running_loop().time()
        try:
            while True:
                loop = asyncio.get_running_loop()
                if loop.time() - self._last_collect_tick >= COLLECT_TICK_SECONDS:
                    self._last_collect_tick = loop.time()
                    await self._collect_tick()
                await self._alive_tick()
                if listener is not None and listener.done():
                    exc = listener.exception()
                    if exc:
                        logger.error("telegram listener exited: %s", exc)
                    # 快速退出（凭据缺失/未授权）不重启，避免日志风暴；运行中断线才重启
                    if loop.time() - listener_started >= COLLECT_TICK_SECONDS:
                        listener = asyncio.create_task(self._telegram_listener())
                        listener_started = loop.time()
                    else:
                        listener = None
                await asyncio.sleep(settings.res_worker_poll_interval)
        finally:
            if listener is not None:
                listener.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await listener


async def _main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    worker = ResfinderWorker()
    stop = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows 不支持 SIGTERM
            loop.add_signal_handler(sig, stop.set)

    run_task = asyncio.create_task(worker.run_forever())
    await stop.wait()
    run_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await run_task
    logger.info("ResfinderWorker stopped")


if __name__ == "__main__":
    asyncio.run(_main())
