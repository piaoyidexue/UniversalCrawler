"""PostgreSQL 落库 Pipeline：接收含 raw_storage_key 的 Item，事务写入页面抓取结果。

仅在 RawStoragePipeline 成功（MinIO 对象已确保存在）之后执行。
"""

import logging

from itemadapter import ItemAdapter
from sqlalchemy import text

from crawler.storage import repositories
from crawler.storage.postgres import session_factory
from crawler.utils.hash_utils import sha256_text

logger = logging.getLogger(__name__)

# 任务级 URL 幂等落库与页面事务落库
STAT_KEY_CRAWLED = "universal_crawler/pages_crawled"
STAT_KEY_FAILED = "universal_crawler/pages_failed"
STAT_KEY_DISCOVERED = "universal_crawler/urls_discovered"


class PostgresStoragePipeline:
    """异步事务写入 crawl_page / crawl_url / crawl_page_link / crawl_parse_task。"""

    def __init__(self, stats) -> None:
        self.stats = stats

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.stats)

    async def process_item(self, item):
        data = ItemAdapter(item)
        task_id = int(data["task_id"])

        # 失败 Item：记录 crawl_url failed + last_error 并写入任务异常流水
        # （不写页面/链接/解析任务）
        if data.get("last_error"):
            try:
                async with session_factory() as session:
                    last_error = str(data["last_error"])[:500]
                    await repositories.TaskRepository.mark_url_failed(
                        session,
                        task_id=task_id,
                        url=data["origin_url"],
                        normalized_url=data.get("normalized_url") or data["origin_url"],
                        depth=int(data.get("depth", 0)),
                        last_error=last_error,
                    )
                    status_code = int(data.get("status_code") or 0)
                    await repositories.ErrorRepository.record_task_error(
                        session,
                        task_id=task_id,
                        stage="crawl",
                        error_type="http_error" if status_code >= 400 else "download_error",
                        message=last_error,
                        context={
                            "url": data["origin_url"],
                            "status_code": status_code or None,
                            "depth": int(data.get("depth", 0)),
                        },
                    )
                    await session.commit()
                self.stats.inc_value(STAT_KEY_FAILED)
            except Exception:
                logger.exception("failed to record url failure for %s", data.get("origin_url"))
            return item

        try:
            async with session_factory() as session:
                # 1. 当前 URL 幂等入库，取得 url_id
                url_id = await repositories.TaskRepository._upsert_url(
                    session,
                    task_id=task_id,
                    url=data["origin_url"],
                    normalized_url=data.get("normalized_url") or data["origin_url"],
                    depth=int(data.get("depth", 0)),
                    source_url=data.get("source_url"),
                )
                if url_id is None:  # 已存在（种子或去重）：查询已有 id
                    url_id = await self._get_url_id(session, task_id, data["origin_url"])
                if url_id is None:
                    raise RuntimeError(f"cannot resolve url_id for {data['origin_url']}")

                # 2. 单事务写入页面抓取结果与链接/解析任务
                discovered = data.get("discovered_links") or []
                await repositories.PageRepository.save_crawled_page_bundle(
                    session,
                    task_id=task_id,
                    url_id=url_id,
                    final_url=data["final_url"],
                    status_code=int(data.get("status_code") or 0),
                    content_type=data.get("content_type"),
                    encoding=data.get("encoding"),
                    content_length=int(data.get("content_length") or 0),
                    content_hash=data.get("content_hash"),
                    compression=data.get("compression", "gzip"),
                    raw_storage_key=data.get("raw_storage_key"),
                    is_truncated=bool(data.get("is_truncated", False)),
                    response_headers=data.get("headers") or {},
                    fetch_method=data.get("fetch_method"),
                    fetch_duration=data.get("fetch_duration"),
                    discovered_links=discovered,
                    parse_hint=data.get("parse_hint"),
                )
                await session.commit()

            # 3. 统计（供 TaskManagerExtension 定时批量刷盘）
            self.stats.inc_value(STAT_KEY_CRAWLED)
            if discovered:
                self.stats.inc_value(STAT_KEY_DISCOVERED, len(discovered))
        except Exception:
            self.stats.inc_value(STAT_KEY_FAILED)
            logger.exception("PostgresStoragePipeline failed for %s", data.get("final_url"))
            raise  # 抛出让 Scrapy 记入 item_error，且不产出脏数据
        return item

    @staticmethod
    async def _get_url_id(session, task_id: int, url: str) -> int | None:
        return (
            await session.execute(
                text("SELECT id FROM crawl_url WHERE task_id = :tid AND url_hash = :h"),
                {"tid": task_id, "h": sha256_text(url)},
            )
        ).scalar()
