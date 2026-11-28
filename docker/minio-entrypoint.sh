#!/bin/sh
# MinIO 容器入口：先配置 mc 别名（供 `mc ready local` 健康检查使用），再启动服务器
mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1 || true
exec minio "$@"
