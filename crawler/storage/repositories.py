"""数据库异步仓储层：任务状态流转、URL 批量去重入库、页面事务落库。

- 禁止高频单行计数更新（任务进度由 Stats 批量同步）；
- `bulk_upsert_urls` 使用 `INSERT ... ON CONFLICT (task_id, url_hash) DO NOTHING RETURNING`；
- `save_crawled_page_bundle` 在单一事务内完成 crawl_page / crawl_url /
  crawl_page_link / crawl_parse_task 写入。
"""

import json
from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from crawler.utils.hash_utils import sha256_text

# 任务状态流转
TASK_STATUSES = {"pending", "running", "paused", "completed", "failed", "cancelled"}
# URL 状态
URL_STATUSES = {"pending", "scheduled", "completed", "failed", "skipped"}


class TaskRepository:
    """抓取任务仓储。"""

    @staticmethod
    async def create_task(
        session: AsyncSession,
        *,
        task_name: str,
        seed_urls: list[str],
        allowed_domains: list[str],
        scope: str = "domain",
        max_depth: int = 3,
        max_pages: int = 1000,
        render_mode: str = "auto",
        save_raw: bool = True,
        ignore_query_params: list[str] | None = None,
        json_api_config: dict | None = None,
        parse_hint: str | None = None,
    ) -> int:
        """创建任务并写入种子 URL，返回 task_id。"""
        config = {
            "seed_urls": seed_urls,
            "allowed_domains": allowed_domains,
            "ignore_query_params": ignore_query_params or [],
        }
        if json_api_config:
            config["json_api_config"] = json_api_config
        if parse_hint:
            config["parse_hint"] = parse_hint
        row = (
            await session.execute(
                text(
                    """
                    INSERT INTO crawl_task (
                        task_name, task_status, scope, max_depth, max_pages,
                        render_mode, save_raw, config, total_urls
                    ) VALUES (
                        :task_name, 'pending', :scope, :max_depth, :max_pages,
                        :render_mode, :save_raw, CAST(:config AS jsonb), :total_urls
                    )
                    RETURNING id
                    """
                ),
                {
                    "task_name": task_name,
                    "scope": scope,
                    "max_depth": max_depth,
                    "max_pages": max_pages,
                    "render_mode": render_mode,
                    "save_raw": save_raw,
                    "config": json.dumps(config, ensure_ascii=False),
                    "total_urls": len(seed_urls),
                },
            )
        ).fetchone()
        task_id = int(row.id)

        # 种子 URL 预写入 crawl_url（pending）
        for url in seed_urls:
            await TaskRepository._upsert_url(session, task_id=task_id, url=url, depth=0)
        await session.commit()
        return task_id

    @staticmethod
    async def _upsert_url(
        session: AsyncSession,
        *,
        task_id: int,
        url: str,
        depth: int,
        source_url: str | None = None,
        normalized_url: str | None = None,
    ) -> int | None:
        """单条 URL 幂等入库，返回 url_id（已存在则返回 None）。"""
        norm = normalized_url or url
        url_hash = sha256_text(norm)
        domain = _extract_domain(url)
        row = (
            await session.execute(
                text(
                    """
                    INSERT INTO crawl_url (
                        task_id, url, normalized_url, url_hash, domain, depth, source_url
                    ) VALUES (
                        :task_id, :url, :normalized_url, :url_hash, :domain, :depth, :source_url
                    )
                    ON CONFLICT (task_id, url_hash) DO NOTHING
                    RETURNING id
                    """
                ),
                {
                    "task_id": task_id,
                    "url": url,
                    "normalized_url": norm,
                    "url_hash": url_hash,
                    "domain": domain,
                    "depth": depth,
                    "source_url": source_url,
                },
            )
        ).fetchone()
        return int(row.id) if row is not None else None

    @staticmethod
    async def bulk_upsert_urls(
        session: AsyncSession,
        *,
        task_id: int,
        urls: list[dict],
    ) -> dict[str, int]:
        """批量幂等记录发现的 URL，返回 {normalized_url: url_id} 映射。

        `urls` 每项包含：url / normalized_url / depth / source_url。
        """
        result: dict[str, int] = {}
        for entry in urls:
            norm = entry["normalized_url"]
            url_id = await TaskRepository._upsert_url(
                session,
                task_id=task_id,
                url=entry["url"],
                normalized_url=norm,
                depth=int(entry.get("depth", 0)),
                source_url=entry.get("source_url"),
            )
            if url_id is not None:
                result[norm] = url_id
        # 更新任务发现 URL 总数（批量场景低频调用，非单行高频计数）
        if result:
            await session.execute(
                text("UPDATE crawl_task SET total_urls = total_urls + :n WHERE id = :tid"),
                {"n": len(result), "tid": task_id},
            )
        return result

    @staticmethod
    async def mark_url_failed(
        session: AsyncSession,
        *,
        task_id: int,
        url: str,
        normalized_url: str,
        depth: int,
        last_error: str,
    ) -> None:
        """记录单条 URL 抓取失败：幂等入库后置 failed 状态并写入错误信息。

        失败来源包括 WAF 拦截（403/412）、其他 4xx/5xx 与下载异常（DNS/超时等），
        确保失败可见、可被 retry 接口重新入队，而不是被 HttpErrorMiddleware 静默忽略。
        """
        await TaskRepository._upsert_url(
            session,
            task_id=task_id,
            url=url,
            normalized_url=normalized_url,
            depth=depth,
        )
        await session.execute(
            text(
                """
                UPDATE crawl_url
                SET status = 'failed', last_error = :err, completed_at = NOW()
                WHERE task_id = :tid AND url_hash = :hash
                """
            ),
            {"err": last_error, "tid": task_id, "hash": sha256_text(normalized_url)},
        )

    @staticmethod
    async def get_task(session: AsyncSession, task_id: int):
        row = (
            await session.execute(
                text("SELECT * FROM crawl_task WHERE id = :tid"), {"tid": task_id}
            )
        ).fetchone()
        return row

    @staticmethod
    async def set_task_status(
        session: AsyncSession,
        task_id: int,
        status: str,
        skip_if: Iterable[str] | None = None,
        error: str | None = None,
    ) -> None:
        """任务状态流转（pending -> running -> completed/failed）。

        `skip_if`：当任务已处于这些状态时跳过更新，防止覆盖
        dispatcher 预置的控制终态（paused/cancelled）。
        `error`：置 failed 时同步写入 last_error 摘要。
        """
        if status not in TASK_STATUSES:
            raise ValueError(f"invalid task status: {status}")
        extra = ""
        if status == "running":
            extra = ", started_at = COALESCE(started_at, NOW())"
        elif status in ("completed", "failed", "cancelled"):
            extra = ", completed_at = NOW()"
        params: dict = {"status": status, "tid": task_id}
        if status == "failed" and error is not None:
            extra += ", last_error = :err"
            params["err"] = error[:500]
        sql = f"UPDATE crawl_task SET task_status = :status{extra} WHERE id = :tid"
        if skip_if:
            skip_list = list(skip_if)
            if skip_list:
                sql += " AND task_status <> ALL(CAST(:skip AS text[]))"
                params["skip"] = skip_list
        await session.execute(text(sql), params)

    @staticmethod
    async def sync_stats(
        session: AsyncSession,
        *,
        task_id: int,
        crawled_delta: int = 0,
        failed_delta: int = 0,
        discovered_delta: int = 0,
    ) -> None:
        """任务进度批量同步（增量）：每 5~10 秒或任务结束时调用，禁止高频单行更新。"""
        await session.execute(
            text(
                """
                UPDATE crawl_task
                SET crawled_urls = crawled_urls + :crawled_delta,
                    failed_urls = failed_urls + :failed_delta,
                    total_urls = total_urls + :discovered_delta
                WHERE id = :tid
                """
            ),
            {
                "crawled_delta": crawled_delta,
                "failed_delta": failed_delta,
                "discovered_delta": discovered_delta,
                "tid": task_id,
            },
        )


