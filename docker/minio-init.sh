#!/bin/sh
# MinIO 自动初始化：创建 Bucket 与业务 AK/SK 账号（幂等，可重复执行）
set -e

ALIAS="local"
ENDPOINT="${MINIO_ENDPOINT_INIT:-http://minio:9000}"
BUCKET="${MINIO_BUCKET:-crawler-raw}"
AK="${MINIO_ACCESS_KEY:?MINIO_ACCESS_KEY is required}"
SK="${MINIO_SECRET_KEY:?MINIO_SECRET_KEY is required}"

# 先注册别名（mc ready 会持续重试不退出，必须在进入轮询前完成别名配置）
mc alias set "$ALIAS" "$ENDPOINT" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1

# 等待 MinIO 就绪
until mc ready "$ALIAS" 2>/dev/null; do
  echo "waiting for minio..."
  sleep 2
done

# 创建 Bucket（已存在则忽略）
mc mb --ignore-existing "$ALIAS/$BUCKET"

# 创建业务专用 AK/SK 账号（已存在则跳过），并挂载桶级读写策略
if mc admin user info "$ALIAS" "$AK" >/dev/null 2>&1; then
  echo "user $AK already exists, skip creation"
else
  mc admin user add "$ALIAS" "$AK" "$SK"
fi
mc admin policy attach "$ALIAS" readwrite --user "$AK"

echo "minio init done: bucket=$BUCKET user=$AK"
exit 0
