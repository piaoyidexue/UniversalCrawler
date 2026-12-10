"""有声书三开放源可达性探测（LibriVox / Google Books / Open Library）。

用途：真实采集冒烟前实测三官方 API 的可达性、响应结构与字段形状，
每源仅 1 个低频请求（声明式 User-Agent），不做批量抓取、不落库。

运行：uv run python scripts/probe_audiobook_sources.py
结果：控制台摘要 + data/probe_audiobook_results.json（含首条记录，供人工研判）。
"""

import asyncio
import json
import sys
from pathlib import Path

import httpx

# 脚本直跑（python scripts/xxx.py）时仓库根不在 sys.path，手动引导
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crawler.audiobook.constants import COLLECT_USER_AGENT
from crawler.audiobook.normalize import (
    transform_google_books,
    transform_librivox,
    transform_open_library,
)

TIMEOUT = 30

# 每源一个探测请求 + 统一结构变换器 + 关键字段断言
PROBES = [
    {
        "source": "librivox",
        "url": "https://librivox.org/api/feed/audiobooks",
        "params": {"format": "json", "extended": "1", "limit": 2, "offset": 0},
        "list_key": "books",
        "transform": transform_librivox,
        "required": ["id", "title"],
    },
    {
        "source": "google_books",
        "url": "https://www.googleapis.com/books/v1/volumes",
        "params": {"q": "有声书", "langRestrict": "zh", "startIndex": 0, "maxResults": 2},
        "list_key": "items",
        "transform": transform_google_books,
        "required": ["id", "volumeInfo"],
    },
    {
        "source": "open_library",
        "url": "https://openlibrary.org/search.json",
        "params": {
            "q": "language:chi",
            "fields": "key,title,author_name,language,isbn,publisher,first_publish_year,cover_i",
            "limit": 2,
            "page": 1,
        },
        "list_key": "docs",
        "transform": transform_open_library,
        "required": ["key", "title"],
    },
]


async def probe_one(client: httpx.AsyncClient, spec: dict) -> dict:
    """单源探测：状态 / 记录数 / 首条原始记录 / 统一结构变换结果。"""
    result: dict = {"source": spec["source"], "url": spec["url"]}
    try:
        resp = await client.get(spec["url"], params=spec["params"])
        result["status"] = resp.status_code
        resp.raise_for_status()
        data = resp.json()
        records = data.get(spec["list_key"]) or []
        result["records"] = len(records)
        if records and isinstance(records[0], dict):
            first = records[0]
            result["first_raw"] = first
            result["missing_fields"] = [k for k in spec["required"] if k not in first]
            unified = spec["transform"](first)
            result["unified"] = unified
            result["transform_ok"] = unified is not None
            if unified is not None:
                # 红线自检：任何源变换结果都不得放开下载 / 预授权
                result["redline_ok"] = (
                    unified["license_status"] == "needs_review"
                    and unified["audio_download_allowed"] is False
                )
        else:
            result["error"] = f"empty or malformed '{spec['list_key']}' list"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


async def main() -> None:
    results = []
    async with httpx.AsyncClient(
        timeout=TIMEOUT, headers={"User-Agent": COLLECT_USER_AGENT}
    ) as client:
        for spec in PROBES:
            result = await probe_one(client, spec)
            results.append(result)
            status = result.get("status")
            print(f"== {spec['source']} ==")
            print(f"  [{status}] records={result.get('records', 0)}")
            if result.get("error"):
                print(f"  error: {result['error']}")
            else:
                print(f"  missing_fields={result.get('missing_fields')}")
                print(
                    f"  transform_ok={result.get('transform_ok')} "
                    f"redline_ok={result.get('redline_ok')}"
                )
                unified = result.get("unified") or {}
                print(
                    f"  sample: title={unified.get('title')!r} "
                    f"language={unified.get('language')} authors={unified.get('authors')}"
                )
            await asyncio.sleep(1.0)  # 源间低频间隔

    out = Path("data/probe_audiobook_results.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\n详细结果已写入 {out}")

    ok = all(r.get("transform_ok") and r.get("redline_ok") for r in results)
    print("全部源可达且字段形状符合预期" if ok else "存在不可达或形状异常的源，详见上方输出")


if __name__ == "__main__":
    asyncio.run(main())
