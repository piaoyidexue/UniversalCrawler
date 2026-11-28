"""任务生命周期管理扩展（Scrapy Extension）。

- `spider_opened`：标记 crawl_task 为 running；
- 运行期间每 5 秒将内存 Stats 的成功/失败/发现数增量批量同步到 crawl_task；
- `spider_closed`：最终刷盘并更新任务终态（completed / failed）。

禁止在每次抓取完成时执行单行 `UPDATE crawl_task ... +1`（高并发下会锁争用）。
"""

import logging

from scrapy import signals
from twisted.internet import defer, task

from crawler.pipelines.pg_storage import (
    STAT_KEY_CRAWLED,
    STAT_KEY_DISCOVERED,
    STAT_KEY_FAILED,
)
from crawler.storage import repositories
from crawler.storage.postgres import session_factory

logger = logging.getLogger(__name__)

SYNC_INTERVAL_SECONDS = 5.0


class TaskManagerExtension:
    """任务状态管理与 Stats 定时批量刷盘。"""

    def __init__(self, stats) -> None:
        self.stats = stats
        # 注意：from_crawler 时 crawler.spider 尚未创建，task_id 必须在 spider_opened 中获取
        self.task_id: int | None = None
        self._looping_call: task.LoopingCall | None = None
        # 上次同步后的累计值（增量计算）
        self._last_crawled = 0
        self._last_failed = 0
        self._last_discovered = 0

    @classmethod
    def from_crawler(cls, crawler):
        ext = cls(crawler.stats)
        crawler.signals.connect(ext.spider_opened, signal=signals.spider_opened)
        crawler.signals.connect(ext.spider_closed, signal=signals.spider_closed)
        return ext

    async def _mark_running(self) -> None:
        try:
            async with session_factory() as session:
                await repositories.TaskRepository.set_task_status(session, self.task_id, "running")
                await session.commit()
        except Exception:
            logger.exception("failed to mark task %s as running", self.task_id)

    async def _sync_once(self, final: bool = False) -> None:
        """将 Stats 增量刷入 crawl_task。"""
        crawled = int(self.stats.get_value(STAT_KEY_CRAWLED, 0))
        failed = int(self.stats.get_value(STAT_KEY_FAILED, 0))
        discovered = int(self.stats.get_value(STAT_KEY_DISCOVERED, 0))

        crawled_delta = crawled - self._last_crawled
        failed_delta = failed - self._last_failed
        discovered_delta = discovered - self._last_discovered

        if not final and (crawled_delta, failed_delta, discovered_delta) == (0, 0, 0):
            return

        try:
            async with session_factory() as session:
                await repositories.TaskRepository.sync_stats(
                    session,
                    task_id=self.task_id,
                    crawled_delta=crawled_delta,
                    failed_delta=failed_delta,
                    discovered_delta=discovered_delta,
                )
                await session.commit()
        except Exception:
            logger.exception("failed to sync stats for task %s", self.task_id)
            return

        self._last_crawled = crawled
        self._last_failed = failed
        self._last_discovered = discovered

    async def _finish_task(self, reason: str) -> None:
        """最终刷盘并写入任务终态。

        skip_if：若 dispatcher 已预置 paused/cancelled（控制信号触发的优雅退出），
        不得覆盖为 completed/failed，否则暂停/取消语义失效。
        """
        await self._sync_once(final=True)
        status = "completed" if reason == "finished" else "failed"
        try:
            async with session_factory() as session:
                await repositories.TaskRepository.set_task_status(
                    session, self.task_id, status, skip_if=("paused", "cancelled")
                )
                await session.commit()
            logger.info("task %s -> %s", self.task_id, status)
        except Exception:
            logger.exception("failed to set final status for task %s", self.task_id)

    async def spider_opened(self, spider) -> None:
        """异步信号回调：engine 会 await，确保在 reactor loop 上完成 DB 操作。"""
        self.task_id = int(spider.task_id)
        await self._mark_running()
        self._looping_call = task.LoopingCall(lambda: defer.ensureDeferred(self._sync_once()))
        self._looping_call.start(SYNC_INTERVAL_SECONDS)
        logger.info("task %s started, stats sync every %.1fs", self.task_id, SYNC_INTERVAL_SECONDS)

    async def spider_closed(self, spider, reason: str) -> None:
        """异步信号回调：engine 在 reactor 停止前会等待其完成（杜绝 fire-and-forget 丢终态）。"""
        if self._looping_call is not None and self._looping_call.running:
            self._looping_call.stop()
        await self._finish_task(reason)
