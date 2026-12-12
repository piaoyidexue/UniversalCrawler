"""临时验收：启用 Fedora 源 -> 采集 -> /api/v1/bt 资源搜索与文件清单闭环（经 web:8080 反代）。"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

BASE = "http://localhost:8080"
BT = "/api/v1/bt"


async def main() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as c:
        r = await c.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "change_me_admin_password"},
        )
        r.raise_for_status()
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        print("[1] login OK")

        # 启用 Fedora 源
        sources = (await c.get(f"{BT}/sources")).json()["items"]
        fedora = next(s for s in sources if s["source_code"] == "fedora_torrents")
        r = await c.put(f"{BT}/sources/{fedora['id']}", json={"enabled": True})
        r.raise_for_status()
        assert r.json()["enabled"] is True
        print(f"[2] source enabled: id={fedora['id']} {fedora['source_name']}")

        # 触发单源采集（后台作业）
        r = await c.post(f"{BT}/sources/{fedora['id']}/collect")
        r.raise_for_status()
        print("[3] collect started:", r.json()["message"])

        # 轮询作业完成（75 条 x 1s 限速 + 下载，预计 2-4 分钟）
        deadline = time.monotonic() + 600
        job = None
        while time.monotonic() < deadline:
            await asyncio.sleep(5)
            jobs = (await c.get(f"{BT}/jobs", params={"page_size": 1})).json()["items"]
            job = jobs[0]
            if job["status"] != "running":
                break
        assert job and job["status"] == "success", f"job not success: {job}"
        print(
            f"[4] job #{job['id']} {job['status']}: found={job['found_count']} "
            f"new={job['new_count']} skipped={job['skipped_count']} blocked={job['blocked_count']}"
        )

        # 资源搜索（关键词 + ready 过滤 + 按大小排序）
        r = await c.get(
            f"{BT}/resources",
            params={"q": "fedora", "metadata_status": "ready", "sort": "size", "page_size": 5},
        )
        r.raise_for_status()
        page = r.json()
        assert page["total"] > 0, "no ready fedora resource"
        print(f"[5] search q=fedora ready: total={page['total']}")
        for item in page["items"]:
            print(
                f"    #{item['id']} {item['name'][:56]} | {item['total_size']} bytes "
                f"| files={item['file_count']} | {item['category']} | alive={item['alive_status']}"
            )

        # 详情：文件清单 + 来源溯源
        rid = page["items"][0]["id"]
        detail = (await c.get(f"{BT}/resources/{rid}")).json()
        assert detail["files"], "empty file list"
        assert detail["sources"], "empty source refs"
        print(f"[6] resource #{rid} detail: {detail['name']}")
        print(f"    hash v1={detail['info_hash_v1']} v2={detail['info_hash_v2']}")
        print(
            f"    piece_length={detail['piece_length']} "
            f"trackers={detail['extra'].get('trackers')}"
        )
        for f in detail["files"][:10]:
            print(f"    file[{f['file_index']}] {f['file_path']} ({f['file_size']} bytes)")
        for s in detail["sources"][:3]:
            print(f"    source: {s['source_code']} ref={s['raw_ref'][:80]}")
        assert sum(f["file_size"] for f in detail["files"]) == detail["total_size"]
        print("    file sizes sum == total_size OK")

        # 全局统计
        stats = (await c.get(f"{BT}/stats")).json()
        print(f"[7] stats: resources={stats['resources']} sources={stats['sources']}")
        print(f"    categories={stats['categories']}")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
