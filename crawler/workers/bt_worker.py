"""常驻 BT 元数据 Worker（FOR UPDATE SKIP LOCKED 消费 bt_metadata_task）。

链路：领取任务 -> libtorrent 获取元数据（upload_mode，不下载文件）
    -> info hash 校验 -> 资源主表更新 + 文件清单整体替换 + Peer 观测留痕
    -> 任务 completed；异常重试至多 N 次后转 failed（资源 metadata_status 同步）。

运行：`uv run python -m crawler.workers.bt_worker`
并发：bt_config.max_concurrent_tasks 控制同时在途的元数据获取数（信号量）。
"""

import asyncio
import contextlib
import logging
import signal

from sqlalchemy import text

from crawler.bt.collect_service import apply_metadata
from crawler.bt.constants import MAX_ERROR_LEN
from crawler.bt.magnet import parse_magnet, verify_meta_hash
from crawler.bt.metadata_service import MetadataFetcher
from crawler.core.config import settings
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)


class BtWorker:
    """常驻元数据 Worker，支持多实例安全并发（SKIP LOCKED）。

    fetcher 可注入（测试传假对象，不出网）；默认懒创建 libtorrent 会话。
    """

    def __init__(
        self,
        batch_size: int | None = None,
        session_factory=None,
        fetcher=None,
        max_retries: int | None = None,
    ) -> None:
        self.batch_size = batch_size or settings.bt_worker_batch_size
        self.max_retries = settings.bt_worker_max_retries if max_retries is None else max_retries
        self.session_factory = session_factory or default_session_factory
        self.fetcher = fetcher if fetcher is not None else MetadataFetcher()

    # ---- 任务领取（原子、防重复）----

    async def _claim_batch(self, session) -> list:
        rows = (
            await session.execute(
                text(
                    """
                    WITH picked AS (
                        SELECT id
                        FROM bt_metadata_task
                        WHERE status IN ('pending', 'retry')
                        ORDER BY id
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                    )
                    UPDATE bt_metadata_task t
                    SET status = 'running', started_at = NOW()
                    FROM picked
                    WHERE t.id = picked.id
                    RETURNING t.id, t.resource_id, t.magnet_uri
                    """
                ),
                {"limit": self.batch_size},
            )
        ).fetchall()
        await session.commit()
        return rows

    async def _load_runtime_config(self) -> tuple[float, int]:
        """每批读取 bt_config（超时/并发热更新）；缺行回退 settings 默认。"""
        async with self.session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT metadata_timeout_seconds, max_concurrent_tasks "
                        "FROM bt_config WHERE id = 1"
                    )
                )
            ).fetchone()
        if row is None:
            return float(settings.bt_metadata_timeout), settings.bt_max_concurrent_tasks
        return float(row[0]), max(1, int(row[1]))

    # ---- 单任务处理 ----

    async def _handle_task(
        self,
        task_id: int,
        resource_id: int,
        magnet_uri: str,
        timeout: float,
        sem: asyncio.Semaphore,
    ) -> None:
        async with self.session_factory() as session:
            try:
                resource = (
                    await session.execute(
                        text(
                            "SELECT info_hash_v1, info_hash_v2, blocked "
                            "FROM bt_resource WHERE id = :rid"
                        ),
                        {"rid": resource_id},
                    )
                ).fetchone()
                if resource is None:
                    raise ValueError("resource not found")
                if resource.blocked:
                    # 合规封锁：不重试，直接终态
                    await session.execute(
                        text(
                            "UPDATE bt_metadata_task SET status = 'failed', "
                            "last_error = 'resource blocked', completed_at = NOW() "
                            "WHERE id = :tid"
                        ),
                        {"tid": task_id},
                    )
                    await session.commit()
                    return

                info = parse_magnet(magnet_uri)
                async with sem:
                    meta, observation = await asyncio.to_thread(
                        self.fetcher.fetch, magnet_uri, timeout
                    )
                verify_meta_hash(
                    meta,
                    expected_v1=resource.info_hash_v1 or info.info_hash_v1,
                    expected_v2=resource.info_hash_v2 or info.info_hash_v2,
                )
                # 统一落库口（与 .torrent 直解共用）：主表 ready + 文件替换 + 观测
                await apply_metadata(session, resource_id, meta, observation)
                await session.execute(
                    text(
                        "UPDATE bt_metadata_task SET status = 'completed', "
                        "completed_at = NOW(), last_error = NULL WHERE id = :tid"
                    ),
                    {"tid": task_id},
                )
                await session.commit()
                logger.info(
                    "BT metadata done resource=%s files=%s size=%s",
                    resource_id,
                    meta.file_count,
                    meta.total_size,
                )
            except Exception as exc:
                await session.rollback()
                logger.exception("BT metadata failed task=%s resource=%s", task_id, resource_id)
                await session.execute(
                    text(
                        """
                        UPDATE bt_metadata_task
                        SET status = CASE WHEN retry_count < :max_retries
                                          THEN 'retry' ELSE 'failed' END,
                            retry_count = retry_count + 1,
                            last_error = :err,
                            completed_at = CASE WHEN retry_count >= :max_retries
                                                THEN NOW() ELSE NULL END
                        WHERE id = :tid
                        """
                    ),
                    {
                        "tid": task_id,
                        "max_retries": self.max_retries,
                        "err": str(exc)[:MAX_ERROR_LEN],
                    },
                )
                # 重试耗尽时资源状态同步置 failed（pending 期间保持可重入队）
                await session.execute(
                    text(
                        "UPDATE bt_resource SET metadata_status = 'failed', updated_at = NOW() "
                        "WHERE id = :rid AND metadata_status <> 'ready' AND EXISTS "
                        "(SELECT 1 FROM bt_metadata_task WHERE id = :tid AND status = 'failed')"
                    ),
                    {"rid": resource_id, "tid": task_id},
                )
                await session.commit()

    # ---- 批处理循环 ----

    async def process_batch(self) -> int:
        async with self.session_factory() as session:
            rows = await self._claim_batch(session)
        if not rows:
            return 0
        timeout, concurrency = await self._load_runtime_config()
        sem = asyncio.Semaphore(concurrency)
        await asyncio.gather(
            *(
                self._handle_task(task_id, resource_id, magnet_uri, timeout, sem)
                for task_id, resource_id, magnet_uri in rows
            )
        )
        return len(rows)

    async def run_forever(self) -> None:
        logger.info(
            "BtWorker started: batch=%s poll=%.1fs",
            self.batch_size,
            settings.bt_worker_poll_interval,
        )
        while True:
            processed = await self.process_batch()
            if processed == 0:
                await asyncio.sleep(settings.bt_worker_poll_interval)


async def _main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    worker = BtWorker()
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
    worker.fetcher.close()
    logger.info("BtWorker stopped")


if __name__ == "__main__":
    asyncio.run(_main())
