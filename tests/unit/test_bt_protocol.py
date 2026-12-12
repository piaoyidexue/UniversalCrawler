"""BT 协议层单元测试：bencode / Magnet / Torrent 解析 / 归一化（不出网、不依赖 PG）。"""

import base64
import hashlib

import pytest
from crawler.bt.adapters.rss import RssAdapter
from crawler.bt.adapters.torznab import TorznabAdapter
from crawler.bt.bencode import BencodeError, bdecode, bencode
from crawler.bt.magnet import (
    MagnetError,
    TorrentError,
    build_magnet,
    extract_academic_hashes,
    extract_magnets,
    extract_torrent_urls,
    parse_magnet,
    parse_torrent,
    verify_meta_hash,
)
from crawler.bt.normalize import clean_name, guess_category, name_norm, sanitize_nul

HASH_BYTES = bytes(range(20))
HASH_HEX = HASH_BYTES.hex()
HASH_B32 = base64.b32encode(HASH_BYTES).decode()
V2_HEX = "1220" + hashlib.sha256(b"v2-info").hexdigest()


# ---- bencode ----


def test_bencode_roundtrip():
    value = {b"a": 1, b"b": [b"x", 2, {b"k": b"v"}], b"z": b""}
    assert bdecode(bencode(value)) == value


def test_bencode_sorts_dict_keys():
    assert bencode({b"b": 1, b"a": 2}) == b"d1:ai2e1:bi1ee"


def test_bencode_str_keys_utf8():
    assert bdecode(bencode({"名": "值"})) == {"名".encode(): "值".encode()}


@pytest.mark.parametrize(
    "data",
    [b"", b"i12", b"3:ab", b"l1:a", b"d1:a", b"i-0e", b"i03e", b"1:a1:b", b"d1:bi1e1:ai2ee"],
)
def test_bdecode_invalid(data):
    with pytest.raises(BencodeError):
        bdecode(data)


def test_bdecode_trailing_data():
    with pytest.raises(BencodeError):
        bdecode(b"i1ei2e")


# ---- Magnet ----


def test_parse_magnet_hex():
    info = parse_magnet(f"magnet:?xt=urn:btih:{HASH_HEX.upper()}&dn=test&tr=udp://t:1/announce")
    assert info.info_hash_v1 == HASH_HEX
    assert info.info_hash_v2 is None
    assert info.display_name == "test"
    assert info.trackers == ("udp://t:1/announce",)
    assert info.magnet_uri.startswith(f"magnet:?xt=urn:btih:{HASH_HEX}")


def test_parse_magnet_base32():
    info = parse_magnet(f"magnet:?xt=urn:btih:{HASH_B32}")
    assert info.info_hash_v1 == HASH_HEX


def test_parse_magnet_btmh_v2_only():
    info = parse_magnet(f"magnet:?xt=urn:btmh:{V2_HEX}")
    assert info.info_hash_v1 is None
    assert info.info_hash_v2 == V2_HEX
    assert info.dedup_hash == V2_HEX


def test_parse_magnet_hybrid():
    info = parse_magnet(f"magnet:?xt=urn:btih:{HASH_HEX}&xt=urn:btmh:{V2_HEX}")
    assert info.info_hash_v1 == HASH_HEX
    assert info.info_hash_v2 == V2_HEX


def test_parse_magnet_xl():
    info = parse_magnet(f"magnet:?xt=urn:btih:{HASH_HEX}&xl=12345")
    assert info.exact_length == 12345


@pytest.mark.parametrize(
    "uri",
    [
        "",
        "https://example.com",
        "magnet:?dn=no-xt",
        f"magnet:?xt=urn:btih:{'z' * 40}",
        "magnet:?xt=urn:btih:abc",
        "magnet:?xt=urn:btmh:0000abcd",
        "magnet:?xt=urn:sha1:abcd",
    ],
)
def test_parse_magnet_invalid(uri):
    with pytest.raises(MagnetError):
        parse_magnet(uri)


def test_build_magnet_requires_hash():
    with pytest.raises(MagnetError):
        build_magnet()


