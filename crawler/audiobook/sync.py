"""手动采集 CLI：小批量真实入库与冒烟验证。

用法（工作目录必须为项目根，.env 才生效）：
    uv run python -m crawler.audiobook.sync --source librivox --max-pages 2
    uv run python -m crawler.audiobook.sync            # 全部启用的适配源

NullPool 独立引擎：CLI 一次性进程不复用全局池，避免事件循环污染。
"""

import argparse
import asyncio
import json

from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from crawler.audiobook.sync_service import AudiobookSyncService
from crawler.core.config import settings


async def _run(source_codes: list[str] | None, max_pages: int | None) -> None:
    engine = create_async_engine(str(settings.pg_dsn), poolclass=pool.NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    service = AudiobookSyncService(session_factory=factory)
    try:
        job_id = await service.run_sync("manual", source_codes, max_pages)
        async with factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT id, status, stats, error_message FROM ab_sync_job WHERE id = :jid"
                    ),
                    {"jid": job_id},
                )
            ).fetchone()
        print(json.dumps(dict(row._mapping), ensure_ascii=False, indent=2, default=str))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="有声书元数据手动采集")
    parser.add_argument(
        "--source", action="append", dest="sources", help="数据源 code（可重复，缺省全部启用源）"
    )
    parser.add_argument("--max-pages", type=int, default=None, help="覆盖每源最大页数（冒烟用）")
    args = parser.parse_args()
    asyncio.run(_run(args.sources, args.max_pages))


if __name__ == "__main__":
    main()
