"""DHT 观测 API 测试：stats/nodes/infohashes/observations/promote/sample/config。

测试数据统一 TEST-NET-3 节点 + d 前缀哈希，autouse 夹具级联清理；
手动采样只测 404/409 防御路径，不触发真实出网。
"""

import pytest
from crawler.bt.dht_service import observer
from sqlalchemy import text

H1 = "d1" * 20
H2 = "d2" * 20
H_UNOBSERVED = "f1" * 20
IP1, IP2 = "203.0.113.10", "203.0.113.11"
BASE = "/api/v1/bt/dht"


@pytest.fixture(autouse=True)
async def _dht_cleanup(nullpool_factory):
    yield
    observer._running = False
    async with nullpool_factory() as session:
        await session.execute(
            text("DELETE FROM bt_resource WHERE info_hash_v1 IN (:h1, :h2)"),
            {"h1": H1, "h2": H2},
        )
        await session.execute(text("DELETE FROM bt_dht_node WHERE ip LIKE '203.0.113.%'"))
        await session.execute(
            text("DELETE FROM bt_dht_infohash WHERE info_hash IN (:h1, :h2)"),
            {"h1": H1, "h2": H2},
        )
        await session.execute(
            text(
                "UPDATE bt_config SET dht_enabled = FALSE, dht_node_budget = 500, "
                "dht_sample_batch = 20, dht_request_delay_ms = 200, dht_cycle_seconds = 60, "
                "dht_bootstrap_nodes = 'router.bittorrent.com:6881,"
                "dht.transmissionbt.com:6881,router.utorrent.com:6881' "
                "WHERE id = 1"
            )
        )
        await session.commit()


@pytest.fixture
async def seeded(nullpool_factory):
    async with nullpool_factory() as session:
        n1 = (
            await session.execute(
                text(
                    "INSERT INTO bt_dht_node (node_id, ip, port, bep51_support, "
                    "sample_count, hash_yield, num_infohashes) "
                    "VALUES (:nid, :ip, 6881, 'yes', 3, 42, 1500) RETURNING id"
                ),
                {"nid": "e1" * 20, "ip": IP1},
            )
        ).scalar_one()
        n2 = (
            await session.execute(
                text(
                    "INSERT INTO bt_dht_node (ip, port, bep51_support) "
                    "VALUES (:ip, 6882, 'unknown') RETURNING id"
                ),
                {"ip": IP2},
            )
        ).scalar_one()
        await session.execute(
            text(
                "INSERT INTO bt_dht_infohash (info_hash, seen_count, node_count) "
                "VALUES (:h1, 5, 2), (:h2, 1, 1)"
            ),
            {"h1": H1, "h2": H2},
        )
        await session.execute(
            text(
                "INSERT INTO bt_dht_observation (info_hash, node_id, num_at_sample) "
                "VALUES (:h1, :n1, 1500), (:h1, :n2, NULL)"
            ),
            {"h1": H1, "n1": n1, "n2": n2},
        )
        await session.commit()
    return {"n1": n1, "n2": n2}


async def test_dht_requires_auth(client):
    resp = await client.get(f"{BASE}/stats")
    assert resp.status_code == 401