class PageRepository:
    """页面抓取记录仓储。"""

    @staticmethod
    async def save_crawled_page_bundle(
        session: AsyncSession,
        *,
        task_id: int,
        url_id: int,
        final_url: str,
        status_code: int,
        content_type: str | None,
        encoding: str | None,
        content_length: int,
        content_hash: str,
        compression: str,
        raw_storage_key: str,
        is_truncated: bool,
        response_headers: dict,
        fetch_method: str,
        fetch_duration: int | None,
        discovered_links: list[dict],
        url_status: str = "completed",
        parse_hint: str | None = None,
    ) -> int:
        """单一事务内写入页面抓取结果与关联数据：

        1. 插入 `crawl_page`；
        2. 更新 `crawl_url` 状态为 completed/failed；
        3. 批量写入 `crawl_page_link`（先 upsert 目标 URL）；
        4. 向 `crawl_parse_task` 插入 pending 记录（ON CONFLICT DO NOTHING）。

        任一步骤失败，调用方 rollback 即整体回滚。

        `parse_hint`：Spider 声明的解析器类型（如 json_api），直接写入
        parser_type，离线解析时跳过启发式分类。
        """
        page_row = (
            await session.execute(
                text(
                    """
                    INSERT INTO crawl_page (
                        task_id, url_id, final_url, status_code, content_type,
                        encoding, content_length, content_hash, compression,
                        raw_storage_key, is_truncated, response_headers,
                        fetch_method, fetch_duration
                    ) VALUES (
                        :task_id, :url_id, :final_url, :status_code, :content_type,
                        :encoding, :content_length, :content_hash, :compression,
                        :raw_storage_key, :is_truncated, CAST(:headers AS jsonb),
                        :fetch_method, :fetch_duration
                    )
                    RETURNING id
                    """
                ),
                {
                    "task_id": task_id,
                    "url_id": url_id,
                    "final_url": final_url,
                    "status_code": status_code,
                    "content_type": content_type,
                    "encoding": encoding,
                    "content_length": content_length,
                    "content_hash": content_hash,
                    "compression": compression,
                    "raw_storage_key": raw_storage_key,
                    "is_truncated": is_truncated,
                    "headers": json.dumps(response_headers, ensure_ascii=False),
                    "fetch_method": fetch_method,
                    "fetch_duration": fetch_duration,
                },
            )
        ).fetchone()
        page_id = int(page_row.id)

        # 更新 crawl_url 状态（completed 时清除历史失败信息，修复重试成功的记录）。
        # last_error 赋值按状态在 Python 端分支：若让 :status 同时出现在 SET 与 CASE
        # 比较中，asyncpg 会对其推断出 varchar/text 两种类型报 AmbiguousParameterError。
        clear_error = url_status == "completed"
        await session.execute(
            text(
                f"""
                UPDATE crawl_url
                SET status = :status,
                    completed_at = NOW(),
                    last_error = {"NULL" if clear_error else "last_error"},
                    retry_count = retry_count
                WHERE id = :url_id
                """
            ),
            {"status": url_status, "url_id": url_id},
        )

        # 批量写入链接关系（目标 URL 先幂等入库）
        for link in discovered_links:
            target_id = await TaskRepository._upsert_url(
                session,
                task_id=task_id,
                url=link["url"],
                normalized_url=link["url"],
                depth=int(link.get("depth", 0)),
                source_url=final_url,
            )
            if target_id is None:  # 已存在：查询其 id
                target_id = (
                    await session.execute(
                        text(
                            """
                            SELECT id FROM crawl_url
                            WHERE task_id = :tid AND url_hash = :h
                            """
                        ),
                        {"tid": task_id, "h": sha256_text(link["url"])},
                    )
                ).scalar()
            if target_id is None:
                continue
            await session.execute(
                text(
                    """
                    INSERT INTO crawl_page_link (source_page_id, target_url_id, anchor_text)
                    VALUES (:source_page_id, :target_url_id, :anchor_text)
                    ON CONFLICT (source_page_id, target_url_id) DO NOTHING
                    """
                ),
                {
                    "source_page_id": page_id,
                    "target_url_id": target_id,
                    "anchor_text": link.get("anchor_text"),
                },
            )

        # 插入解析任务（仅对可解析的 HTML 页面与 JSON 接口响应）
        # parser_version='auto' 表示版本号由解析器自身决定（真实版本写入
        # crawl_page_content）；重解析时由 trigger_reparse 声明显式版本号。
        parseable = bool(
            content_type
            and ("text/html" in content_type or "application/json" in content_type)
            and not is_truncated
        )
        if parseable:
            parser_type = parse_hint or "auto"
            await session.execute(
                text(
                    """
                    INSERT INTO crawl_parse_task (page_id, parser_type, parser_version)
                    VALUES (:page_id, :parser_type, 'auto')
                    ON CONFLICT (page_id, parser_type, parser_version) DO NOTHING
                    """
                ),
                {"page_id": page_id, "parser_type": parser_type},
            )
        return page_id


