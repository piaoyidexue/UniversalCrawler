"""DHT 协议纯函数层单测（BEP 5 compact 结构 / BEP 51 samples / 调度计算）。

不出网、不依赖 libtorrent：alert 归一化用鸭子类型假对象。
"""

import socket
import struct
from types import SimpleNamespace

from crawler.bt import dht
from crawler.bt.constants import (
    DHT_MAX_SAMPLE_INTERVAL,
    DHT_MIN_SAMPLE_INTERVAL,
    DHT_TIMEOUT_BACKOFF_BASE,
)


def _compact_v4(node_id: bytes, ip: str, port: int) -> bytes:
    return node_id + socket.inet_aton(ip) + struct.pack(">H", port)


def _compact_v6(node_id: bytes, ip: str, port: int) -> bytes:
    return node_id + socket.inet_pton(socket.AF_INET6, ip) + struct.pack(">H", port)


# ---- compact nodes ----


def test_parse_compact_nodes_v4():
    nid = bytes(range(20))
    data = _compact_v4(nid, "1.2.3.4", 6881) + _compact_v4(nid, "5.6.7.8", 51413)
    parsed = dht.parse_compact_nodes(data)
    assert parsed == [(nid.hex(), "1.2.3.4", 6881), (nid.hex(), "5.6.7.8", 51413)]


def test_parse_compact_nodes_v6():
    nid = b"\xaa" * 20
    data = _compact_v6(nid, "2001:db8::1", 6881)
    assert dht.parse_compact_nodes6(data) == [(nid.hex(), "2001:db8::1", 6881)]


def test_parse_compact_nodes_defensive():
    nid = b"\x01" * 20
    # 尾部残片丢弃；port=0 无效跳过；非 bytes 返回空
    data = _compact_v4(nid, "1.2.3.4", 0) + _compact_v4(nid, "9.9.9.9", 6881) + b"\x00" * 7
    assert dht.parse_compact_nodes(data) == [(nid.hex(), "9.9.9.9", 6881)]
    assert dht.parse_compact_nodes("not bytes") == []
    assert dht.parse_compact_nodes(b"") == []


# ---- BEP 51 samples ----


def test_parse_compact_samples_dedup_and_trailing():
    h1, h2 = b"\x11" * 20, b"\x22" * 20
    data = h1 + h2 + h1 + b"\x33" * 5  # 重复去重保序 + 残片丢弃
    assert dht.parse_compact_samples(data) == [h1.hex(), h2.hex()]
    assert dht.parse_compact_samples(None) == []


def test_is_info_hash():
    assert dht.is_info_hash("a" * 40)
    assert not dht.is_info_hash("A" * 40)  # 仅小写
    assert not dht.is_info_hash("a" * 39)
    assert not dht.is_info_hash("g" * 40)


# ---- 调度计算 ----


def test_clamp_sample_interval():
    assert dht.clamp_sample_interval(None) == DHT_MIN_SAMPLE_INTERVAL
    assert dht.clamp_sample_interval(0) == DHT_MIN_SAMPLE_INTERVAL
    assert dht.clamp_sample_interval(10) == DHT_MIN_SAMPLE_INTERVAL  # 防高频骚扰
    assert dht.clamp_sample_interval(3600) == 3600  # 尊重节点 interval
    assert dht.clamp_sample_interval(10**9) == DHT_MAX_SAMPLE_INTERVAL


def test_interval_seconds_forms():
    import datetime as dt

    # libtorrent 绑定 alert.interval 为 timedelta
    assert dht.interval_seconds(dt.timedelta(seconds=1800)) == 1800
    assert dht.interval_seconds(600) == 600
    assert dht.interval_seconds(None) == 0
    assert dht.interval_seconds("bad") == 0


def test_timeout_backoff():
    assert dht.timeout_backoff_seconds(0) == DHT_TIMEOUT_BACKOFF_BASE
    assert dht.timeout_backoff_seconds(1) == DHT_TIMEOUT_BACKOFF_BASE * 2
    assert dht.timeout_backoff_seconds(99) == DHT_TIMEOUT_BACKOFF_BASE * 2**6  # 指数封顶不永封
    assert dht.timeout_backoff_seconds(99) <= DHT_MAX_SAMPLE_INTERVAL


