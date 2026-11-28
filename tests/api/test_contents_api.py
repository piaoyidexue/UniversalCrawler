"""内容检索 / MinIO 快照读取 / 离线重解析触发测试（T6.15）。

覆盖：
- 内容库分页检索与导出（JSONL/CSV）；
- 页面原始快照从 MinIO 解压读取（gzip 往返）与下载；
- 批量重解析触发（入队 crawl_parse_task，供 ParseWorker 消费）；
- 多版本查询接口。
"""

import gzip
import hashlib

from httpx import AsyncClient
from sqlalchemy import text


async def _create_task(client: AsyncClient, headers: dict, name: str) -> int:
    resp = await client.post(
        "/api/v1/tasks",
        headers=headers,
        json={"task_name": name, "seed_urls": ["https://example.com/"]},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _insert_page(
    session,
    task_id: int,
    *,
    url: str = "https://example.com/page",
    content_hash: str | None = None,
    raw_storage_key: str | None = None,
    compression: str = "gzip",
    encoding: str | None = "utf-8",
    content_length: int | None = None,
) -> int:
    """插入 crawl_url + crawl_page，返回 page_id。"""
    url_hash = hashlib.sha256(url.encode()).hexdigest()
    url_id = (
        await session.execute(
            text(
                """
                INSERT INTO crawl_url (
                    task_id, url, normalized_url, url_hash, domain, depth, status
                )
                VALUES (:tid, :u, :u, :uh, 'example.com', 0, 'completed')
                RETURNING id
                """
            ),
            {"tid": task_id, "u": url, "uh": url_hash},
        )
    ).scalar_one()
    page_id = (
        await session.execute(
            text(
                """
                INSERT INTO crawl_page
                    (task_id, url_id, final_url, status_code, content_type, encoding,
                     content_length, content_hash, compression, raw_storage_key)
                VALUES
                    (:tid, :uid, :u, 200, 'text/html', :enc, :clen, :chash, :comp, :key)
                RETURNING id
                """
            ),
            {
                "tid": task_id,
                "uid": url_id,
                "u": url,
                "enc": encoding,
                "clen": content_length,
                "chash": content_hash,
                "comp": compression,
                "key": raw_storage_key,
            },
        )
    ).scalar_one()
    await session.commit()
    return page_id


async def test_list_contents_pagination(client: AsyncClient, auth_headers: dict) -> None:
    """内容库分页接口返回标准 PageResponse。"""
    resp = await client.get(
        "/api/v1/contents", headers=auth_headers, params={"page": 1, "page_size": 5}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["page"] == 1
    assert data["page_size"] == 5
    assert len(data["items"]) <= 5
    assert "total" in data


async def test_export_jsonl_csv(client: AsyncClient, auth_headers: dict) -> None:
    """导出接口返回 JSONL / CSV 内容。"""
    resp = await client.get(
        "/api/v1/contents/export", headers=auth_headers, params={"format": "jsonl"}
    )
    assert resp.status_code == 200
    first_line = resp.text.splitlines()[0] if resp.text else ""
    if first_line:
        assert first_line.startswith("{")  # JSONL 每行一个 JSON 对象

    resp = await client.get(
        "/api/v1/contents/export", headers=auth_headers, params={"format": "csv"}
    )
    assert resp.status_code == 200
    if resp.text:
        assert "id" in resp.text.splitlines()[0]  # CSV 首行表头


async def test_minio_raw_roundtrip(
    client: AsyncClient, auth_headers: dict, pg_session, cleanup_keys
) -> None:
    """页面原始快照 MinIO 写入 -> gzip 解压读取 -> 下载字节流一致。"""
    from crawler.core.config import settings
    from crawler.storage import minio_client as mc

    task_id = await _create_task(client, auth_headers, "it_raw_roundtrip")
    raw_html = b"<html><body><h1>hello raw</h1></body></html>"
    digest = hashlib.sha256(raw_html).hexdigest()
    key = f"blobs/{digest[:2]}/{digest[2:4]}/{digest}.html.gz"

    # 写入 MinIO（gzip 压缩）
    minio = mc.build_minio_client()
    import asyncio
    import io

    compressed = gzip.compress(raw_html)
    await asyncio.to_thread(
        minio.put_object,
        settings.minio_bucket,
        key,
        io.BytesIO(compressed),
        len(compressed),
        content_type="application/gzip",
    )
    cleanup_keys.append(key)

    page_id = await _insert_page(
        pg_session,
        task_id,
        content_hash=digest,
        raw_storage_key=key,
        content_length=len(raw_html),
    )

    # 解压读取
    resp = await client.get(f"/api/v1/pages/{page_id}/raw", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["page_id"] == page_id
    assert data["content_hash"] == digest
    assert data["text"] == raw_html.decode()
    assert data["size"] == len(raw_html)

    # 下载原始 .html.gz 字节流
    resp = await client.get(f"/api/v1/pages/{page_id}/raw/download", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/gzip"
    assert gzip.decompress(resp.content) == raw_html


async def test_raw_missing_page_404(client: AsyncClient, auth_headers: dict) -> None:
    """不存在的页面原始快照 404。"""
    resp = await client.get("/api/v1/pages/99999999/raw", headers=auth_headers)
    assert resp.status_code == 404


async def test_raw_without_storage_404(client: AsyncClient, auth_headers: dict, pg_session) -> None:
    """未存储原始体的页面 404。"""
    task_id = await _create_task(client, auth_headers, "it_raw_missing")
    page_id = await _insert_page(pg_session, task_id, raw_storage_key=None)
    resp = await client.get(f"/api/v1/pages/{page_id}/raw", headers=auth_headers)
    assert resp.status_code == 404


async def test_reparse_trigger_enqueues(
    client: AsyncClient, auth_headers: dict, pg_session
) -> None:
    """批量重解析触发：创建 crawl_parse_task 待消费条目。"""
    task_id = await _create_task(client, auth_headers, "it_reparse")
    page_id = await _insert_page(pg_session, task_id)

    resp = await client.post(
        "/api/v1/parse-tasks/reparse",
        headers=auth_headers,
        json={"page_ids": [page_id], "parser_type": "auto", "parser_version": "article-v2"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["created_count"] >= 1
    assert data["parser_version"] == "article-v2"

    # 解析队列可见该待解析任务
    resp = await client.get("/api/v1/parse-tasks", headers=auth_headers, params={"page_size": 100})
    assert resp.status_code == 200
    queued = {item["page_id"]: item for item in resp.json()["items"]}
    assert page_id in queued
    assert queued[page_id]["parser_version"] == "article-v2"


async def test_reparse_requires_selector(client: AsyncClient, auth_headers: dict) -> None:
    """重解析必须给出 task_id/page_type/page_ids 之一，否则 422。"""
    resp = await client.post(
        "/api/v1/parse-tasks/reparse",
        headers=auth_headers,
        json={"parser_version": "article-v2"},
    )
    assert resp.status_code == 422


async def test_content_versions(client: AsyncClient, auth_headers: dict, pg_session) -> None:
    """多版本查询：同一页面双解析版本返回两条。"""
    task_id = await _create_task(client, auth_headers, "it_versions")
    page_id = await _insert_page(pg_session, task_id)
    await pg_session.execute(
        text(
            """
            INSERT INTO crawl_page_content
                (page_id, page_type, confidence, title, parser_version)
            VALUES
                (:pid, 'article', 0.9, 'Title v1', 'article-v1'),
                (:pid, 'article', 0.95, 'Title v2', 'article-v2')
            """
        ),
        {"pid": page_id},
    )
    await pg_session.commit()

    resp = await client.get(f"/api/v1/contents/{page_id}/versions", headers=auth_headers)
    assert resp.status_code == 200
    versions = resp.json()
    assert {v["parser_version"] for v in versions} == {"article-v1", "article-v2"}
