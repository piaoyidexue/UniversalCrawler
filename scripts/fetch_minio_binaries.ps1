# 下载 MinIO 服务器与 mc 客户端 Linux 二进制到 docker/bin/（供本地镜像构建使用）
# 背景：MinIO 官方 Docker 镜像已下架，本脚本从官方 GitHub Releases 拉取二进制。
# 用法：powershell -ExecutionPolicy Bypass -File scripts\fetch_minio_binaries.ps1

$ErrorActionPreference = "Stop"
$BinDir = Join-Path $PSScriptRoot "..\docker\bin"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

$Downloads = @(
    @{
        Url  = "https://github.com/minio/minio/releases/download/RELEASE.2025-09-07T16-13-09Z/minio.linux-amd64.RELEASE.2025-09-07T16-13-09Z"
        Dest = "minio"
    },
    @{
        Url  = "https://github.com/minio/mc/releases/download/RELEASE.2025-08-13T08-35-41Z/mc.linux-amd64.RELEASE.2025-08-13T08-35-41Z"
        Dest = "mc"
    }
)

foreach ($d in $Downloads) {
    $dest = Join-Path $BinDir $d.Dest
    if (Test-Path $dest) {
        Write-Host "skip (exists): $dest"
        continue
    }
    Write-Host "downloading: $($d.Url)"
    Invoke-WebRequest -Uri $d.Url -OutFile $dest -UseBasicParsing -TimeoutSec 600
    Write-Host "saved: $dest"
}
Write-Host "done. binaries in $BinDir"