def test_extract_magnets_dedup_and_trim():
    text = (
        f"前缀 magnet:?xt=urn:btih:{HASH_HEX}&dn=a 后缀 "
        f"(magnet:?xt=urn:btih:{HASH_HEX}&dn=a) "
        f"magnet:?xt=urn:btih:{HASH_B32}."
    )
    magnets = extract_magnets(text)
    assert len(magnets) == 2
    assert magnets[0] == f"magnet:?xt=urn:btih:{HASH_HEX}&dn=a"


# ---- Torrent ----


def _v1_single_torrent() -> bytes:
    info = {
        b"name": b"demo.iso",
        b"piece length": 262144,
        b"pieces": b"\x01" * 20,
        b"length": 1024,
    }
    return bencode({b"announce": b"udp://t:1/announce", b"info": info})


def _v1_multi_torrent() -> bytes:
    info = {
        b"name": b"album",
        b"piece length": 262144,
        b"pieces": b"\x01" * 20,
        b"files": [
            {b"path": [b"01.mp3"], b"length": 100},
            {b"path": [b"02.mp3"], b"length": 200},
            {b"path": [b"cover.jpg"], b"length": 10},
        ],
    }
    return bencode(
        {
            b"announce": b"udp://t:1/announce",
            b"announce-list": [[b"udp://t2:2/announce"]],
            b"info": info,
        }
    )


def _v2_torrent() -> bytes:
    info = {
        b"name": b"dataset",
        b"piece length": 262144,
        b"meta version": 2,
        b"file tree": {
            b"sub": {
                b"a.bin": {b"": {b"length": 7, b"pieces root": b"\x02" * 32}},
                b"b.bin": {b"": {b"length": 9, b"pieces root": b"\x03" * 32}},
            }
        },
    }
    return bencode({b"info": info})


def test_parse_torrent_v1_single():
    meta = parse_torrent(_v1_single_torrent())
    expected = hashlib.sha1(bencode(bdecode(_v1_single_torrent())[b"info"])).hexdigest()
    assert meta.info_hash_v1 == expected
    assert meta.info_hash_v2 is None
    assert meta.name == "demo.iso"
    assert meta.total_size == 1024
    assert meta.file_count == 1
    assert meta.files[0].path == "demo.iso"
    assert meta.trackers == ["udp://t:1/announce"]


def test_parse_torrent_v1_multi():
    meta = parse_torrent(_v1_multi_torrent())
    assert meta.file_count == 3
    assert meta.total_size == 310
    assert [f.path for f in meta.files] == ["01.mp3", "02.mp3", "cover.jpg"]
    assert meta.trackers == ["udp://t:1/announce", "udp://t2:2/announce"]
    assert guess_category(meta.files) == "音频"


def test_parse_torrent_v2():
    meta = parse_torrent(_v2_torrent())
    expected = "1220" + hashlib.sha256(bencode(bdecode(_v2_torrent())[b"info"])).hexdigest()
    assert meta.info_hash_v1 is None
    assert meta.info_hash_v2 == expected
    assert meta.total_size == 16
    assert [f.path for f in meta.files] == ["sub/a.bin", "sub/b.bin"]


def test_parse_torrent_hybrid():
    decoded = bdecode(_v1_single_torrent())
    decoded[b"info"][b"meta version"] = 2
    decoded[b"info"][b"file tree"] = {
        b"demo.iso": {b"": {b"length": 1024, b"pieces root": b"\x02" * 32}}
    }
    meta = parse_torrent(bencode(decoded))
    assert meta.info_hash_v1 is not None
    assert meta.info_hash_v2 is not None


def test_parse_torrent_invalid():
    with pytest.raises(TorrentError):
        parse_torrent(b"not-bencode")
    with pytest.raises(TorrentError):
        parse_torrent(bencode({b"announce": b"x"}))
    with pytest.raises(TorrentError):
        parse_torrent(bencode({b"info": {b"name": b"x"}}))


