"""URL 队列与抓取页面查询 API（含 MinIO 原始快照安全读取）。

- URL 队列分页与失败 URL 批量重试（重置状态 + 写入 retry_urls 增量补抓清单）；
- 页面列表/详情（origin -> final 跳转、响应头、出链/入链关系）；
- 原始 HTML 读取：MinIO 同步 SDK 一律 asyncio.to_thread 隔离，gzip 解压后返回
  纯文本源码（前端仅允许源码高亮或 iframe sandbox 展示，严禁直接渲染 DOM）。
"""

import asyncio
import gzip
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.schemas import (
    PageDetail,
    PageLink,
    PageRawResponse,
    PageResponse,
    PageSummary,
    UrlItem,
    UrlRetryRequest,
    UrlRetryResponse,
)
from crawler.core.config import settings
from crawler.storage import minio_client as mc
from crawler.storage import repositories

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["pages"], dependencies=[Depends(get_current_user)])

# MinIO 客户端为无状态 HTTP 封装，进程级复用即可
_minio = mc.build_minio_client()

# 原始 HTML 预览单页最大返回字节数（防超大页面打爆内存；对齐单页 5MB 抓取上限）
_MAX_RAW_PREVIEW = 5 * 1024 * 1024

# URL 队列允许的筛选状态
_URL_FILTER_STATUSES = repositories.URL_STATUSES


# ---- URL 队列 ----

URL_COLUMNS = """
    id, url, normalized_url, domain, depth, status, retry_count,
    source_url, last_error, created_at, scheduled_at, completed_at
"""


