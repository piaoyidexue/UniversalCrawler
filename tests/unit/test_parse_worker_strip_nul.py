"""_strip_nul：PostgreSQL 写入前剥离 NUL 字节（invalid byte sequence 0x00 防护）。"""

from crawler.workers.parse_worker import _strip_nul


def test_strip_nul_removes_embedded_nul_bytes() -> None:
    assert _strip_nul("第一章\x00总则") == "第一章总则"
    assert _strip_nul("\x00开头和结尾\x00") == "开头和结尾"


def test_strip_nul_preserves_clean_text() -> None:
    assert _strip_nul("2026年本科招生章程") == "2026年本科招生章程"
    assert _strip_nul("") == ""


def test_strip_nul_handles_none() -> None:
    assert _strip_nul(None) is None


def test_strip_nul_cleans_json_metadata_string() -> None:
    assert _strip_nul('{"title": "a\x00b"}') == '{"title": "ab"}'
