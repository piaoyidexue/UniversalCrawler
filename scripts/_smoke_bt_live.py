"""临时冒烟：Fedora 官方 RSS -> .torrent 直解 / magnet -> libtorrent 元数据（只取元数据不下载）。"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from crawler.bt.adapters.rss import RssAdapter
from crawler.bt.metadata_service import MetadataFetcher


def _print_meta(meta, obs=None) -> None:
    print("META OK:", meta.name, "files:", meta.file_count, "size:", meta.total_size)
    print("hash v1:", meta.info_hash_v1, "v2:", meta.info_hash_v2)
    if obs is not None:
        print("observation:", obs)
    for f in meta.files[:5]:
        print("  file:", f.path, f.size)


async def main() -> int:
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        adapter = RssAdapter(
            client, {"feed_url": "https://torrent.fedoraproject.org/rss20.xml"}, delay=0
        )
        items = []
        async for raw in adapter.fetch_items():
            items.extend(adapter.normalize(raw))
        torrent_items = [i for i in items if i.torrent_url]
        magnet_items = [i for i in items if i.magnet_uri]
        print(
            f"RSS items: {len(items)} "
            f"(torrent_url={len(torrent_items)}, magnet={len(magnet_items)})"
        )
        if torrent_items:
            # 官方发行版形态：下载 .torrent 元数据文件直接解析（免 DHT）
            print("torrent url:", torrent_items[0].torrent_url[:120])
            meta = await adapter.load_torrent(torrent_items[0].torrent_url)
            _print_meta(meta)
            return 0
        if not magnet_items:
            print("NO_ITEM_IN_FEED")
            return 1
        for item in magnet_items[:3]:
            print("magnet:", item.magnet_uri[:100], "title:", item.title[:60])
    fetcher = MetadataFetcher()
    try:
        meta, obs = await asyncio.to_thread(fetcher.fetch, magnet_items[0].magnet_uri, 60.0)
        _print_meta(meta, obs)
        return 0
    except Exception as exc:
        print("META FAILED:", type(exc).__name__, str(exc)[:200])
        return 2
    finally:
        fetcher.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