async def test_stats_shape(client, auth_headers, seeded):
    resp = await client.get(f"{BASE}/stats", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["nodes"]["total"] >= 2
    assert body["nodes"]["support_yes"] >= 1
    assert body["infohashes"]["total"] >= 2
    assert body["infohashes"]["multi_node"] >= 1
    assert body["observations"]["last_24h"] >= 2
    assert body["running"] is False
    assert isinstance(body["trend"], list)


async def test_nodes_filter_and_sample_guards(client, auth_headers, seeded):
    resp = await client.get(
        f"{BASE}/nodes", params={"q": IP1, "support": "yes"}, headers=auth_headers
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["ip"] == IP1 and items[0]["hash_yield"] == 42

    bad = await client.get(f"{BASE}/nodes", params={"support": "maybe"}, headers=auth_headers)
    assert bad.status_code == 422

    missing = await client.post(f"{BASE}/nodes/99999999/sample", headers=auth_headers)
    assert missing.status_code == 404

    # 观测在途：单节点采样与整轮触发均 409（不真正出网）
    observer._running = True
    busy_node = await client.post(f"{BASE}/nodes/{seeded['n1']}/sample", headers=auth_headers)
    assert busy_node.status_code == 409
    busy_cycle = await client.post(f"{BASE}/sample", headers=auth_headers)
    assert busy_cycle.status_code == 409
    observer._running = False


async def test_infohashes_filter_sort_and_observations(client, auth_headers, seeded):
    resp = await client.get(
        f"{BASE}/infohashes",
        params={"q": "d1", "promoted": False, "sort": "seen_count"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert [i["info_hash"] for i in items] == [H1]
    assert items[0]["seen_count"] == 5 and items[0]["node_count"] == 2
    assert items[0]["promoted_resource_id"] is None

    obs = await client.get(f"{BASE}/infohashes/{H1}/observations", headers=auth_headers)
    assert obs.status_code == 200
    rows = obs.json()
    assert len(rows) == 2
    assert {r["node_ip"] for r in rows} == {IP1, IP2}
    assert rows[0]["num_at_sample"] == 1500 or rows[1]["num_at_sample"] == 1500

    bad = await client.get(f"{BASE}/infohashes/xyz/observations", headers=auth_headers)
    assert bad.status_code == 422


async def test_promote_lifecycle(client, auth_headers, seeded, pg_session):
    resp = await client.post(
        f"{BASE}/infohashes/promote",
        json={"hashes": [H1, "not-a-hash", H_UNOBSERVED]},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["promoted_count"] == 1
    by_hash = {r["info_hash"]: r for r in body["results"]}
    assert by_hash[H1]["resource_id"] is not None and by_hash[H1]["created"] is True
    assert by_hash["not-a-hash"]["skipped_reason"] == "invalid hash"
    assert by_hash[H_UNOBSERVED]["skipped_reason"] == "not observed"

    rid = by_hash[H1]["resource_id"]
    resource = (
        await pg_session.execute(
            text("SELECT info_hash_v1, metadata_status FROM bt_resource WHERE id = :rid"),
            {"rid": rid},
        )
    ).fetchone()
    assert resource.info_hash_v1 == H1 and resource.metadata_status == "pending"
    tasks = (
        await pg_session.execute(
            text(
                "SELECT COUNT(*) FROM bt_metadata_task WHERE resource_id = :rid "
                "AND status = 'pending'"
            ),
            {"rid": rid},
        )
    ).scalar_one()
    assert tasks == 1  # 入册即入队元数据任务

    # 已入册样本重复 promote：幂等跳过
    resp2 = await client.post(
        f"{BASE}/infohashes/promote", json={"hashes": [H1]}, headers=auth_headers
    )
    assert resp2.json()["promoted_count"] == 0
    assert resp2.json()["results"][0]["skipped_reason"] == "already promoted"

    # 列表 promoted 过滤与资源名回填
    listing = await client.get(
        f"{BASE}/infohashes", params={"promoted": True, "q": "d1"}, headers=auth_headers
    )
    item = listing.json()["items"][0]
    assert item["promoted_resource_id"] == rid
    assert item["resource_metadata_status"] == "pending"


async def test_config_roundtrip_and_validation(client, auth_headers):
    resp = await client.get(f"{BASE}/config", headers=auth_headers)
    assert resp.status_code == 200
    assert "dht_bootstrap_nodes" in resp.json()

    put = await client.put(
        f"{BASE}/config",
        json={
            "dht_enabled": False,
            "dht_node_budget": 800,
            "dht_sample_batch": 10,
            "dht_request_delay_ms": 300,
            "dht_cycle_seconds": 120,
            "dht_bootstrap_nodes": "router.bittorrent.com:6881",
        },
        headers=auth_headers,
    )
    assert put.status_code == 200
    after = (await client.get(f"{BASE}/config", headers=auth_headers)).json()
    assert after["dht_node_budget"] == 800 and after["dht_cycle_seconds"] == 120

    bad = await client.put(
        f"{BASE}/config",
        json={
            "dht_enabled": False,
            "dht_node_budget": 500,
            "dht_sample_batch": 20,
            "dht_request_delay_ms": 200,
            "dht_cycle_seconds": 60,
            "dht_bootstrap_nodes": "no-port-here",
        },
        headers=auth_headers,
    )
    assert bad.status_code == 422

    too_fast = await client.put(
        f"{BASE}/config",
        json={
            "dht_enabled": False,
            "dht_node_budget": 500,
            "dht_sample_batch": 20,
            "dht_request_delay_ms": 1,  # 低于合规下限
            "dht_cycle_seconds": 60,
            "dht_bootstrap_nodes": "router.bittorrent.com:6881",
        },
        headers=auth_headers,
    )
    assert too_fast.status_code == 422
