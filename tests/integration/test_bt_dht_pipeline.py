"""DHT 观测落库管道集成测试（注入 session_factory + 假探测报告，不出网）。

覆盖：节点 upsert 与 Node ID 回填、BEP 51 成功采样（interval 夹取/支持态）、
样本去重与 seen_count/node_count、观测留痕、超时退避与统计性 no、
留痕保留期清理、到期节点选择、run_cycle 开关与并发保护。
测试节点统一 TEST-NET-3（203.0.113.0/24），autouse 夹具级联清理。
"""

import datetime as dt

import pytest
from crawler.bt.dht_service import DhtBusyError, DhtObserver
from sqlalchemy import text

H1 = "d1" * 20
H2 = "d2" * 20
H3 = "d3" * 20
NID1 = "e1" * 20
IP1, IP2, IP3 = "203.0.113.1", "203.0.113.2", "203.0.113.3"
CFG = {"dht_node_budget": 5000}


def _sample(ip: str, port: int, hashes: list[str], interval: int = 3600, num: int = 1500) -> dict:
    return {"ip": ip, "port": port, "interval": interval, "num": num, "hashes": hashes, "nodes": []}


def _report(nodes=None, samples=None, timeouts=None) -> dict:
    return {"nodes": nodes or [], "samples": samples or [], "timeouts": timeouts or []}


@pytest.fixture(autouse=True)
async def _park_ambient_nodes(nullpool_factory):
    """开发库真实 DHT 节点会占住 _select_due 批次：测前暂置未到期，测后恢复。"""
    async with nullpool_factory() as session:
        rows = (
            await session.execute(
                text("SELECT id, next_sample_at FROM bt_dht_node WHERE ip NOT LIKE '203.0.113.%'")
            )
        ).fetchall()
        await session.execute(
            text(
                "UPDATE bt_dht_node SET next_sample_at = NOW() + INTERVAL '2 hours' "
                "WHERE ip NOT LIKE '203.0.113.%'"
            )
        )
        await session.commit()
    yield
    async with nullpool_factory() as session:
        for row in rows:
            await session.execute(
                text("UPDATE bt_dht_node SET next_sample_at = :next WHERE id = :nid"),
                {"next": row.next_sample_at, "nid": row.id},
            )
        await session.commit()


@pytest.fixture(autouse=True)
async def _dht_cleanup(nullpool_factory):
    yield
    async with nullpool_factory() as session:
        # observation 对 node/infohash 双 FK CASCADE，随两端清理
        await session.execute(text("DELETE FROM bt_dht_node WHERE ip LIKE '203.0.113.%'"))
        await session.execute(
            text("DELETE FROM bt_dht_infohash WHERE info_hash IN (:h1, :h2, :h3)"),
            {"h1": H1, "h2": H2, "h3": H3},
        )
        await session.execute(text("UPDATE bt_config SET dht_enabled = FALSE WHERE id = 1"))
        await session.commit()


@pytest.fixture
def observer(nullpool_factory):
    return DhtObserver(session_factory=nullpool_factory)


async def _node_row(session, ip: str):
    return (
        await session.execute(text("SELECT * FROM bt_dht_node WHERE ip = :ip"), {"ip": ip})
    ).fetchone()


async def test_persist_sample_success_and_dedup(observer, nullpool_factory):
    report = _report(
        nodes=[(NID1, IP1, 6881)],
        samples=[
            {
                **_sample(IP1, 6881, [H1, H2], interval=10),  # 恶意小 interval -> 夹到下限
                "nodes": [(None, IP2, 6882)],  # 响应携带邻居 -> 一并登记
            }
        ],
    )
    summary = await observer._persist(report, CFG)
    assert summary["new_hashes"] == 2
    assert summary["observations"] == 2
    assert summary["samples_ok"] == 1
    async with nullpool_factory() as session:
        node = await _node_row(session, IP1)
        assert node.node_id == NID1
        assert node.bep51_support == "yes"
        assert node.sample_interval_seconds == 300  # clamp 下限
        assert node.sample_count == 1
        assert node.hash_yield == 2
        assert node.num_infohashes == 1500
        assert node.next_sample_at > node.last_sample_at
        assert await _node_row(session, IP2) is not None  # 邻居发现
        h1 = (
            await session.execute(
                text("SELECT * FROM bt_dht_infohash WHERE info_hash = :h"), {"h": H1}
            )
        ).fetchone()
        assert h1.seen_count == 1 and h1.node_count == 1

    # 二次采样：样本去重（new_hashes=0）、seen_count 累加、留痕累加
    summary2 = await observer._persist(_report(samples=[_sample(IP1, 6881, [H1])]), CFG)
    assert summary2["new_hashes"] == 0
    async with nullpool_factory() as session:
        h1 = (
            await session.execute(
                text("SELECT seen_count, node_count FROM bt_dht_infohash WHERE info_hash = :h"),
                {"h": H1},
            )
        ).fetchone()
        assert h1.seen_count == 2 and h1.node_count == 1  # 同节点重复观测
        node = await _node_row(session, IP1)
        assert node.node_id == NID1  # 回填不覆盖

    # 另一节点观测同一样本 -> node_count=2（覆盖率依据）
    await observer._persist(
        _report(nodes=[(None, IP2, 6882)], samples=[_sample(IP2, 6882, [H1])]), CFG
    )
    async with nullpool_factory() as session:
        h1 = (
            await session.execute(
                text("SELECT node_count FROM bt_dht_infohash WHERE info_hash = :h"), {"h": H1}
            )
        ).fetchone()
        assert h1.node_count == 2
        obs = (
            await session.execute(
                text("SELECT COUNT(*) FROM bt_dht_observation WHERE info_hash = :h"), {"h": H1}
            )
        ).scalar_one()
        assert obs == 3


