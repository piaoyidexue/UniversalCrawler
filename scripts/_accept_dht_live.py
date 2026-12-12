"""临时验收：DHT 观测真实网络冒烟（经 web:8080 反代）。

链路：启用观测 -> 手动触发一轮（bootstrap + live_nodes + BEP 51 采样）
    -> 轮询节点/样本落库 -> 样本入册闭环 -> 观测留痕核验。
真实出网（UDP DHT），结果以实际网络为准：节点发现为硬断言，样本量仅报告。
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

BASE = "http://localhost:8080"
DHT = "/api/v1/bt/dht"


async def _wait_cycle(c: httpx.AsyncClient, prev_run: str | None, deadline_s: float) -> dict:
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        await asyncio.sleep(5)
        stats = (await c.get(f"{DHT}/stats")).json()
        if stats["last_run_at"] and stats["last_run_at"] != prev_run and not stats["running"]:
            return stats
    raise AssertionError("dht cycle did not finish in time")


async def main() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=60) as c:
        r = await c.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "change_me_admin_password"},
        )
        r.raise_for_status()
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        print("[1] login OK")

        cfg = (await c.get(f"{DHT}/config")).json()
        prev_run = cfg["last_dht_run_at"]
        r = await c.put(
            f"{DHT}/config",
            json={
                "dht_enabled": True,
                "dht_node_budget": 500,
                "dht_sample_batch": 20,
                "dht_request_delay_ms": 200,
                "dht_cycle_seconds": 60,
                "dht_bootstrap_nodes": cfg["dht_bootstrap_nodes"],
            },
        )
        r.raise_for_status()
        print(f"[2] dht enabled, bootstrap={cfg['dht_bootstrap_nodes']}")

        r = await c.post(f"{DHT}/sample")
        r.raise_for_status()
        print("[3] cycle triggered:", r.json()["message"])
        stats = await _wait_cycle(c, prev_run, 300)
        n = stats["nodes"]
        print(
            f"[4] cycle done: nodes={n['total']} yes={n['support_yes']} "
            f"no={n['support_no']} unknown={n['support_unknown']} due={n['due']}"
        )
        assert n["total"] > 0, "no DHT node discovered (bootstrap/UDP egress broken?)"

        # 首轮多为 bootstrap 路由器（未必支持 BEP 51）；等常驻 worker 对发现的节点采样
        deadline = time.monotonic() + 420
        while time.monotonic() < deadline:
            stats = (await c.get(f"{DHT}/stats")).json()
            if stats["infohashes"]["total"] > 0:
                break
            await asyncio.sleep(15)
        h = stats["infohashes"]
        print(
            f"[5] infohashes: total={h['total']} new_24h={h['new_24h']} "
            f"multi_node={h['multi_node']} promoted={h['promoted']}"
        )
        print(f"    observations: {stats['observations']}")

        nodes = (await c.get(f"{DHT}/nodes", params={"sort": "hash_yield", "page_size": 5})).json()
        for item in nodes["items"]:
            print(
                f"    node {item['ip']}:{item['port']} support={item['bep51_support']} "
                f"num={item['num_infohashes']} samples={item['sample_count']} "
                f"yield={item['hash_yield']} streak={item['timeout_streak']}"
            )

        hashes = (await c.get(f"{DHT}/infohashes", params={"page_size": 5})).json()
        if hashes["total"] == 0:
            print("[6] WARN: no BEP 51 sample yet (network-dependent); node discovery verified")
            return 0

        for item in hashes["items"]:
            print(
                f"    hash {item['info_hash']} seen={item['seen_count']} "
                f"nodes={item['node_count']} promoted={item['promoted_resource_id']}"
            )
        first_hash = hashes["items"][0]["info_hash"]
        obs = (await c.get(f"{DHT}/infohashes/{first_hash}/observations")).json()
        assert obs, "empty observation trail"
        print(f"[6] observations for {hashes['items'][0]['info_hash'][:12]}…: {len(obs)} rows")

        # 样本入册闭环：promote -> 资源登记 + 元数据任务
        targets = [i["info_hash"] for i in hashes["items"][:2] if not i["promoted_resource_id"]]
        if targets:
            r = await c.post(f"{DHT}/infohashes/promote", json={"hashes": targets})
            r.raise_for_status()
            body = r.json()
            print(f"[7] promoted={body['promoted_count']}")
            for res in body["results"]:
                print(
                    f"    {res['info_hash'][:12]}… -> resource={res['resource_id']} "
                    f"created={res['created']} skip={res['skipped_reason']}"
                )
            promoted = next(x for x in body["results"] if x["resource_id"])
            detail = (await c.get(f"/api/v1/bt/resources/{promoted['resource_id']}")).json()
            assert detail["info_hash_v1"] == promoted["info_hash"]
            assert detail["sources"], "empty source refs"
            print(
                f"[8] resource #{detail['id']} registered: meta={detail['metadata_status']} "
                f"sources={len(detail['sources'])} (metadata worker will resolve)"
            )
        print("DHT live smoke OK")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
