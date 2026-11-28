"""运维恢复与数据维护脚本。

- 僵尸解析任务恢复：running 且 started_at 超过 10 分钟的任务重置为 retry；
- 历史数据批量重跑触发器：按 task_id 或 page_type 插入新 parser_version 任务；
- CAS 孤儿对象 GC：比对 MinIO blobs/ 与 crawl_page.raw_storage_key，清理超期无引用对象。

运行：`uv run python -m crawler.workers.maintenance <subcommand> ...`
"""

import argparse
import asyncio
import datetime as dt
import logging
from dataclasses import dataclass

from sqlalchemy import text

from crawler.core.config import settings
from crawler.storage import minio_client as mc
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

# 僵尸任务阈值：running 超过 10 分钟
ZOMBIE_THRESHOLD_MINUTES = 10


@dataclass
class GCResult:
    """CAS 孤儿对象 GC 统计结果。"""

    removed: int  # 命中孤儿数（dry-run 时为“将删除”数）
    referenced: int  # 被 crawl_page 引用的 key 数
    total_objects: int  # blobs/ 前缀对象总数
    retained: int  # 保留期内未命中的对象数


async def recover_zombie_parse_tasks(session_factory=default_session_factory) -> int:
    """扫描运行超时的解析任务并重置为 retry。"""
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                UPDATE crawl_parse_task
                SET status = 'retry', started_at = NULL
                WHERE status = 'running'
                  AND started_at < NOW() - INTERVAL '10 minutes'
                """
            )
        )
        await session.commit()
        count = result.rowcount or 0
        logger.info("recovered %s zombie parse tasks", count)
        return count


async def trigger_reparse(
    *,
    task_id: int | None = None,
    page_type: str | None = None,
    page_ids: list[int] | None = None,
    parser_type: str = "auto",
    parser_version: str = "article-v2",
    session_factory=default_session_factory,
) -> int:
    """批量插入新 parser_version 的解析任务（无需重新抓取）。

    - `page_ids` 指定时：直接对这些页面重解析（不要求已有旧版本内容）；
    - 否则按 task_id/page_type 筛选**已有结构化内容**的页面。
    """
    params: dict = {"parser_type": parser_type, "parser_version": parser_version}
    if page_ids:
        page_filter = "cp.id = ANY(:page_ids)"
        params["page_ids"] = list(page_ids)
    else:
        page_filter = "EXISTS (SELECT 1 FROM crawl_page_content cpc WHERE cpc.page_id = cp.id"
        if task_id is not None:
            page_filter += " AND cp.task_id = :task_id"
            params["task_id"] = task_id
        if page_type is not None:
            page_filter += " AND cpc.page_type = :page_type"
            params["page_type"] = page_type
        page_filter += ")"

    async with session_factory() as session:
        result = await session.execute(
            text(
                f"""
                INSERT INTO crawl_parse_task (page_id, parser_type, parser_version)
                SELECT cp.id, :parser_type, :parser_version
                FROM crawl_page cp
                WHERE {page_filter}
                ON CONFLICT (page_id, parser_type, parser_version) DO NOTHING
                """
            ),
            params,
        )
        await session.commit()
        count = result.rowcount or 0
        logger.info(
            "triggered %s reparse tasks (task_id=%s page_type=%s page_ids=%s parser_version=%s)",
            count,
            task_id,
            page_type,
            len(page_ids) if page_ids else None,
            parser_version,
        )
        return count


async def gc_orphan_objects(
    *, retention_hours: int = 24, dry_run: bool = True, session_factory=default_session_factory
) -> "GCResult":
    """清理 MinIO blobs/ 中无 crawl_page 引用且超过保留期的对象。

    返回 GCResult：removed（命中孤儿数）、referenced（被引用 key 数）、
    total_objects（blobs/ 前缀对象总数）。
    """
    minio = mc.build_minio_client()
    bucket = settings.minio_bucket
    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(hours=retention_hours)

    # 1. 收集全部已引用的 raw_storage_key
    async with session_factory() as session:
        rows = await session.execute(
            text(
                "SELECT DISTINCT raw_storage_key FROM crawl_page WHERE raw_storage_key IS NOT NULL"
            )
        )
        referenced = {r[0] for r in rows.fetchall()}

    # 2. 遍历 MinIO blobs/ 前缀对象（同步 SDK，线程池隔离）
    objects = await asyncio.to_thread(
        lambda: list(minio.list_objects(bucket, prefix="blobs/", recursive=True))
    )

    removed = 0
    retained = 0
    for obj in objects:
        key = obj.object_name
        if key in referenced:
            continue
        last_modified = obj.last_modified
        if last_modified is not None and last_modified > cutoff:
            retained += 1
            continue  # 保留期内，不清理
        if dry_run:
            logger.info("[dry-run] orphan object: %s", key)
            removed += 1
            continue
        await asyncio.to_thread(minio.remove_object, bucket, key)
        logger.info("removed orphan object: %s", key)
        removed += 1

    logger.info(
        "gc done: %s orphan objects %s (referenced=%s total=%s retained=%s)",
        removed,
        "dry-run" if dry_run else "removed",
        len(referenced),
        len(objects),
        retained,
    )
    return GCResult(
        removed=removed,
        referenced=len(referenced),
        total_objects=len(objects),
        retained=retained,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="maintenance", description="UniversalCrawler 运维维护脚本"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    zombie = sub.add_parser(
        "recover-zombies", help="恢复僵尸解析任务（running 超 10 分钟 -> retry）"
    )
    zombie.set_defaults(func=lambda args: asyncio.run(recover_zombie_parse_tasks()))

    reparse = sub.add_parser("reparse", help="按 task_id/page_type 触发历史数据重跑")
    reparse.add_argument("--task-id", type=int, default=None, help="限定任务 ID")
    reparse.add_argument("--page-type", default=None, help="限定页面类型（如 article）")
    reparse.add_argument("--parser-version", default="article-v2", help="新解析器版本标识")
    reparse.set_defaults(
        func=lambda args: asyncio.run(
            trigger_reparse(
                task_id=args.task_id,
                page_type=args.page_type,
                parser_version=args.parser_version,
            )
        )
    )

    gc = sub.add_parser("gc-orphans", help="CAS 孤儿对象 GC")
    gc.add_argument("--retention-hours", type=int, default=24, help="保留期（小时）")
    gc.add_argument("--no-dry-run", action="store_true", help="实际删除（默认 dry-run）")
    gc.set_defaults(
        func=lambda args: asyncio.run(
            gc_orphan_objects(retention_hours=args.retention_hours, dry_run=not args.no_dry_run)
        )
    )
    return parser


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
    )
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
