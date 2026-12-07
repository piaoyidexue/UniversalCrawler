"""CrawlDispatcher：常驻任务分发守护进程。

职责：
- 轮询 `crawl_task WHERE task_status='pending'`（FOR UPDATE SKIP LOCKED 防多实例抢占），
  通过子进程拉起 `python -m crawler.cli run --task-id {id}`，限制单机并发任务数；
- 每个任务子进程绑定独立 JOBDIR（data/jobs/task_{id}）与独立日志
  （data/logs/task_{id}.log），子进程退出后回收槽位并兜底定终态；
- 每 3 秒巡检运行中任务的 control_signal（pause/cancel）：先预置任务终态
  （paused/cancelled），再向子进程发送 SIGTERM 触发 Scrapy 优雅退出并保存 JOBDIR；
- 周期刷新 heartbeat_at，启动时回收心跳超时的僵尸 running 任务。

严禁在 Web 进程内直接运行 CrawlerProcess（阻塞事件循环且无法隔离崩溃）。

启动：`python -m crawler.workers.crawl_dispatcher`
"""

import asyncio
import contextlib
import logging
import signal
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text

from crawler.core.config import settings
from crawler.storage import repositories
from crawler.storage.postgres import session_factory
from crawler.workers import schedule_engine

logger = logging.getLogger(__name__)

# 日志目录错定项目根（与 API 日志流读取路径一致，不依赖进程 CWD）
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_LOG_DIR = _PROJECT_ROOT / "data" / "logs"

# 控制信号巡检周期（秒）：TASK 文档要求 3 秒
CONTROL_POLL_INTERVAL = 3.0
# 运行中任务心跳刷新周期（秒）
HEARTBEAT_INTERVAL = 5.0
# SIGTERM 宽限期（秒）：超时未退出则 SIGKILL
TERMINATE_GRACE_SECONDS = 10.0

# 允许的控制信号
CONTROL_SIGNALS = {"pause", "cancel"}
# 信号 -> 预置终态
_SIGNAL_FINAL_STATUS = {"pause": "paused", "cancel": "cancelled"}

# 异常摘要文案（同时写入 crawl_task.last_error 与 crawl_task_error 流水）
_LAUNCH_FAILURE_MSG = "failed to spawn worker subprocess"
_ZOMBIE_MSG = "dispatcher recovered zombie task (heartbeat timeout)"


@dataclass
class _Worker:
    """运行中的任务子进程句柄。"""

    task_id: int
    proc: asyncio.subprocess.Process
    log_file: object
    signal_received: str | None = None
    terminate_at: float | None = None
    last_heartbeat: float = 0.0


