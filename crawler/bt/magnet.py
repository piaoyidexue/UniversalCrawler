"""Magnet URI 与 Torrent 元数据解析（BEP 3 / BEP 9 / BEP 52）。

- parse_magnet：支持 btih（40 位 hex / 32 位 base32）与 btmh（1220 前缀 multihash），
  同时收录 v1/v2 双哈希（Hybrid），并归一化重建 magnet URI；
- parse_torrent：bdecode .torrent -> info dict 重编码计算 SHA-1（v1）/ SHA-256（v2），
  提取名称、文件列表（v1 files / v2 file tree）、piece_length 与 tracker 列表；
- 红线：本模块只做元数据解析与哈希校验，不涉及任何文件内容下载。
"""

import base64
import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urlsplit

from crawler.bt.bencode import BencodeError, bdecode, bencode
from crawler.bt.constants import BT_V2_MULTIHASH_PREFIX, MAX_FILES_PER_RESOURCE

_HEX40 = re.compile(r"^[0-9a-fA-F]{40}$")
_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
_BASE32_32 = re.compile(r"^[A-Za-z2-7]{32}$")
_MAGNET_RE = re.compile(r"magnet:\?[^\s\"'<>\\]+", re.IGNORECASE)
_TORRENT_URL_RE = re.compile(r"https?://[^\s\"'<>\\]+\.torrent", re.IGNORECASE)
# Academic Torrents 详情 URL 路径段即 v1 info hash
_ACADEMIC_HASH_RE = re.compile(
    r"https?://(?:www\.)?academictorrents\.com/details/([0-9a-fA-F]{40})\b", re.IGNORECASE
)


class MagnetError(ValueError):
    """Magnet URI 非法。"""


class TorrentError(ValueError):
    """Torrent 元数据非法或哈希校验失败。"""


@dataclass(frozen=True)
class MagnetInfo:
    """归一化后的磁力链接标识（v1/v2 至少其一）。"""

    info_hash_v1: str | None
    info_hash_v2: str | None
    display_name: str | None
    trackers: tuple[str, ...]
    exact_length: int | None
    magnet_uri: str

    @property
    def dedup_hash(self) -> str:
        """去重键：v1 优先，v2-only 用 multihash 全文。"""
        return self.info_hash_v1 or self.info_hash_v2 or ""


@dataclass(frozen=True)
class TorrentFile:
    index: int
    path: str
    size: int


@dataclass
class TorrentMeta:
    """Torrent info dict 解析产物（与 libtorrent 获取结果同构，便于统一入库）。"""

    name: str
    info_hash_v1: str | None
    info_hash_v2: str | None
    total_size: int
    piece_length: int | None
    files: list[TorrentFile] = field(default_factory=list)
    trackers: list[str] = field(default_factory=list)

    @property
    def file_count(self) -> int:
        return len(self.files)


def extract_magnets(text: str) -> list[str]:
    """从任意文本（RSS 正文/HTML/帖子）提取全部 magnet 链接（去重保序）。"""
    seen: dict[str, None] = {}
    for match in _MAGNET_RE.finditer(text or ""):
        uri = match.group(0).rstrip(").,;")
        seen.setdefault(uri, None)
    return list(seen)


def extract_torrent_urls(text: str) -> list[str]:
    """提取 .torrent 文件 URL（官方发行版 RSS 常见形态；去重保序）。"""
    seen: dict[str, None] = {}
    for match in _TORRENT_URL_RE.finditer(text or ""):
        url = match.group(0).rstrip(").,;")
        seen.setdefault(url, None)
    return list(seen)


def extract_academic_hashes(text: str) -> list[str]:
    """从 Academic Torrents 详情 URL 提取 v1 info hash（去重保序）。"""
    seen: dict[str, None] = {}
    for match in _ACADEMIC_HASH_RE.finditer(text or ""):
        seen.setdefault(match.group(1).lower(), None)
    return list(seen)


def parse_magnet(uri: str) -> MagnetInfo:
    """解析并归一化 magnet URI；非法输入抛 MagnetError。"""
    if not uri or not uri.lower().startswith("magnet:?"):
        raise MagnetError("not a magnet URI")
    query = parse_qs(urlsplit(uri).query, keep_blank_values=True)
    v1: str | None = None
    v2: str | None = None
    for xt in query.get("xt", []):
        lowered = xt.lower()
        if lowered.startswith("urn:btih:"):
            raw = xt[9:]
            if _HEX40.match(raw):
                v1 = raw.lower()
            elif _BASE32_32.match(raw):
                v1 = base64.b32decode(raw.upper()).hex()
            else:
                raise MagnetError(f"invalid btih: {raw!r}")
        elif lowered.startswith("urn:btmh:"):
            raw = xt[9:].lower()
            if raw.startswith(BT_V2_MULTIHASH_PREFIX) and _HEX64.match(raw[4:]):
                v2 = raw
            else:
                raise MagnetError(f"unsupported btmh multihash: {raw!r}")
    if v1 is None and v2 is None:
        raise MagnetError("magnet missing valid xt (btih/btmh)")
    name = next((n for n in query.get("dn", []) if n), None)
    trackers = tuple(dict.fromkeys(query.get("tr", [])))
    xl: int | None = None
    for raw_xl in query.get("xl", []):
        if raw_xl.isdigit():
            xl = int(raw_xl)
            break
    return MagnetInfo(
        info_hash_v1=v1,
        info_hash_v2=v2,
        display_name=name,
        trackers=trackers,
        exact_length=xl,
        magnet_uri=build_magnet(v1, v2, name, trackers),
    )


