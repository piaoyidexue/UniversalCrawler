"""结构化内容检索、版本对比与离线重解析 API。

- 标题模糊搜索走 `pg_trgm` GIN 索引（ILIKE + similarity 排序）；
- 重解析仅插入新的 crawl_parse_task 记录，由常驻 ParseWorker 异步消费，
  Web 进程绝不执行解析（保持事件循环零阻塞）；
- 导出接口流式生成 JSONL/CSV，分批读库防内存峰值。
"""

import csv
import io
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import (
    ContentItem,
    ContentVersion,
    PageResponse,
    ParseTaskItem,
    ReparseRequest,
    ReparseResponse,
)
from crawler.workers.maintenance import trigger_reparse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["contents"], dependencies=[Depends(get_current_user)])

CONTENT_COLUMNS = """
    cpc.id, cpc.page_id, cp.task_id, cp.final_url, cpc.page_type, cpc.confidence,
    cpc.title, cpc.description, cpc.author, cpc.publish_time, cpc.language,
    cpc.parser_version, cpc.parsed_at
"""

# 导出流式分批大小
_EXPORT_BATCH = 500
# 导出最大行数保护
_EXPORT_MAX_ROWS = 100_000


def _build_content_filter(
    page_type: str | None,
    task_id: int | None,
    parser_version: str | None,
    confidence_min: float | None,
    confidence_max: float | None,
    keyword: str | None,
) -> tuple[list[str], dict]:
    where = ["1=1"]
    params: dict = {}
    if page_type:
        where.append("cpc.page_type = :pt")
        params["pt"] = page_type
    if task_id is not None:
        where.append("cp.task_id = :tid")
        params["tid"] = task_id
    if parser_version:
        where.append("cpc.parser_version = :pv")
        params["pv"] = parser_version
    if confidence_min is not None:
        where.append("cpc.confidence >= :cmin")
        params["cmin"] = confidence_min
    if confidence_max is not None:
        where.append("cpc.confidence <= :cmax")
        params["cmax"] = confidence_max
    if keyword:
        where.append("cpc.title ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    return where, params


@router.get("/contents", response_model=PageResponse[ContentItem])
async def list_contents(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = Query(
        default=None, max_length=100, description="标题模糊搜索（pg_trgm）"
    ),
    page_type: str | None = Query(default=None, max_length=50),
    task_id: int | None = Query(default=None),
    parser_version: str | None = Query(default=None, max_length=50),
    confidence_min: float | None = Query(default=None, ge=0, le=1),
    confidence_max: float | None = Query(default=None, ge=0, le=1),
) -> PageResponse[ContentItem]:
    """结构化内容检索：标题 pg_trgm 模糊搜索 + 多维筛选。"""
    where, params = _build_content_filter(
        page_type, task_id, parser_version, confidence_min, confidence_max, keyword
    )
    where_sql = " AND ".join(where)
    # 有关键词时按 pg_trgm 相似度排序，否则按最新解析时间
    order = "similarity(cpc.title, :sim_kw) DESC" if keyword else "cpc.id DESC"
    order_params = {**params, "sim_kw": keyword} if keyword else params

    total = (
        await session.execute(
            text(
                f"""
                SELECT COUNT(*) FROM crawl_page_content cpc
                JOIN crawl_page cp ON cp.id = cpc.page_id
                WHERE {where_sql}
                """
            ),
            params,
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {CONTENT_COLUMNS}
                FROM crawl_page_content cpc
                JOIN crawl_page cp ON cp.id = cpc.page_id
                WHERE {where_sql}
                ORDER BY {order}
                LIMIT :limit OFFSET :offset
                """
            ),
            {**order_params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[ContentItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/contents/export")
async def export_contents(
    session: DbSession,
    fmt: str = Query(default="jsonl", pattern="^(jsonl|csv)$", alias="format"),
    keyword: str | None = Query(default=None, max_length=100),
    page_type: str | None = Query(default=None, max_length=50),
    task_id: int | None = Query(default=None),
    parser_version: str | None = Query(default=None, max_length=50),
    max_rows: int = Query(default=_EXPORT_MAX_ROWS, ge=1, le=_EXPORT_MAX_ROWS),
) -> StreamingResponse:
    """流式导出结构化内容（JSONL / CSV）。"""
    where, params = _build_content_filter(page_type, task_id, parser_version, None, None, keyword)
    where_sql = " AND ".join(where)

    if fmt == "jsonl":

        async def gen_jsonl():
            offset = 0
            exported = 0
            while exported < max_rows:
                batch = (
                    await session.execute(
                        text(
                            f"""
                            SELECT {CONTENT_COLUMNS}
                            FROM crawl_page_content cpc
                            JOIN crawl_page cp ON cp.id = cpc.page_id
                            WHERE {where_sql}
                            ORDER BY cpc.id
                            LIMIT :limit OFFSET :offset
                            """
                        ),
                        {**params, "limit": _EXPORT_BATCH, "offset": offset},
                    )
                ).fetchall()
                if not batch:
                    break
                for r in batch:
                    row = dict(r._mapping)
                    row["publish_time"] = (
                        row["publish_time"].isoformat() if row["publish_time"] else None
                    )
                    row["parsed_at"] = row["parsed_at"].isoformat() if row["parsed_at"] else None
                    yield json.dumps(row, ensure_ascii=False) + "\n"
                    exported += 1
                    if exported >= max_rows:
                        break
                offset += _EXPORT_BATCH
            await session.close()

        return StreamingResponse(
            gen_jsonl(),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": 'attachment; filename="contents.jsonl"'},
        )

    async def gen_csv():
        offset = 0
        exported = 0
        buffer = io.StringIO()
        writer = None
        while exported < max_rows:
            batch = (
                await session.execute(
                    text(
                        f"""
                        SELECT {CONTENT_COLUMNS}
                        FROM crawl_page_content cpc
                        JOIN crawl_page cp ON cp.id = cpc.page_id
                        WHERE {where_sql}
                        ORDER BY cpc.id
                        LIMIT :limit OFFSET :offset
                        """
                    ),
                    {**params, "limit": _EXPORT_BATCH, "offset": offset},
                )
            ).fetchall()
            if not batch:
                break
            if writer is None:
                writer = csv.DictWriter(buffer, fieldnames=list(dict(batch[0]._mapping)))
                writer.writeheader()
            for r in batch:
                row = dict(r._mapping)
                row["publish_time"] = row["publish_time"].isoformat() if row["publish_time"] else ""
                row["parsed_at"] = row["parsed_at"].isoformat() if row["parsed_at"] else ""
                writer.writerow(row)
                exported += 1
                if exported >= max_rows:
                    break
            offset += _EXPORT_BATCH
            chunk = buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
            if chunk:
                yield chunk
        tail = buffer.getvalue()
        if tail:
            yield tail
        await session.close()

    return StreamingResponse(
        gen_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="contents.csv"'},
    )


@router.get("/contents/{page_id}/versions", response_model=list[ContentVersion])
async def get_content_versions(page_id: int, session: DbSession) -> list[ContentVersion]:
    """同一 page_id 下所有 parser_version 的结构化结果（版本对比视图）。"""
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {CONTENT_COLUMNS}, cpc.content, cpc.metadata
                FROM crawl_page_content cpc
                JOIN crawl_page cp ON cp.id = cpc.page_id
                WHERE cpc.page_id = :pid
                ORDER BY cpc.parser_version
                """
            ),
            {"pid": page_id},
        )
    ).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="no content versions for this page")
    return [
        ContentVersion(**{**dict(r._mapping), "metadata": dict(r.metadata) if r.metadata else {}})
        for r in rows
    ]