class CrawlDispatcher:
    """任务分发调度器。"""

    def __init__(self) -> None:
        self._workers: dict[int, _Worker] = {}
        self._stopping = False
        self._last_control_poll = 0.0

    # ---- 入口 ----

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        # Windows 的 ProactorEventLoop 仅支持 SIGINT/SIGBREAK，SIGTERM 注册会抛错；
        # 生产环境为 Linux 容器，SIGTERM 正常生效。
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, self._request_shutdown)
        logger.info(
            "dispatcher started: max_workers=%d poll_interval=%.1fs",
            settings.dispatcher_max_workers,
            settings.dispatcher_poll_interval,
        )
        await self._recover_zombies()
        try:
            while not self._stopping:
                await self._tick()
                await asyncio.sleep(settings.dispatcher_poll_interval)
        finally:
            await self._shutdown_workers()
        logger.info("dispatcher stopped")

    def _request_shutdown(self) -> None:
        """信号处理器（同步）：置停止标志并立即对子进程发 SIGTERM。"""
        logger.info("shutdown requested, terminating %d worker(s)", len(self._workers))
        self._stopping = True
        for w in self._workers.values():
            w.proc.terminate()

    # ---- 主循环 ----

    async def _tick(self) -> None:
        await self._dispatch_pending()
        # M7 自主调度：检查到期调度计划并创建任务（领取即推进 next_run_at，幂等）
        await self._dispatch_schedules()
        now = time.monotonic()
        if now - self._last_control_poll >= CONTROL_POLL_INTERVAL:
            await self._inspect_workers(now)
            self._last_control_poll = now

    async def _dispatch_schedules(self) -> None:
        """到期调度计划自主触发（间隔/cron），异常由引擎内部降级记录。"""
        await schedule_engine.dispatch_due_schedules()

    async def _dispatch_pending(self) -> None:
        """领取 pending 任务并拉起子进程（最多补足到 max_workers）。"""
        slots = settings.dispatcher_max_workers - len(self._workers)
        if slots <= 0:
            return
        try:
            async with session_factory() as session:
                rows = await session.execute(
                    text(
                        """
                        SELECT id FROM crawl_task
                        WHERE task_status = 'pending' AND deleted_at IS NULL
                        ORDER BY id
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                        """
                    ),
                    {"limit": slots},
                )
                task_ids = [int(r.id) for r in rows.fetchall()]
                if not task_ids:
                    await session.commit()
                    return
                for tid in task_ids:
                    await session.execute(
                        text(
                            """
                            UPDATE crawl_task
                            SET task_status = 'running',
                                heartbeat_at = NOW(),
                                started_at = COALESCE(started_at, NOW())
                            WHERE id = :tid
                            """
                        ),
                        {"tid": tid},
                    )
                await session.commit()
        except Exception:
            logger.exception("failed to claim pending tasks")
            return
        for tid in task_ids:
            await self._spawn(tid)

    async def _spawn(self, task_id: int) -> None:
        """拉起采集子进程，stdout/stderr 合并重定向到独立日志文件。"""
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        # 追加模式：断点续爬时保留历史日志；句柄随子进程生命周期保持打开，
        # 在 _reap / _shutdown_workers 中关闭（无法用 with 包裹整个子进程生命周期）
        log_file = open(_LOG_DIR / f"task_{task_id}.log", "ab", buffering=0)  # noqa: SIM115
        cmd = [
            sys.executable,
            "-m",
            "crawler.cli",
            "run",
            "--task-id",
            str(task_id),
            "--log-level",
            "INFO",
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=log_file,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception:
            log_file.close()
            logger.exception("failed to spawn worker for task %s", task_id)
            await self._mark_launch_failure(task_id)
            return
        self._workers[task_id] = _Worker(
            task_id=task_id, proc=proc, log_file=log_file, last_heartbeat=time.monotonic()
        )
        # 回填子进程 PID（供运维排查）
        try:
            async with session_factory() as session:
                await session.execute(
                    text("UPDATE crawl_task SET worker_pid = :pid WHERE id = :tid"),
                    {"pid": proc.pid, "tid": task_id},
                )
                await session.commit()
        except Exception:
            logger.exception("failed to record worker_pid for task %s", task_id)
        logger.info("task %s spawned (pid=%s)", task_id, proc.pid)

    async def _mark_launch_failure(self, task_id: int) -> None:
        """子进程拉起失败：任务置 failed 并记录异常，避免 pending 死循环重试。"""
        try:
            async with session_factory() as session:
                await session.execute(
                    text(
                        """
                        UPDATE crawl_task
                        SET task_status = 'failed', completed_at = NOW(), last_error = :err
                        WHERE id = :tid AND task_status = 'running'
                        """
                    ),
                    {"tid": task_id, "err": _LAUNCH_FAILURE_MSG},
                )
                await repositories.ErrorRepository.record_task_error(
                    session,
                    task_id=task_id,
                    stage="dispatcher",
                    error_type="launch_failure",
                    message=_LAUNCH_FAILURE_MSG,
                )
                await session.commit()
        except Exception:
            logger.exception("failed to mark launch failure for task %s", task_id)

    # ---- 巡检与回收 ----

    async def _inspect_workers(self, now: float) -> None:
        """巡检运行中子进程：退出回收 / 控制信号 / 心跳刷新。"""
        for task_id in list(self._workers):
            w = self._workers[task_id]
            if w.proc.returncode is not None:
                await self._reap(task_id, w)
                continue
            # SIGTERM 宽限期：超时未退出则 SIGKILL（记录流水供排查数据不完整原因）
            if w.terminate_at is not None:
                if now - w.terminate_at > TERMINATE_GRACE_SECONDS:
                    logger.warning("task %s did not exit after SIGTERM, sending SIGKILL", task_id)
                    await self._record_force_kill(task_id)
                    w.proc.kill()
                continue
            signal_name = await self._consume_signal(task_id)
            if signal_name in _SIGNAL_FINAL_STATUS:
                await self._prearm_final(task_id, _SIGNAL_FINAL_STATUS[signal_name])
                w.signal_received = signal_name
                w.terminate_at = now
                # Linux 下 SIGTERM 触发 Scrapy 优雅关闭（spider_closed 保存 JOBDIR）；
                # Windows 下 SIGTERM 为强制终止，不保证 JOBDIR 落盘（生产为 Linux 容器）。
                w.proc.terminate()
                logger.info(
                    "task %s signal=%s -> status preset, SIGTERM sent (pid=%s)",
                    task_id,
                    signal_name,
                    w.proc.pid,
                )
                continue
            if now - w.last_heartbeat >= HEARTBEAT_INTERVAL:
                await self._refresh_heartbeat(task_id)
                w.last_heartbeat = now

    async def _record_force_kill(self, task_id: int) -> None:
        """宽限期超时强杀：写异常流水（JOBDIR 可能未保存，供排查数据缺口）。"""
        try:
            async with session_factory() as session:
                await repositories.ErrorRepository.record_task_error(
                    session,
                    task_id=task_id,
                    stage="dispatcher",
                    error_type="force_killed",
                    message=(
                        "worker did not exit after SIGTERM within "
                        f"{TERMINATE_GRACE_SECONDS:.0f}s, killed with SIGKILL"
                    ),
                )
                await session.commit()
        except Exception:
            logger.exception("failed to record force kill for task %s", task_id)

    async def _reap(self, task_id: int, w: _Worker) -> None:
        """子进程已退出：回收槽位并兜底定终态。"""
        self._workers.pop(task_id, None)
        rc = w.proc.returncode
        w.log_file.close()
        try:
            async with session_factory() as session:
                row = await session.execute(
                    text("SELECT task_status FROM crawl_task WHERE id = :tid"),
                    {"tid": task_id},
                )
                current = row.scalar()
                if current in ("paused", "cancelled", "completed", "failed"):
                    # 终态已由 dispatcher 预置或 extension 写入，仅清理 worker_pid
                    await session.execute(
                        text("UPDATE crawl_task SET worker_pid = NULL WHERE id = :tid"),
                        {"tid": task_id},
                    )
                elif current == "running":
                    # extension 未落终态（进程被强杀等）：按退出码兜底
                    final = "completed" if rc == 0 else "failed"
                    error = None
                    if final == "failed":
                        error = f"worker exited with code {rc}"
                        await repositories.ErrorRepository.record_task_error(
                            session,
                            task_id=task_id,
                            stage="dispatcher",
                            error_type="worker_crash",
                            message=error,
                            context={"exit_code": rc},
                        )
                    await session.execute(
                        text(
                            """
                            UPDATE crawl_task
                            SET task_status = :final, completed_at = NOW(),
                                worker_pid = NULL, last_error = COALESCE(last_error, :err)
                            WHERE id = :tid
                            """
                        ),
                        {"final": final, "tid": task_id, "err": error},
                    )
                await session.commit()
        except Exception:
            logger.exception("failed to reap task %s", task_id)
        logger.info(
            "task %s reaped (rc=%s signal=%s)",
            task_id,
            rc,
            w.signal_received,
        )

    async def _consume_signal(self, task_id: int) -> str | None:
        """读取并消费 control_signal（消费后置 NULL）。"""
        try:
            async with session_factory() as session:
                row = await session.execute(
                    text("SELECT control_signal FROM crawl_task WHERE id = :tid"),
                    {"tid": task_id},
                )
                signal_name = row.scalar()
                if signal_name:
                    await session.execute(
                        text("UPDATE crawl_task SET control_signal = NULL WHERE id = :tid"),
                        {"tid": task_id},
                    )
                    await session.commit()
                return signal_name
        except Exception:
            logger.exception("failed to consume control_signal for task %s", task_id)
            return None

    async def _prearm_final(self, task_id: int, status: str) -> None:
        """预置控制终态：extension 的 _finish_task 带 skip_if，不会覆盖。"""
        try:
            async with session_factory() as session:
                extra = ", completed_at = NOW()" if status == "cancelled" else ""
                await session.execute(
                    text(
                        f"""
                        UPDATE crawl_task
                        SET task_status = :status{extra}
                        WHERE id = :tid AND task_status = 'running'
                        """
                    ),
                    {"status": status, "tid": task_id},
                )
                await session.commit()
        except Exception:
            logger.exception("failed to prearm final status for task %s", task_id)

    async def _refresh_heartbeat(self, task_id: int) -> None:
        try:
            async with session_factory() as session:
                await session.execute(
                    text("UPDATE crawl_task SET heartbeat_at = NOW() WHERE id = :tid"),
                    {"tid": task_id},
                )
                await session.commit()
        except Exception:
            logger.exception("failed to refresh heartbeat for task %s", task_id)

    # ---- 僵尸恢复与优雅退出 ----

    async def _recover_zombies(self) -> None:
        """启动时回收上次 dispatcher 异常退出遗留的 running 任务（心跳超时视为僵尸）。"""
        try:
            async with session_factory() as session:
                result = await session.execute(
                    text(
                        """
                        UPDATE crawl_task
                        SET task_status = 'failed', completed_at = NOW(), worker_pid = NULL,
                            last_error = :err
                        WHERE task_status = 'running'
                          AND deleted_at IS NULL
                          AND (heartbeat_at IS NULL
                               OR heartbeat_at < NOW() - make_interval(secs => :timeout))
                        RETURNING id
                        """
                    ),
                    {
                        "timeout": settings.dispatcher_heartbeat_timeout,
                        "err": _ZOMBIE_MSG,
                    },
                )
                zombie_ids = [int(r.id) for r in result.fetchall()]
                for tid in zombie_ids:
                    await repositories.ErrorRepository.record_task_error(
                        session,
                        task_id=tid,
                        stage="dispatcher",
                        error_type="zombie_recovered",
                        message=_ZOMBIE_MSG,
                        context={"heartbeat_timeout_secs": settings.dispatcher_heartbeat_timeout},
                    )
                await session.commit()
                if zombie_ids:
                    logger.warning("recovered %s zombie running task(s)", len(zombie_ids))
        except Exception:
            logger.exception("failed to recover zombie tasks")

    async def _shutdown_workers(self) -> None:
        """优雅退出：等待所有子进程在宽限期内退出，超时 SIGKILL。"""
        for w in self._workers.values():
            if w.proc.returncode is None:
                w.proc.terminate()
        for task_id in list(self._workers):
            w = self._workers[task_id]
            try:
                await asyncio.wait_for(w.proc.wait(), timeout=TERMINATE_GRACE_SECONDS)
            except TimeoutError:
                logger.warning("task %s did not exit, sending SIGKILL", task_id)
                w.proc.kill()
                await w.proc.wait()
            w.log_file.close()
            logger.info("task %s stopped on dispatcher shutdown", task_id)
        self._workers.clear()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
    )
    asyncio.run(CrawlDispatcher().run())


if __name__ == "__main__":
    main()
