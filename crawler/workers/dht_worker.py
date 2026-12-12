"""常驻 DHT 观测 Worker（BEP 5 节点发现 + BEP 51 InfoHash 采样）。

链路：读 bt_config.dht_enabled -> 启用则 run_cycle()（bootstrap / live_nodes /
sample_infohashes / 落库）-> 按 dht_cycle_seconds 休眠；未启用则空转轮询开关。

运行：`uv run python -m crawler.workers.dht_worker`
合规：速率与批量由 bt_config（dht_request_delay_ms / dht_sample_batch）约束，
尊重节点返回的 interval；单实例观测（不做多副本并发探测）。
"""

import asyncio
import contextlib
import logging
import signal

from crawler.bt.dht_service import DhtBusyError, DhtObserver

logger = logging.getLogger(__name__)

IDLE_POLL_SECONDS = 10.0
MIN_CYCLE_SECONDS = 30
ERROR_BACKOFF_SECONDS = 60.0


class DhtWorker:
    """常驻观测循环；observer 可注入（测试不出网）。"""

    def __init__(self, observer: DhtObserver | None = None) -> None:
        self.observer = observer if observer is not None else DhtObserver()

    async def _cycle_interval(self) -> float:
        cfg = await self.observer.read_config()
        if cfg is None:
            return IDLE_POLL_SECONDS
        return max(MIN_CYCLE_SECONDS, int(cfg["dht_cycle_seconds"]))

    async def run_forever(self) -> None:
        logger.info("DhtWorker started")
        while True:
            interval = IDLE_POLL_SECONDS
            try:
                summary = await self.observer.run_cycle()
                interval = await self._cycle_interval()
                if summary is None:
                    interval = IDLE_POLL_SECONDS  # 未启用：短轮询等开关
            except DhtBusyError:
                logger.warning("DHT cycle busy, skip this tick")
            except Exception:
                logger.exception("DHT cycle failed")
                interval = ERROR_BACKOFF_SECONDS
            await asyncio.sleep(interval)


async def _main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    worker = DhtWorker()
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
    worker.observer.close()
    logger.info("DhtWorker stopped")


if __name__ == "__main__":
    asyncio.run(_main())
