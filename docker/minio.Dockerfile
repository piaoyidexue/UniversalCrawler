# MinIO 服务器镜像（本地构建，零网络依赖）
#
# 背景：MinIO 官方已于 2026 年 9 月从 Docker Hub 与 Quay 下架全部公开镜像，
# 官方 GitHub Releases 仍提供各平台二进制。构建前请先在宿主机执行：
#   powershell -ExecutionPolicy Bypass -File scripts\fetch_minio_binaries.ps1
# 将官方 Linux 二进制下载到 docker/bin/，随后 COPY 进镜像（构建过程无需联网）。

FROM debian:12-slim

# 官方 GitHub Releases 二进制（linux-amd64）
COPY bin/minio /usr/local/bin/minio
COPY bin/mc /usr/local/bin/mc
RUN chmod +x /usr/local/bin/minio /usr/local/bin/mc

# 入口脚本：配置 mc 本地别名后启动服务器（健康检查依赖 `mc ready local`）
COPY minio-entrypoint.sh /usr/local/bin/minio-entrypoint.sh
# 初始化脚本：供 minio-init 一次性容器复用（创建 Bucket 与业务 AK/SK）
COPY minio-init.sh /usr/local/bin/minio-init.sh
RUN chmod +x /usr/local/bin/minio-entrypoint.sh /usr/local/bin/minio-init.sh

# 暴露 S3 API 与 Web 控制台
EXPOSE 9000 9001

VOLUME ["/data"]

ENTRYPOINT ["/usr/local/bin/minio-entrypoint.sh"]
CMD ["server", "/data", "--console-address", ":9001"]