# ---- alert 归一化 ----


def test_endpoint_parts_tuple_and_object():
    assert dht.endpoint_parts(("1.2.3.4", 6881)) == ("1.2.3.4", 6881)
    ep = SimpleNamespace(address=lambda: "5.6.7.8", port=lambda: 51413)
    assert dht.endpoint_parts(ep) == ("5.6.7.8", 51413)


def test_nodes_from_alert_list_form():
    alert = SimpleNamespace(nodes=[("ab" * 20, ("1.2.3.4", 6881)), (None, ("5.6.7.8", 1))])
    assert dht.nodes_from_alert(alert) == [("ab" * 20, "1.2.3.4", 6881), (None, "5.6.7.8", 1)]
    assert dht.nodes_from_alert(SimpleNamespace(nodes=None)) == []


def test_nodes_from_alert_compact_bytes():
    nid = b"\x02" * 20
    v4 = _compact_v4(nid, "1.2.3.4", 6881) * 2  # 52B：非 38 倍数 -> v4
    assert dht.nodes_from_alert(SimpleNamespace(nodes=v4)) == [(nid.hex(), "1.2.3.4", 6881)] * 2
    v6 = _compact_v6(nid, "2001:db8::2", 6881)  # 38B -> v6
    assert dht.nodes_from_alert(SimpleNamespace(nodes=v6)) == [(nid.hex(), "2001:db8::2", 6881)]


def test_samples_from_alert_forms():
    h = "c" * 40
    assert dht.samples_from_alert(SimpleNamespace(samples=[h, h, "bad"])) == [h]
    assert dht.samples_from_alert(SimpleNamespace(samples=bytes.fromhex(h))) == [h]
    assert dht.samples_from_alert(SimpleNamespace(samples=None)) == []


# ---- dht_state 路由表快照兜底 ----


def test_nodes_from_state_endpoint_form():
    # libtorrent dht_state()['nodes'] 为 6B compact endpoint（无 Node ID）
    ep = socket.inet_aton("1.2.3.4") + struct.pack(">H", 6881)
    ep6 = socket.inet_pton(socket.AF_INET6, "2001:db8::1") + struct.pack(">H", 6881)
    state = {b"nodes": [ep, ep.decode("latin-1")], b"nodes6": [ep6]}
    assert dht.nodes_from_state(state) == [
        (None, "1.2.3.4", 6881),
        (None, "1.2.3.4", 6881),
        (None, "2001:db8::1", 6881),
    ]


def test_nodes_from_state_full_compact_and_defensive():
    nid = b"\x03" * 20
    full = _compact_v4(nid, "5.6.7.8", 51413)
    zero_port = socket.inet_aton("9.9.9.9") + struct.pack(">H", 0)
    state = {"nodes": [full, zero_port, b"\x00" * 3, "junk", 42]}
    assert dht.nodes_from_state(state) == [(nid.hex(), "5.6.7.8", 51413)]
    assert dht.nodes_from_state(None) == []
    assert dht.nodes_from_state({}) == []


# ---- bootstrap 配置 ----


def test_parse_bootstrap_nodes():
    text = "router.bittorrent.com:6881, dht.transmissionbt.com:6881,bad,host:0,host:99999"
    assert dht.parse_bootstrap_nodes(text) == [
        ("router.bittorrent.com", 6881),
        ("dht.transmissionbt.com", 6881),
    ]
    assert dht.parse_bootstrap_nodes("") == []


def test_resolve_bootstrap_loopback():
    # 环回字面量：本地解析不出网
    assert dht.resolve_bootstrap("127.0.0.1", 6881) == ("127.0.0.1", 6881)


def test_random_target():
    t = dht.random_target()
    assert isinstance(t, bytes) and len(t) == 20
    assert t != dht.random_target()