def _extract_domain(url: str) -> str:
    from urllib.parse import urlsplit

    return (urlsplit(url).hostname or "").lower()


class ErrorRepository:
    """任务异常事件流水仓储（crawl_task_error）。"""

    MAX_MESSAGE_LEN = 500

    @staticmethod
    async def record_task_error(
        session: AsyncSession,
        *,
        task_id: int | None,
        stage: str,
        error_type: str,
        message: str,
        context: dict | None = None,
    ) -> int:
        """写入一条任务异常事件（dispatch/crawl/parse/schedule 等阶段）。

        与调用方共享事务：调用方负责 commit；异常时调用方回滚。
        context 序列化为 JSONB，供排查时定位 url/page_id/exit_code 等。
        """
        row = (
            await session.execute(
                text(
                    """
                    INSERT INTO crawl_task_error (task_id, stage, error_type, message, context)
                    VALUES (:task_id, :stage, :error_type, :message, CAST(:context AS jsonb))
                    RETURNING id
                    """
                ),
                {
                    "task_id": task_id,
                    "stage": stage,
                    "error_type": error_type,
                    "message": (message or "unknown error")[: ErrorRepository.MAX_MESSAGE_LEN],
                    "context": json.dumps(context or {}, ensure_ascii=False, default=str),
                },
            )
        ).fetchone()
        return int(row.id)
