"""DHT 协议纯函数层（BEP 5 / BEP 51）：compact 结构解析、采样调度计算、alert 归一化。

不 import libtorrent：解析与调度逻辑可纯单测；alert 归一化接受鸭子类型对象
（lt.dht_sample_infohashes_alert / lt.dht_live_nodes_alert），由 dht_service 传入。
请求发送本身交给 libtorrent 原生 dht_sample_infohashes / dht_live_nodes（2.1+）。
"""

import datetime as dt
import ipaddress
import os
import re
import socket
import struct

from crawler.bt.constants import (
    DHT_MAX_SAMPLE_INTERVAL,
    DHT_MIN_SAMPLE_INTERVAL,
    DHT_TIMEOUT_BACKOFF_BASE,
)

HEX_HASH_RE = re.compile(r"^[0-9a-f]{40}$")

# compact node info：v4 = 20B Node ID + 4B IPv4 + 2B port；v6 = 20B + 16B + 2B
COMPACT_NODE_V4_LEN = 26
COMPACT_NODE_V6_LEN = 38
SAMPLE_HASH_LEN = 20


def is_info_hash(value: str) -> bool:
    """40 位小写 hex（BEP 51 samples 为 v1 20 字节哈希）。"""
    return bool(HEX_HASH_RE.match(value))


def random_target() -> bytes:
    """随机 160-bit 目标 ID（find_node / sample_infohashes 的 target）。"""
    return os.urandom(20)


def parse_compact_nodes(data: bytes) -> list[tuple[str, str, int]]:
    """解析 BEP 5 compact node info（v4），返回 (node_id_hex, ip, port)。

    长度非 26 整数倍的尾部残片丢弃（防御异常响应）；port=0 视为无效跳过。
    """
    return _parse_compact(data, COMPACT_NODE_V4_LEN, 4)


def parse_compact_nodes6(data: bytes) -> list[tuple[str, str, int]]:
    """解析 compact node info（v6，BEP 32）。"""
    return _parse_compact(data, COMPACT_NODE_V6_LEN, 16)


def _parse_compact(data: bytes, stride: int, addr_len: int) -> list[tuple[str, str, int]]:
    if not isinstance(data, (bytes, bytearray)):
        return []
    out: list[tuple[str, str, int]] = []
    usable = len(data) - len(data) % stride
    for pos in range(0, usable, stride):
        chunk = data[pos : pos + stride]
        node_id = chunk[:20].hex()
        addr_bytes = chunk[20 : 20 + addr_len]
        port = struct.unpack(">H", chunk[20 + addr_len :])[0]
        if port == 0:
            continue
        try:
            ip = str(ipaddress.ip_address(addr_bytes))
        except ValueError:
            continue
        out.append((node_id, ip, port))
    return out


def parse_compact_samples(data: bytes) -> list[str]:
    """解析 BEP 51 samples（连续 20 字节 InfoHash）；残片丢弃、去重保序。"""
    if not isinstance(data, (bytes, bytearray)):
        return []
    usable = len(data) - len(data) % SAMPLE_HASH_LEN
    seen: set[str] = set()
    out: list[str] = []
    for pos in range(0, usable, SAMPLE_HASH_LEN):
        h = data[pos : pos + SAMPLE_HASH_LEN].hex()
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def interval_seconds(value) -> int:
    """alert.interval 归一化：libtorrent Python 绑定为 datetime.timedelta；兼容数值秒。"""
    if isinstance(value, dt.timedelta):
        return int(value.total_seconds())
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def clamp_sample_interval(interval: int | None) -> int:
    """尊重节点返回的 interval，但夹在 [MIN, MAX]（防 0 高频骚扰 / 异常大值永不再采）。"""
    if interval is None or interval <= 0:
        return DHT_MIN_SAMPLE_INTERVAL
    return max(DHT_MIN_SAMPLE_INTERVAL, min(DHT_MAX_SAMPLE_INTERVAL, int(interval)))


def timeout_backoff_seconds(streak: int) -> int:
    """超时退避：900s 起指数递增，封顶 MAX（不惩罚性永封，节点可能复活）。"""
    return min(DHT_MAX_SAMPLE_INTERVAL, DHT_TIMEOUT_BACKOFF_BASE * 2 ** min(max(streak, 0), 6))