def build_magnet(
    info_hash_v1: str | None = None,
    info_hash_v2: str | None = None,
    name: str | None = None,
    trackers: tuple[str, ...] | list[str] = (),
) -> str:
    """由哈希与可选名称/tracker 重建规范 magnet URI（v1 优先作为主 xt）。"""
    if not info_hash_v1 and not info_hash_v2:
        raise MagnetError("build_magnet requires at least one info hash")
    params: list[tuple[str, str]] = []
    if info_hash_v1:
        params.append(("xt", f"urn:btih:{info_hash_v1.lower()}"))
    if info_hash_v2:
        params.append(("xt", f"urn:btmh:{info_hash_v2.lower()}"))
    if name:
        params.append(("dn", name))
    params.extend(("tr", tr) for tr in trackers)
    # 保留 :/@ 不编码：xt=urn:btih: 与 tracker URL 的规范形态
    return "magnet:?" + urlencode(params, safe=":/@")


def parse_torrent(data: bytes) -> TorrentMeta:
    """解析 .torrent 字节串为 TorrentMeta（v1 / v2 / Hybrid 均支持）。"""
    try:
        decoded = bdecode(data)
    except BencodeError as exc:
        raise TorrentError(f"invalid torrent bencode: {exc}") from exc
    if not isinstance(decoded, dict) or b"info" not in decoded:
        raise TorrentError("torrent missing info dict")
    info = decoded[b"info"]
    if not isinstance(info, dict):
        raise TorrentError("torrent info is not a dict")
    info_bytes = bencode(info)

    v1: str | None = None
    v2: str | None = None
    if b"pieces" in info:
        v1 = hashlib.sha1(info_bytes).hexdigest()
    if info.get(b"meta version") == 2 and b"file tree" in info:
        v2 = BT_V2_MULTIHASH_PREFIX + hashlib.sha256(info_bytes).hexdigest()
    if v1 is None and v2 is None:
        raise TorrentError("torrent info has neither pieces (v1) nor file tree (v2)")

    name = _decode_text(info.get(b"name.utf8") or info.get(b"name") or b"")
    if not name:
        raise TorrentError("torrent info missing name")
    piece_length = info.get(b"piece length")
    files = _files_v2(info[b"file tree"]) if v2 else _files_v1(info, name)
    if not files:
        raise TorrentError("torrent has no files")
    if len(files) > MAX_FILES_PER_RESOURCE:
        raise TorrentError(f"too many files: {len(files)}")
    trackers = _trackers(decoded)
    return TorrentMeta(
        name=name,
        info_hash_v1=v1,
        info_hash_v2=v2,
        total_size=sum(f.size for f in files),
        piece_length=piece_length if isinstance(piece_length, int) else None,
        files=files,
        trackers=trackers,
    )


def verify_meta_hash(
    meta: TorrentMeta,
    expected_v1: str | None = None,
    expected_v2: str | None = None,
) -> None:
    """校验获取到的元数据与磁力链接声明的 info hash 一致（BEP 9 要求）。"""
    if expected_v1 and meta.info_hash_v1 != expected_v1.lower():
        raise TorrentError(f"info hash v1 mismatch: expected {expected_v1}")
    if expected_v2 and meta.info_hash_v2 != expected_v2.lower():
        raise TorrentError(f"info hash v2 mismatch: expected {expected_v2}")
    if not expected_v1 and not expected_v2:
        raise TorrentError("no expected info hash provided")


def _decode_text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace").replace("\x00", "")


def _files_v1(info: dict, name: str) -> list[TorrentFile]:
    """v1：单文件（length）或多文件（files[].path 列表）。"""
    if b"files" in info and isinstance(info[b"files"], list):
        files: list[TorrentFile] = []
        for item in info[b"files"]:
            if not isinstance(item, dict):
                continue
            parts = [_decode_text(p) for p in item.get(b"path", []) if isinstance(p, bytes)]
            path = "/".join(part for part in parts if part)
            length = item.get(b"length")
            if path and isinstance(length, int) and length >= 0:
                files.append(TorrentFile(index=len(files), path=path, size=length))
        return files
    length = info.get(b"length")
    if isinstance(length, int) and length >= 0:
        return [TorrentFile(index=0, path=name, size=length)]
    return []


def _files_v2(file_tree: dict) -> list[TorrentFile]:
    """v2：递归遍历 file tree（目录 -> 子树；文件 -> {"": {length, pieces root}}）。"""
    files: list[TorrentFile] = []

    def walk(node: dict, prefix: str) -> None:
        for raw_key in sorted(node):
            key = _decode_text(raw_key)
            child = node[raw_key]
            if not isinstance(child, dict):
                continue
            if key == "":
                length = child.get(b"length")
                if isinstance(length, int) and length >= 0:
                    files.append(TorrentFile(index=len(files), path=prefix, size=length))
            else:
                walk(child, f"{prefix}/{key}" if prefix else key)

    if isinstance(file_tree, dict):
        walk(file_tree, "")
    return files


def _trackers(decoded: dict) -> list[str]:
    trackers: list[str] = []
    announce = decoded.get(b"announce")
    if isinstance(announce, bytes):
        trackers.append(_decode_text(announce))
    for tier in decoded.get(b"announce-list", []) or []:
        if isinstance(tier, list):
            for url in tier:
                if isinstance(url, bytes):
                    trackers.append(_decode_text(url))
    return list(dict.fromkeys(t for t in trackers if t))
