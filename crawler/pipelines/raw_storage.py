"""异步非阻塞 MinIO CAS 存储 Pipeline。

- 计算未压缩 body 的 SHA-256，CAS Key 固定为 `blobs/{h[:2]}/{h[2:4]}/{h}.html.gz`；
- 内存热缓存 + `stat_object` 双重存在性检查，已存在直接复用（跨任务内容去重）；
- gzip 压缩与 MinIO 上传均通过 `asyncio.to_thread` 隔离，禁止阻塞事件循环；
- 上传失败直接抛异常，阻止后续 PostgresStoragePipeline 执行（杜绝脏数据）；
- 禁止在 MinIO 生成 headers.json 小文件，响应头随 crawl_page.response_headers 落 PG。
"""

import asyncio
import gzip
import hashlib

from minio import Minio

from crawler.storage import minio_client as mc

# 内存热缓存上限：超过后整体清空（与 stat_object 形成两级检查）
_KNOWN_HASH_LIMIT = 50_000


def build_cas_key(content_hash: str) -> str:
    """根据内容哈希构造 CAS 对象键。"""
    return f"blobs/{content_hash[:2]}/{content_hash[2:4]}/{content_hash}.html.gz"


class RawStoragePipeline:
    """原始网页 Gzip 压缩 + CAS 去重上传 MinIO。"""

    def __init__(self, minio_client: Minio, bucket: str):
        self.minio = minio_client
        self.bucket = bucket
        self._known_hashes: set[str] = set()

    @classmethod
    def from_crawler(cls, crawler):
        return cls(mc.build_minio_client(), crawler.settings.get("MINIO_BUCKET", "crawler-raw"))

    async def _upload_if_absent(self, object_name: str, body: bytes) -> bool:
        """压缩并上传；返回 True 表示本次新上传，False 表示对象已存在被复用。"""
        content_hash = hashlib.sha256(body).hexdigest()

        # 一级检查：内存热缓存
        if content_hash in self._known_hashes:
            return False

        # 二级检查：MinIO stat_object（同步 SDK，线程池隔离）
        exists = await asyncio.to_thread(mc.object_exists, self.minio, self.bucket, object_name)
        if exists:
            self._remember(content_hash)
            return False

        # CPU 密集压缩放入线程池
        compressed = await asyncio.to_thread(gzip.compress, body, 6)
        # 上传失败将抛出异常并中断后续 Pipeline
        await asyncio.to_thread(
            mc.put_object_bytes, self.minio, self.bucket, object_name, compressed
        )
        self._remember(content_hash)
        return True

    def _remember(self, content_hash: str) -> None:
        if len(self._known_hashes) > _KNOWN_HASH_LIMIT:
            self._known_hashes.clear()
        self._known_hashes.add(content_hash)

    async def process_item(self, item):
        # 失败 Item（含 last_error、无 body）不入 CAS，直接透传由 PostgresStoragePipeline 落库
        if "last_error" in item:
            return item
        body: bytes = item["body"]
        content_hash = hashlib.sha256(body).hexdigest()
        object_name = build_cas_key(content_hash)

        await self._upload_if_absent(object_name, body)

        item["content_hash"] = content_hash
        item["content_length"] = len(body)
        item["compression"] = "gzip"
        item["raw_storage_key"] = object_name
        return item