@router.get("/parse-tasks", response_model=PageResponse[ParseTaskItem])
async def list_parse_tasks(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None, description="pending/running/failed/completed"),
    parser_version: str | None = Query(default=None, max_length=50),
) -> PageResponse[ParseTaskItem]:
    """离线解析队列状态（含失败信息）。"""
    where = ["1=1"]
    params: dict = {}
    if status:
        if status not in ("pending", "running", "failed", "completed", "retry"):
            raise HTTPException(status_code=422, detail=f"invalid status: {status}")
        where.append("cpt.status = :status")
        params["status"] = status
    if parser_version:
        where.append("cpt.parser_version = :pv")
        params["pv"] = parser_version
    where_sql = " AND ".join(where)

    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM crawl_parse_task cpt WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT cpt.id, cpt.page_id, cp.final_url, cpt.parser_type, cpt.parser_version,
                       cpt.status, cpt.retry_count, cpt.error_message,
                       cpt.created_at, cpt.started_at, cpt.completed_at
                FROM crawl_parse_task cpt
                LEFT JOIN crawl_page cp ON cp.id = cpt.page_id
                WHERE {where_sql}
                ORDER BY cpt.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[ParseTaskItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/parse-tasks/reparse", response_model=ReparseResponse)
async def trigger_reparse_api(
    body: ReparseRequest,
) -> ReparseResponse:
    """批量触发离线重解析（仅入队，ParseWorker 异步消费）。"""
    if not any((body.task_id, body.page_type, body.page_ids)):
        raise HTTPException(
            status_code=422, detail="at least one of task_id/page_type/page_ids is required"
        )
    count = await trigger_reparse(
        task_id=body.task_id,
        page_type=body.page_type,
        page_ids=body.page_ids,
        parser_type=body.parser_type,
        parser_version=body.parser_version,
    )
    return ReparseResponse(
        created_count=count,
        parser_version=body.parser_version,
        message=f"{count} reparse tasks enqueued for parser_version={body.parser_version}",
    )
