"""libtorrent 元数据获取服务（BEP 9 / BEP 10）。

- 常驻 lt.session（懒创建），upload_mode 只取元数据不下载文件内容；
- fetch 为同步阻塞方法，由 Worker 经 asyncio.to_thread 调用（libtorrent 线程安全）；
- 获取成功后顺带记录 Peer 观测（num_seeds / num_peers），随后立即移除 torrent；
- save_path 指向独立临时目录，杜绝元数据模式偶发空文件污染业务目录。
"""

import logging
import tempfile
import time

import libtorrent as lt

from crawler.bt.constants import (
    COLLECT_USER_AGENT,
    DEFAULT_TRACKERS,
    MAX_FILES_PER_RESOURCE,
)
from crawler.bt.magnet import TorrentFile, TorrentMeta, parse_magnet
from crawler.core.config import settings

logger = logging.getLogger(__name__)


class MetadataTimeoutError(TimeoutError):
    """超时仍未从 Swarm 获取到元数据（不代表资源永久失效）。"""


class MetadataFetcher:
    """单会话元数据获取器：可注入 save_path；测试以假 fetcher 替换整个对象。"""

    def __init__(self, save_path: str | None = None) -> None:
        self._session: lt.session | None = None
        self._save_path = save_path or tempfile.mkdtemp(prefix="bt-meta-")

    def _ensure_session(self) -> lt.session:
        if self._session is None:
            self._session = lt.session(
                {
                    "user_agent": COLLECT_USER_AGENT,
                    "alert_mask": lt.alert.category_t.error_notification
                    | lt.alert.category_t.status_notification,
                    # 随机监听端口：多实例并存不冲突；DHT 默认启用
                    "listen_interfaces": settings.bt_listen_interfaces,
                }
            )
        return self._session

    def fetch(self, magnet_uri: str, timeout: float = 90.0) -> tuple[TorrentMeta, dict]:
        """同步获取元数据，返回 (TorrentMeta, 观测 dict)；超时抛 MetadataTimeoutError。"""
        session = self._ensure_session()
        info = parse_magnet(magnet_uri)
        params = lt.parse_magnet_uri(info.magnet_uri)
        params.flags |= lt.torrent_flags.upload_mode
        params.save_path = self._save_path
        if not params.trackers:
            params.trackers = list(DEFAULT_TRACKERS)
        handle = session.add_torrent(params)
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                status = handle.status()
                if status.has_metadata:
                    meta = self._build_meta(handle.torrent_file())
                    observation = {
                        "seeders": status.num_seeds,
                        "leechers": max(status.num_peers - status.num_seeds, 0),
                        "peer_count": status.num_peers,
                    }
                    return meta, observation
                time.sleep(0.5)
            raise MetadataTimeoutError(
                f"metadata acquisition timed out after {timeout:.0f}s: {info.dedup_hash}"
            )
        finally:
            session.remove_torrent(handle)

    def _build_meta(self, torrent_info: lt.torrent_info) -> TorrentMeta:
        hashes = torrent_info.info_hashes()
        files = torrent_info.files()
        if files.num_files() > MAX_FILES_PER_RESOURCE:
            raise ValueError(f"too many files: {files.num_files()}")
        file_list = [
            TorrentFile(index=i, path=files.file_path(i), size=files.file_size(i))
            for i in range(files.num_files())
        ]
        return TorrentMeta(
            name=torrent_info.name(),
            info_hash_v1=str(hashes.v1) if hashes.has_v1() else None,
            info_hash_v2=str(hashes.v2) if hashes.has_v2() else None,
            total_size=torrent_info.total_size(),
            piece_length=torrent_info.piece_length(),
            files=file_list,
            trackers=[t.url for t in torrent_info.trackers()],
        )

    def close(self) -> None:
        """释放会话（进程退出时调用；临时目录由 OS 清理策略回收）。"""
        self._session = None
