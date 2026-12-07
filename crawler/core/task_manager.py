"""任务生命周期管理扩展（Scrapy Extension）。

- `spider_opened`：标记 crawl_task 为 running；
- 运行期间每 5 秒将内存 Stats 的成功/失败/发现数增量批量同步到 crawl_task；
- `item_error`：pipeline 处理异常写入 crawl_task_error 流水（异常可见可查）；
- `spider_closed`：最终刷盘并更新任务终态（completed / failed），异常退出时
  写入 last_error 摘要与 crawl_task_error 流水。

禁止在每次抓取完成时执行单行 `UPDATE crawl_task ... +1`（高并发下会锁争用）。
"""

import asyncio
import contextlib
import logging

from itemadapter import ItemAdapter
from scrapy import signals
from sqlalchemy import text
from twisted.internet import defer

from crawler.pipelines.pg_storage import (
    STAT_KEY_CRAWLED,
    STAT_KEY_DISCOVERED,
    STAT_KEY_FAILED,
)
from crawler.storage import repositories
from crawler.storage.postgres import session_factory

logger = logging.getLogger(__name__)

SYNC_INTERVAL_SECONDS = 5.0

# 正常控制流退出原因（不视为异常）：dispatcher 控制信号触发 SIGTERM 优雅退出
_NORMAL_CLOSE_REASONS = ("finished", "paused", "cancelled")

# 配置上限触发的正常退出：任务本身健康，达到页数/时间/item 上限提前收尾，终态应为 completed
_LIMIT_CLOSE_REASONS = (
    "closespider_pagecount",
    "closespider_itemcount",
    "closespider_timeout",
)


def final_status_for_reason(reason: str) -> str:
    """spider_closed 退出原因 -> 任务终态：自然结束与配置上限触发的退出视为 completed。"""
    if reason == "finished" or reason in _LIMIT_CLOSE_REASONS:
        return "completed"
    return "failed"


class TaskManagerExtension:
    """任务状态管理与 Stats 定时批量刷盘。"""

    def __init__(self, stats) -> None:
        self.stats = stats
        # 注意：from_crawler 时 crawler.spider 尚未创建，task_id 必须在 spider_opened 中获取
        self.task_id: int | None = None
        # stats 同步循环：asyncio task（asyncioreactor 下与引擎同 loop）。
        # 不使用 Twisted LoopingCall + defer.ensureDeferred：该路径下 SQLAlchemy
        # greenlet 与 asyncpg 的 future 调度冲突，报 "await wasn't used with future"
        # 导致 stats 增量同步全部失败（任务终态由 spider_closed 引擎 await 路径兜底）。
        self._stats_task: asyncio.Task | None = None
        self._running = False
        # 上次同步后的累计值（增量计算）
        self._last_crawled = 0
        self._last_failed = 0
        self._last_discovered = 0
        # item_error 异步写流水（spider_closed 前统一 flush，防进程退出丢失）
        self._pending_error_writes: list = []

    @classmethod
    def from_crawler(cls, crawler):
        ext = cls(crawler.stats)
        crawler.signals.connect(ext.spider_opened, signal=signals.spider_opened)
        crawler.signals.connect(ext.spider_closed, signal=signals.spider_closed)
        crawler.signals.connect(ext.item_error, signal=signals.item_error)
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
        异常退出（reason 非正常控制流）时写入 last_error 摘要与异常流水。
        """
        await self._sync_once(final=True)
        status = final_status_for_reason(reason)
        error_msg = None if status == "completed" else f"spider closed with reason: {reason}"
        try:
            async with session_factory() as session:
                current = (
                    await session.execute(
                        text("SELECT task_status FROM crawl_task WHERE id = :tid"),
                        {"tid": self.task_id},
                    )
                ).scalar()
                await repositories.TaskRepository.set_task_status(
                    session, self.task_id, status, skip_if=("paused", "cancelled"), error=error_msg
                )
                # 正常控制流退出（finished / 预置 paused、cancelled）不记异常流水
                if (
                    status == "failed"
                    and reason not in _NORMAL_CLOSE_REASONS
                    and current
                    not in (
                        "paused",
                        "cancelled",
                    )
                ):
                    await repositories.ErrorRepository.record_task_error(
                        session,
                        task_id=self.task_id,
                        stage="crawl",
                        error_type="spider_closed",
                        message=error_msg,
                        context={"reason": reason},
                    )
                await session.commit()
            logger.info("task %s -> %s", self.task_id, status)
        except Exception:
            logger.exception("failed to set final status for task %s", self.task_id)

    # ---- 异常流水 ----

    def item_error(self, item, response, spider, failure) -> None:
        """pipeline 处理异常：异步写入 crawl_task_error（spider_closed 前 flush）。"""
        if self.task_id is None:
            return
        url = None
        try:
            data = ItemAdapter(item)
            url = data.get("origin_url") or data.get("final_url")
        except Exception:
            pass
        d = defer.ensureDeferred(
            self._record_error(
                stage="crawl",
                error_type="pipeline_error",
                message=f"{type(failure.value).__name__}: {failure.value}",
                context={"url": url} if url else None,
            )
        )
        self._pending_error_writes.append(d)

    async def _record_error(
        self, stage: str, error_type: str, message: str, context: dict | None = None
    ) -> None:
        try:
            async with session_factory() as session:
                await repositories.ErrorRepository.record_task_error(
                    session,
                    task_id=self.task_id,
                    stage=stage,
                    error_type=error_type,
                    message=message,
                    context=context,
                )
                await session.commit()
        except Exception:
            logger.exception("failed to record task error (%s/%s)", stage, error_type)

    async def _stats_loop(self) -> None:
        """周期性 stats 同步循环（asyncio task 驱动，与引擎同事件循环）。"""
        while self._running:
            await asyncio.sleep(SYNC_INTERVAL_SECONDS)
            await self._sync_once()

    async def spider_opened(self, spider) -> None:
        """异步信号回调：engine 会 await，确保在 reactor loop 上完成 DB 操作。"""
        self.task_id = int(spider.task_id)
        await self._mark_running()
        self._running = True
        self._stats_task = asyncio.create_task(self._stats_loop())
        logger.info("task %s started, stats sync every %.1fs", self.task_id, SYNC_INTERVAL_SECONDS)

    async def spider_closed(self, spider, reason: str) -> None:
        """异步信号回调：engine 在 reactor 停止前会等待其完成（杜绝 fire-and-forget 丢终态）。"""
        self._running = False
        if self._stats_task is not None:
            self._stats_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._stats_task
            self._stats_task = None
        if self._pending_error_writes:
            pending = self._pending_error_writes
            self._pending_error_writes = []
            await defer.DeferredList(pending, consumeErrors=True)
        await self._finish_task(reason)
