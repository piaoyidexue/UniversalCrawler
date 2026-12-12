"""Bencode 编解码（BEP 3）：纯 Python 实现，协议层不依赖 libtorrent。

- bdecode 返回 int / bytes / list / dict（dict 键为 bytes，保持原始字节以便重编码哈希）；
- bencode 对 dict 键按字节序排序（规范要求），保证 info dict 重编码后哈希稳定；
- 防御异常输入：深度上限、长度越界、尾部冗余数据一律抛 BencodeError。
"""

from typing import Any

MAX_DEPTH = 100


class BencodeError(ValueError):
    """bencode 数据非法。"""


def bdecode(data: bytes) -> Any:
    """解码完整 bencode 字节串（不允许尾部冗余数据）。"""
    if not isinstance(data, (bytes, bytearray)):
        raise BencodeError("bdecode expects bytes")
    value, pos = _decode(memoryview(data), 0, 0)
    if pos != len(data):
        raise BencodeError("trailing data after bencode value")
    return value


def _decode(data: memoryview, pos: int, depth: int) -> tuple[Any, int]:
    if depth > MAX_DEPTH:
        raise BencodeError("max nesting depth exceeded")
    if pos >= len(data):
        raise BencodeError("unexpected end of data")
    tag = data[pos]
    if tag == ord("i"):
        end = data.obj.find(b"e", pos)  # type: ignore[union-attr]
        if end < 0:
            raise BencodeError("unterminated integer")
        raw = bytes(data[pos + 1 : end])
        if not raw or raw in (b"-0",) or (raw.startswith(b"0") and len(raw) > 1):
            raise BencodeError(f"invalid integer: {raw!r}")
        try:
            return int(raw), end + 1
        except ValueError:
            raise BencodeError(f"invalid integer: {raw!r}") from None
    if tag == ord("l"):
        items: list = []
        pos += 1
        while pos < len(data) and data[pos] != ord("e"):
            item, pos = _decode(data, pos, depth + 1)
            items.append(item)
        if pos >= len(data):
            raise BencodeError("unterminated list")
        return items, pos + 1
    if tag == ord("d"):
        result: dict = {}
        pos += 1
        last_key: bytes | None = None
        while pos < len(data) and data[pos] != ord("e"):
            key, pos = _decode(data, pos, depth + 1)
            if not isinstance(key, bytes):
                raise BencodeError("dict key must be bytes")
            if last_key is not None and key <= last_key:
                raise BencodeError("dict keys not strictly sorted")
            last_key = key
            value, pos = _decode(data, pos, depth + 1)
            result[key] = value
        if pos >= len(data):
            raise BencodeError("unterminated dict")
        return result, pos + 1
    if ord("0") <= tag <= ord("9"):
        colon = data.obj.find(b":", pos)  # type: ignore[union-attr]
        if colon < 0:
            raise BencodeError("unterminated string length")
        try:
            length = int(bytes(data[pos:colon]))
        except ValueError:
            raise BencodeError("invalid string length") from None
        if length < 0:
            raise BencodeError("negative string length")
        start = colon + 1
        if start + length > len(data):
            raise BencodeError("string length exceeds data")
        return bytes(data[start : start + length]), start + length
    raise BencodeError(f"unknown tag: {chr(tag)!r}")


def bencode(value: Any) -> bytes:
    """编码为 bencode 字节串（str 键/值按 UTF-8 编码；dict 键强制排序）。"""
    out = bytearray()
    _encode(value, out, 0)
    return bytes(out)


def _encode(value: Any, out: bytearray, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise BencodeError("max nesting depth exceeded")
    if isinstance(value, int) and not isinstance(value, bool):
        out += b"i" + str(value).encode() + b"e"
    elif isinstance(value, (bytes, bytearray)):
        out += str(len(value)).encode() + b":" + value
    elif isinstance(value, str):
        raw = value.encode("utf-8")
        out += str(len(raw)).encode() + b":" + raw
    elif isinstance(value, (list, tuple)):
        out += b"l"
        for item in value:
            _encode(item, out, depth + 1)
        out += b"e"
    elif isinstance(value, dict):
        out += b"d"
        normalized = {
            (k if isinstance(k, bytes) else str(k).encode("utf-8")): v for k, v in value.items()
        }
        for key in sorted(normalized):
            _encode(key, out, depth + 1)
            _encode(normalized[key], out, depth + 1)
        out += b"e"
    else:
        raise BencodeError(f"unsupported type: {type(value).__name__}")