def endpoint_parts(endpoint) -> tuple[str, int]:
    """libtorrent endpoint 归一化：Python 绑定为 (ip, port) tuple；
    兼容带 address()/port() 的对象形态。
    """
    if isinstance(endpoint, (tuple, list)) and len(endpoint) == 2:
        return str(endpoint[0]), int(endpoint[1])
    return str(endpoint.address()), int(endpoint.port())


def nodes_from_alert(alert) -> list[tuple[str | None, str, int]]:
    """归一化 alert.nodes：libtorrent 2.x 为 [(node_id, endpoint)]；
    兼容 compact bytes 形态（v4/v6 自动判别）。node_id 缺失时为 None。
    """
    raw = getattr(alert, "nodes", None)
    if raw is None:
        return []
    if isinstance(raw, (bytes, bytearray)):
        stride = COMPACT_NODE_V6_LEN if len(raw) % COMPACT_NODE_V6_LEN == 0 else COMPACT_NODE_V4_LEN
        parsed = (
            parse_compact_nodes6(raw) if stride == COMPACT_NODE_V6_LEN else parse_compact_nodes(raw)
        )
        return [(nid, ip, port) for nid, ip, port in parsed]
    out: list[tuple[str | None, str, int]] = []
    for item in raw:
        if isinstance(item, (tuple, list)) and len(item) == 2:
            nid, ep = item
            ip, port = endpoint_parts(ep)
            out.append((str(nid) if nid is not None else None, ip, port))
    return out


def nodes_from_state(state) -> list[tuple[str | None, str, int]]:
    """解析 libtorrent session.dht_state() 路由表快照（dict，键 b'nodes'/b'nodes6'）。

    元素为 compact endpoint bytes（v4=6B / v6=18B，无 Node ID）；
    兼容带 Node ID 的完整 compact 条目（26B/38B）与 latin-1 str 形态。
    部分构建 dht_live_nodes 恒返回 0 节点，此快照为节点发现兜底来源。
    """
    if not isinstance(state, dict):
        return []
    out: list[tuple[str | None, str, int]] = []
    for key in (b"nodes", b"nodes6", "nodes", "nodes6"):
        raw = state.get(key)
        if not isinstance(raw, (list, tuple)):
            continue
        for item in raw:
            if isinstance(item, str):
                item = item.encode("latin-1")
            if not isinstance(item, (bytes, bytearray)):
                continue
            if len(item) == COMPACT_NODE_V4_LEN:
                out.extend(parse_compact_nodes(item))
            elif len(item) == COMPACT_NODE_V6_LEN:
                out.extend(parse_compact_nodes6(item))
            elif len(item) in (6, 18):
                addr_len = 4 if len(item) == 6 else 16
                port = struct.unpack(">H", item[addr_len:])[0]
                if port == 0:
                    continue
                try:
                    ip = str(ipaddress.ip_address(bytes(item[:addr_len])))
                except ValueError:
                    continue
                out.append((None, ip, port))
    return out


def samples_from_alert(alert) -> list[str]:
    """归一化 alert.samples：[sha1_hash] 或 compact bytes。"""
    raw = getattr(alert, "samples", None)
    if raw is None:
        return []
    if isinstance(raw, (bytes, bytearray)):
        return parse_compact_samples(raw)
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        h = str(item).lower()
        if is_info_hash(h) and h not in seen:
            seen.add(h)
            out.append(h)
    return out


def parse_bootstrap_nodes(text: str) -> list[tuple[str, int]]:
    """解析配置串 'host:port,host:port'；非法条目跳过（不炸整个观测循环）。"""
    out: list[tuple[str, int]] = []
    for piece in (text or "").split(","):
        piece = piece.strip()
        if not piece:
            continue
        host, _, port_s = piece.rpartition(":")
        if not host or not port_s.isdigit():
            continue
        port = int(port_s)
        if 1 <= port <= 65535:
            out.append((host, port))
    return out


def resolve_bootstrap(host: str, port: int) -> tuple[str, int] | None:
    """DNS 解析 bootstrap 主机（同步，调用方放线程）；失败返回 None。"""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
    except OSError:
        return None
    for family, _, _, _, sockaddr in infos:
        if family in (socket.AF_INET, socket.AF_INET6):
            return str(sockaddr[0]), port
    return None