@router.get("/tasks/{task_id}/urls", response_model=PageResponse[UrlItem])
async def list_task_urls(
    task_id: int,
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    status: str | None = Query(default=None, description="按 URL 状态过滤"),
    depth: int | None = Query(default=None, ge=0, le=50),
    domain: str | None = Query(default=None, max_length=255),
    keyword: str | None = Query(default=None, max_length=200, description="URL 关键字"),
) -> PageResponse[UrlItem]:
    """分页查看任务 URL 队列（按状态/深度/域名/关键字筛选）。"""
    task = await repositories.TaskRepository.get_task(session, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")

    where = ["task_id = :tid"]
    params: dict = {"tid": task_id}
    if status:
        if status not in _URL_FILTER_STATUSES:
            raise HTTPException(status_code=422, detail=f"invalid url status: {status}")
        where.append("status = :status")
        params["status"] = status
    if depth is not None:
        where.append("depth = :depth")
        params["depth"] = depth
    if domain:
        where.append("domain ILIKE :domain")
        params["domain"] = f"%{domain}%"
    if keyword:
        where.append("url ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    where_sql = " AND ".join(where)

    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM crawl_url WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT {URL_COLUMNS}
                FROM crawl_url
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[UrlItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/tasks/{task_id}/urls/retry", response_model=UrlRetryResponse)
async def retry_failed_urls(
    task_id: int, body: UrlRetryRequest, session: DbSession
) -> UrlRetryResponse:
    """批量重置失败 URL 并触发增量补抓（dispatcher 重新拉起，绕过 dupefilter 只抓清单）。"""
    task = await repositories.TaskRepository.get_task(session, task_id)
    if task is None or task.deleted_at is not None:
        raise HTTPException(status_code=404, detail="task not found")
    if task.task_status == "running":
        raise HTTPException(
            status_code=409,
            detail="cannot retry urls while task is running; pause it first",
        )

    rows = (
        await session.execute(
            text(
                """
                SELECT id, url, depth FROM crawl_url
                WHERE task_id = :tid AND status = 'failed' AND id = ANY(:ids)
                """
            ),
            {"tid": task_id, "ids": body.url_ids},
        )
    ).fetchall()
    if not rows:
        return UrlRetryResponse(
            reset_count=0, task_status=task.task_status, message="no failed urls matched"
        )

    # 1. 重置 URL 状态（清除错误信息与完成时间，重试次数 +1）
    await session.execute(
        text(
            """
            UPDATE crawl_url
            SET status = 'pending', last_error = NULL, completed_at = NULL,
                retry_count = retry_count + 1
            WHERE id = ANY(:ids)
            """
        ),
        {"ids": [int(r.id) for r in rows]},
    )
    # 1.5 修复任务统计：这些 URL 从 failed 重新入队，失败计数同步扣减
    # （补抓后按实际结果经 Stats 增量回填：成功 +crawled，再次失败 +failed）
    await session.execute(
        text(
            """
            UPDATE crawl_task
            SET failed_urls = GREATEST(failed_urls - :n, 0)
            WHERE id = :tid
            """
        ),
        {"n": len(rows), "tid": task_id},
    )
    # 2. 写入一次性增量补抓清单（cmd_run 消费后清除）
    retry_entries = [{"url": r.url, "depth": int(r.depth)} for r in rows]
    await session.execute(
        text(
            """
            UPDATE crawl_task
            SET config = jsonb_set(COALESCE(config, '{}'), '{retry_urls}', CAST(:retry AS jsonb))
            WHERE id = :tid
            """
        ),
        {"retry": json.dumps(retry_entries, ensure_ascii=False), "tid": task_id},
    )
    # 3. 任务重新进入 pending，dispatcher 自动拉起补抓（同 JOBDIR 断点续爬）
    await session.execute(
        text("UPDATE crawl_task SET task_status = 'pending' WHERE id = :tid"), {"tid": task_id}
    )
    await session.commit()
    logger.info("task %s: %s failed urls reset for retry", task_id, len(rows))
    return UrlRetryResponse(
        reset_count=len(rows),
        task_status="pending",
        message=f"{len(rows)} urls queued for incremental re-crawl",
    )


# ---- 页面查询 ----

PAGE_LIST_COLUMNS = """
    cp.id, cp.task_id, cu.url AS url, cp.final_url, cp.status_code, cp.content_type,
    cp.encoding, cp.content_length, cp.content_hash, cp.compression,
    cp.fetch_method, cp.fetch_duration, cp.fetched_at, cp.error_message
"""


def _to_page_summary(row) -> PageSummary:
    return PageSummary(**dict(row._mapping))


@router.get("/pages", response_model=PageResponse[PageSummary])
async def list_pages(
    session: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    task_id: int | None = Query(default=None),
    fetch_method: str | None = Query(default=None, description="scrapy_http / playwright"),
    keyword: str | None = Query(default=None, max_length=200, description="final_url 关键字"),
) -> PageResponse[PageSummary]:
    """分页查询抓取页面（按任务/抓取方式/URL 关键字筛选）。"""
    where = ["1=1"]
    params: dict = {}
    if task_id is not None:
        where.append("cp.task_id = :tid")
        params["tid"] = task_id
    if fetch_method:
        if fetch_method not in ("scrapy_http", "playwright"):
            raise HTTPException(status_code=422, detail=f"invalid fetch_method: {fetch_method}")
        where.append("cp.fetch_method = :fm")
        params["fm"] = fetch_method
    if keyword:
        where.append("cp.final_url ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    where_sql = " AND ".join(where)

    total = (
        await session.execute(
            text(
                f"""
                SELECT COUNT(*) FROM crawl_page cp
                JOIN crawl_url cu ON cu.id = cp.url_id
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
                SELECT {PAGE_LIST_COLUMNS}
                FROM crawl_page cp
                JOIN crawl_url cu ON cu.id = cp.url_id
                WHERE {where_sql}
                ORDER BY cp.id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    return PageResponse(
        items=[_to_page_summary(r) for r in rows], total=total, page=page, page_size=page_size
    )


async def _get_page_row(session, page_id: int):
    row = (
        await session.execute(
            text(
                f"""
                SELECT {PAGE_LIST_COLUMNS}, cp.url_id, cp.is_truncated,
                       cp.response_headers, cp.raw_storage_key
                FROM crawl_page cp
                JOIN crawl_url cu ON cu.id = cp.url_id
                WHERE cp.id = :pid
                """
            ),
            {"pid": page_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="page not found")
    return row


@router.get("/pages/{page_id}", response_model=PageDetail)
async def get_page_detail(page_id: int, session: DbSession) -> PageDetail:
    """页面详情：跳转信息、响应头与出链/入链关系。"""
    row = await _get_page_row(session, page_id)

    # 出链：本页发现的目标链接
    out_rows = (
        await session.execute(
            text(
                """
                SELECT NULL AS page_id, cu.url AS url, cpl.anchor_text
                FROM crawl_page_link cpl
                JOIN crawl_url cu ON cu.id = cpl.target_url_id
                WHERE cpl.source_page_id = :pid
                ORDER BY cpl.id
                LIMIT 500
                """
            ),
            {"pid": page_id},
        )
    ).fetchall()
    # 入链：链接到本页 URL 的其它页面
    in_rows = (
        await session.execute(
            text(
                """
                SELECT cp.id AS page_id, cp.final_url AS url, cpl.anchor_text
                FROM crawl_page_link cpl
                JOIN crawl_page cp ON cp.id = cpl.source_page_id
                WHERE cpl.target_url_id = :url_id
                ORDER BY cpl.id
                LIMIT 500
                """
            ),
            {"url_id": row.url_id},
        )
    ).fetchall()

    return PageDetail(
        **dict(row._mapping),  # url_id 为查询用额外字段，pydantic 默认忽略
        out_links=[PageLink(**dict(r._mapping)) for r in out_rows],
        in_links=[PageLink(**dict(r._mapping)) for r in in_rows],
    )


def _decode_raw(data: bytes, compression: str, encoding: str | None) -> str:
    """同步解压解码原始 HTML（供 asyncio.to_thread 隔离）。"""
    if compression == "gzip":
        try:
            data = gzip.decompress(data)
        except OSError as e:
            raise ValueError(f"failed to gunzip raw body: {e}") from e
    elif compression not in ("none", "identity", ""):
        raise ValueError(f"unsupported compression: {compression}")
    return data.decode(encoding or "utf-8", errors="replace")


@router.get("/pages/{page_id}/raw", response_model=PageRawResponse)
async def get_page_raw(page_id: int, session: DbSession) -> PageRawResponse:
    """从 MinIO 实时解压读取原始 HTML，返回纯文本源码（前端安全预览用）。"""
    row = await _get_page_row(session, page_id)
    key = row.raw_storage_key
    if not key:
        raise HTTPException(status_code=404, detail="raw body not stored for this page")
    # MinIO 同步 SDK：线程池隔离，禁止阻塞事件循环
    data = await asyncio.to_thread(mc.get_object_bytes, _minio, settings.minio_bucket, key)
    if len(data) > _MAX_RAW_PREVIEW:
        raise HTTPException(status_code=413, detail="raw body exceeds preview size limit")
    try:
        text_body = await asyncio.to_thread(
            _decode_raw, data, row.compression or "gzip", row.encoding
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return PageRawResponse(
        page_id=page_id,
        encoding=row.encoding,
        compression=row.compression or "gzip",
        content_hash=row.content_hash,
        size=len(text_body),
        text=text_body,
    )


@router.get("/pages/{page_id}/raw/download")
async def download_page_raw(page_id: int, session: DbSession) -> Response:
    """下载原始快照（原样 .html.gz 字节流）。"""
    row = await _get_page_row(session, page_id)
    key = row.raw_storage_key
    if not key:
        raise HTTPException(status_code=404, detail="raw body not stored for this page")
    data = await asyncio.to_thread(mc.get_object_bytes, _minio, settings.minio_bucket, key)
    filename = f"page_{page_id}_raw.html.gz"
    return Response(
        content=data,
        media_type="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
