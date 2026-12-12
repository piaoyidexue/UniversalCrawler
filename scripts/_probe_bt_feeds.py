"""临时探测：Fedora RSS 原始内容与其他公开合法源可用性。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import asyncio

import feedparser
import httpx


async def probe(url: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            resp = await client.get(url)
            print(f"== {url} -> {resp.status_code}, {len(resp.content)} bytes")
            if resp.status_code != 200:
                return
            parsed = feedparser.parse(resp.text)
            print("entries:", len(parsed.entries))
            for entry in parsed.entries[:2]:
                print("  title:", entry.get("title", "")[:80])
                print("  link:", entry.get("link", "")[:120])
                links = [
                    (lnk.get("rel"), lnk.get("href", "")[:100])
                    for lnk in entry.get("links", [])
                ]
                print("  links:", links)
                print("  summary:", entry.get("summary", "")[:200])
    except Exception as exc:
        print(f"== {url} -> ERROR {type(exc).__name__}: {str(exc)[:150]}")


async def main() -> None:
    await probe("https://torrent.fedoraproject.org/rss20.xml")
    await probe("https://academictorrents.com/rss.xml")
    await probe("https://linuxtracker.org/rss.xml")


if __name__ == "__main__":
    asyncio.run(main())