async def test_persist_timeout_backoff_and_support_no(observer, nullpool_factory):
    await observer._persist(_report(nodes=[(None, IP3, 6883)]), CFG)
    async with nullpool_factory() as session:
        nid = (await _node_row(session, IP3)).id
    # 连续 3 次超时 -> 统计性 no + 指数退避
    for expected_streak in (1, 2, 3):
        await observer._persist(_report(timeouts=[(nid, IP3, 6883)]), CFG)
        async with nullpool_factory() as session:
            node = await _node_row(session, IP3)
            assert node.timeout_streak == expected_streak
            assert node.next_sample_at > dt.datetime.now(dt.UTC)
    assert node.bep51_support == "no"
    # 已确认 yes 的节点超时不改判 no（可能只是暂时离线）
    await observer._persist(
        _report(nodes=[(NID1, IP1, 6881)], samples=[_sample(IP1, 6881, [H3])]), CFG
    )
    async with nullpool_factory() as session:
        yes_id = (await _node_row(session, IP1)).id
    for _ in range(3):
        await observer._persist(_report(timeouts=[(yes_id, IP1, 6881)]), CFG)
    async with nullpool_factory() as session:
        node = await _node_row(session, IP1)
        assert node.bep51_support == "yes"
        assert node.timeout_streak == 3


async def test_observation_retention_cleanup(observer, nullpool_factory):
    await observer._persist(
        _report(nodes=[(NID1, IP1, 6881)], samples=[_sample(IP1, 6881, [H1])]), CFG
    )
    async with nullpool_factory() as session:
        await session.execute(
            text(
                "UPDATE bt_dht_observation SET observed_at = NOW() - INTERVAL '40 days' "
                "WHERE info_hash = :h"
            ),
            {"h": H1},
        )
        await session.commit()
    await observer._persist(_report(), CFG)
    async with nullpool_factory() as session:
        obs = (
            await session.execute(
                text("SELECT COUNT(*) FROM bt_dht_observation WHERE info_hash = :h"), {"h": H1}
            )
        ).scalar_one()
        assert obs == 0  # 超保留期留痕清理，样本目录保留
        h1 = (
            await session.execute(
                text("SELECT id FROM bt_dht_infohash WHERE info_hash = :h"), {"h": H1}
            )
        ).fetchone()
        assert h1 is not None


async def test_select_due_respects_interval_and_support(observer, nullpool_factory):
    await observer._persist(
        _report(nodes=[(NID1, IP1, 6881), (None, IP2, 6882), (None, IP3, 6883)]), CFG
    )
    async with nullpool_factory() as session:
        n2 = (await _node_row(session, IP2)).id
        n3 = (await _node_row(session, IP3)).id
        await session.execute(
            text(
                "UPDATE bt_dht_node SET next_sample_at = NOW() + INTERVAL '1 hour' WHERE id = :n2"
            ),
            {"n2": n2},
        )
        await session.execute(
            text("UPDATE bt_dht_node SET bep51_support = 'no' WHERE id = :n3"), {"n3": n3}
        )
        await session.commit()
    due = await observer._select_due(10)
    ips = {ip for _, ip, _ in due}
    assert IP1 in ips  # 未采样过（next_sample_at NULL）优先
    assert IP2 not in ips  # interval 未到期
    assert IP3 not in ips  # 统计性 no 不再自动采样


async def test_run_cycle_switch_busy_and_force(observer, nullpool_factory, monkeypatch):
    # 预置节点避免 _seed_bootstrap 走 DNS；假探测报告不出网
    await observer._persist(_report(nodes=[(NID1, IP1, 6881)]), CFG)
    monkeypatch.setattr(observer, "_probe_round", lambda targets, cfg: _report())
    assert await observer.run_cycle() is None  # dht_enabled=False 空转

    observer._running = True
    with pytest.raises(DhtBusyError):
        await observer.run_cycle(force=True)
    observer._running = False

    summary = await observer.run_cycle(force=True)
    assert summary is not None and summary["samples_ok"] == 0
    async with nullpool_factory() as session:
        last = (
            await session.execute(text("SELECT last_dht_run_at FROM bt_config WHERE id = 1"))
        ).scalar_one()
        assert last is not None
    assert observer.is_running is False