def test_verify_meta_hash():
    meta = parse_torrent(_v1_single_torrent())
    verify_meta_hash(meta, expected_v1=meta.info_hash_v1)
    with pytest.raises(TorrentError):
        verify_meta_hash(meta, expected_v1="0" * 40)
    with pytest.raises(TorrentError):
        verify_meta_hash(meta)


def test_magnet_torrent_hash_consistency():
    """magnet 声明的哈希与 .torrent 计算结果闭环一致。"""
    meta = parse_torrent(_v1_single_torrent())
    info = parse_magnet(build_magnet(meta.info_hash_v1, name=meta.name))
    verify_meta_hash(meta, expected_v1=info.info_hash_v1)


# ---- 采集形态提取（.torrent URL / 学术哈希）与适配器降级 ----


def test_extract_torrent_urls_dedup_and_trim():
    text = (
        "https://torrent.fedoraproject.org/torrents/Fedora-44.torrent "
        "(https://x.test/a.torrent). "
        "https://torrent.fedoraproject.org/torrents/Fedora-44.torrent "
        "https://x.test/details/123"
    )
    assert extract_torrent_urls(text) == [
        "https://torrent.fedoraproject.org/torrents/Fedora-44.torrent",
        "https://x.test/a.torrent",
    ]


def test_extract_academic_hashes_lower_dedup():
    text = (
        f"https://academictorrents.com/details/{HASH_HEX.upper()} "
        f"https://academictorrents.com/details/{HASH_HEX}"
    )
    assert extract_academic_hashes(text) == [HASH_HEX]


def test_rss_normalize_torrent_url():
    adapter = RssAdapter(None, {})  # normalize 纯同步，不触网
    url = "https://torrent.fedoraproject.org/torrents/Fedora-44.torrent"
    items = adapter.normalize({"title": "Fedora 44", "link": url})
    assert len(items) == 1
    assert items[0].magnet_uri == ""
    assert items[0].torrent_url == url
    assert items[0].title == "Fedora 44"


def test_rss_normalize_academic_hash():
    adapter = RssAdapter(None, {})
    items = adapter.normalize(
        {"title": "dataset", "link": f"https://academictorrents.com/details/{HASH_HEX}"}
    )
    assert len(items) == 1
    assert items[0].torrent_url is None
    assert parse_magnet(items[0].magnet_uri).info_hash_v1 == HASH_HEX


def test_rss_normalize_magnet_priority():
    adapter = RssAdapter(None, {})
    items = adapter.normalize(
        {
            "title": "x",
            "link": f"magnet:?xt=urn:btih:{HASH_HEX}",
            "summary": "https://a.test/f.torrent",
        }
    )
    assert len(items) == 1
    assert items[0].magnet_uri
    assert items[0].torrent_url is None


def test_torznab_normalize_torrent_enclosure():
    adapter = TorznabAdapter(None, {})
    items = adapter.normalize(
        {
            "title": "iso",
            "enclosures": ["https://idx.test/dl/1.torrent"],
            "link": "https://idx.test/details/1",
        }
    )
    assert len(items) == 1
    assert items[0].torrent_url == "https://idx.test/dl/1.torrent"
    assert items[0].magnet_uri == ""


# ---- 归一化 ----


def test_clean_name_nul_and_whitespace():
    assert clean_name("  a\x00b\t c  ") == "ab c"
    assert clean_name(None) == ""
    assert len(clean_name("x" * 900)) == 500


def test_name_norm():
    assert name_norm("  Hello   WORLD ") == "hello world"


def test_sanitize_nul_recursive():
    assert sanitize_nul({"a": ["x\x00y", {"b": "\x00"}]}) == {"a": ["xy", {"b": ""}]}


def test_guess_category_majority():
    from crawler.bt.magnet import TorrentFile

    files = [
        TorrentFile(0, "a.mp4", 100),
        TorrentFile(1, "b.mkv", 100),
        TorrentFile(2, "c.nfo", 1),
    ]
    assert guess_category(files) == "视频"
    assert guess_category([TorrentFile(0, "readme", 1)]) == "其他"
