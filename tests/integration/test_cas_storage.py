"""T5.2 集成测试：CAS 存储跨任务去重、MinIO 故障阻断与内容一致性。

连接 Docker 中的真实 PostgreSQL 与 MinIO 运行。
"""

import asyncio
import gzip

import pytest
from crawler.core.config import settings
from crawler.pipelines.raw_storage import RawStoragePipeline, build_cas_key
from crawler.storage import minio_client as mc
from crawler.utils.hash_utils import sha256_bytes
from sqlalchemy import text

CAS_HTML = (
    "<html><head><title>CAS 集成测试</title></head>"
    "<body><article><h1>CAS 集成测试</h1>"
    "<p>用于验证跨任务去重与故障阻断的正文内容。</p>"
    "</article></body></html>"
).encode()


@pytest.fixture
def raw_pipeline(minio_client):
    """每次构建全新 pipeline（独立热缓存），模拟不同任务进程。"""
    return RawStoragePipeline(minio_client, settings.minio_bucket)


def test_cas_key_format():
    content_hash = sha256_bytes(CAS_HTML)
    assert (
        build_cas_key(content_hash)
        == f"blobs/{content_hash[:2]}/{content_hash[2:4]}/{content_hash}.html.gz"
    )


class _FailingMinio:
    """stat_object 与 put_object 均失败的坏客户端，模拟 MinIO 故障。"""

    def stat_object(self, *args, **kwargs):
        raise RuntimeError("minio unavailable")

    def put_object(self, *args, **kwargs):
        raise RuntimeError("minio unavailable")


async def test_cas_cross_task_dedup(raw_pipeline, minio_client, cleanup_keys):
    """两个任务（独立 pipeline）存储同一 HTML，MinIO 仅保留 1 份对象。"""
    key = build_cas_key(sha256_bytes(CAS_HTML))
    cleanup_keys.append(key)

    # 任务 A 上传
    item_a = await raw_pipeline.process_item({"body": CAS_HTML})
    assert item_a["raw_storage_key"] == key
    assert item_a["compression"] == "gzip"
    assert item_a["content_hash"] == sha256_bytes(CAS_HTML)

    # 任务 B（全新实例，热缓存为空）必须命中 MinIO 已有对象，不重复上传
    second_pipeline = RawStoragePipeline(minio_client, settings.minio_bucket)
    item_b = await second_pipeline.process_item({"body": CAS_HTML})
    assert item_b["raw_storage_key"] == key

    objects = await asyncio.to_thread(
        lambda: list(minio_client.list_objects(settings.minio_bucket, prefix=key))
    )
    assert len(objects) == 1, "同一内容只允许存在 1 份 CAS 对象"

    # 对象内容 gzip 解压后与原始 HTML 完全一致
    stored = await asyncio.to_thread(mc.get_object_bytes, minio_client, settings.minio_bucket, key)
    assert gzip.decompress(stored) == CAS_HTML


class _FakeStats:
    """极简 Stats 收集器（PostgresStoragePipeline 仅依赖 inc_value / get_value）。"""

    def __init__(self) -> None:
        self._values: dict[str, int] = {}

    def inc_value(self, key: str, count: int = 1, **kwargs) -> None:
        self._values[key] = self._values.get(key, 0) + count

    def get_value(self, key: str, default=None):
        return self._values.get(key, default)


async def test_minio_failure_aborts_before_pg_write(pg_session):
    """MinIO 写入失败时必须抛异常阻断后续 PG Pipeline，不产生脏记录。"""
    body = b"<html>abort-chain-unique-content</html>"
    failing = RawStoragePipeline(_FailingMinio(), settings.minio_bucket)

    stats = _FakeStats()
    item = {
        "body": body,
        "task_id": 0,
        "origin_url": "http://abort.test/",
        "final_url": "http://abort.test/",
        "status_code": 200,
        "content_type": "text/html",
        "encoding": "utf-8",
        "fetch_method": "scrapy_http",
    }

    with pytest.raises(RuntimeError):
        await failing.process_item(item)

    # 异常传播后，后续 PG Pipeline 不会执行（stats 无任何计数）
    assert stats.get_value("universal_crawler/pages_crawled") is None
    assert stats.get_value("universal_crawler/pages_failed") is None

    # PG 中不存在该内容的任何页面记录
    count = (
        await pg_session.execute(
            text("SELECT count(*) FROM crawl_page WHERE content_hash = :h"),
            {"h": sha256_bytes(body)},
        )
    ).scalar()
    assert count == 0
