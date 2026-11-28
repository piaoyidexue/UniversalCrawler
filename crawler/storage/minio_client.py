"""MinIO 客户端封装：同步 SDK 的薄封装（调用方必须通过 asyncio.to_thread 隔离）。"""

from minio import Minio

from crawler.core.config import settings


def build_minio_client() -> Minio:
    """基于全局配置构建 MinIO 客户端（同步 SDK）。"""
    return Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )


def object_exists(client: Minio, bucket: str, object_name: str) -> bool:
    """检查对象是否已存在（CAS 去重用）。"""
    from minio.error import S3Error

    try:
        client.stat_object(bucket, object_name)
        return True
    except S3Error as e:
        if e.code == "NoSuchKey":
            return False
        raise


def put_object_bytes(client: Minio, bucket: str, object_name: str, data: bytes) -> None:
    """上传字节对象（content_type 固定 text/html）。"""
    import io

    client.put_object(
        bucket,
        object_name,
        io.BytesIO(data),
        length=len(data),
        content_type="text/html",
    )


def get_object_bytes(client: Minio, bucket: str, object_name: str) -> bytes:
    """下载对象全部字节。"""
    resp = client.get_object(bucket, object_name)
    try:
        return resp.read()
    finally:
        resp.close()
        resp.release_conn()
