"""有声书三源标准化纯函数单测：统一结构 / ISBN 归一 / 去重键 / 脏数据容错。"""

from crawler.audiobook.normalize import (
    TRANSFORMERS,
    content_hash,
    language_code,
    make_book_code,
    normalize_isbn,
    parse_duration,
    pick_isbns,
    transform_google_books,
    transform_librivox,
    transform_open_library,
)

# ---- 三源 fixture（形状对齐官方 API 真实返回）----

LIBRIVOX_RAW = {
    "id": "12345",
    "title": "it_ab_测试有声书",
    "description": "公版作品朗读。",
    "language": "English",
    "copyright_year": "1920",
    "num_sections": "2",
    "totaltime": "01:02:03",
    "totaltimesecs": 3723,
    "genre": "Fiction, Literature",
    "url_librivox": "https://librivox.org/it-ab-test/",
    "coverart_jpg": "https://librivox.org/cover.jpg",
    "authors": [{"first_name": "it_ab_作者", "last_name": "甲"}],
    "sections": [
        {
            "section_number": "1",
            "title": "Chapter One",
            "duration": "00:30:00",
            "readers": [{"display_name": "it_ab_朗读乙"}],
        },
        {
            "section_number": "2",
            "title": "Chapter Two",
            "duration": "00:32:03",
            "readers": [{"display_name": "it_ab_朗读乙"}, {"name": "it_ab_朗读丙"}],
        },
    ],
}

GOOGLE_BOOKS_RAW = {
    "id": "it_ab_gb_1",
    "volumeInfo": {
        "title": "it_ab_谷歌书目",
        "subtitle": "副标题",
        "authors": ["it_ab_作者丁", "  "],
        "publisher": "it_ab_出版社",
        "publishedDate": "2020-01-15",
        "language": "zh-CN",
        "description": "书目简介。",
        "industryIdentifiers": [
            {"type": "ISBN_10", "identifier": "7-111-12345-X"},
            {"type": "ISBN_13", "identifier": "978-7-111-12345-6"},
        ],
        "categories": ["Fiction / Classics"],
        "imageLinks": {"thumbnail": "https://books.google.com/cover.jpg"},
        "canonicalVolumeLink": "https://books.google.com/books?id=it_ab_gb_1",
    },
}

OPEN_LIBRARY_RAW = {
    "key": "/works/it_ab_OL1W",
    "title": "it_ab_开放书目",
    "author_name": ["it_ab_作者戊"],
    "language": ["eng", "chi"],
    "isbn": ["9787111123456", "711112345X"],
    "publisher": ["it_ab_开放出版社", "另一家"],
    "first_publish_year": 1999,
    "cover_i": 123456,
}


class TestLanguageCode:
    def test_two_letter_passthrough(self):
        assert language_code("ZH") == "zh"
        assert language_code(" en ") == "en"

    def test_names_and_three_letter(self):
        assert language_code("English") == "en"
        assert language_code("Mandarin") == "zh"
        assert language_code("chi") == "zh"
        assert language_code("zho") == "zh"
        assert language_code("fra") == "fr"

    def test_unknown_and_dirty(self):
        assert language_code("klingon") is None
        assert language_code("") is None
        assert language_code(None) is None
        assert language_code(123) is None

    def test_bcp47_prefix_not_mapped(self):
        # zh-CN 等带地区标签首批不归一（返回 None，不崩溃）
        assert language_code("zh-CN") is None


class TestIsbn:
    def test_strip_hyphens_and_spaces(self):
        assert normalize_isbn("978-7-111-12345-6") == "9787111123456"
        assert normalize_isbn(" 7 111 12345 x ") == "711112345X"

    def test_invalid_lengths_rejected(self):
        assert normalize_isbn("123") is None
        assert normalize_isbn("97871111234567") is None
        assert normalize_isbn(None) is None
        assert normalize_isbn("abcdefghij") is None

    def test_pick_isbns_first_valid_each(self):
        isbn13, isbn10 = pick_isbns(["bad", "7-111-12345-X", "978-7-111-12345-6", "9780000000002"])
        assert isbn13 == "9787111123456"
        assert isbn10 == "711112345X"
        assert pick_isbns(None) == (None, None)
        assert pick_isbns([]) == (None, None)


class TestBookCode:
    def test_isbn13_priority(self):
        assert make_book_code("任意标题", ["作者"], "9787111123456") == "isbn:9787111123456"

    def test_deterministic_hash_stable_across_whitespace_case(self):
        a = make_book_code("It_AB 测试书", ["Author Name"], None)
        b = make_book_code("  it_ab   测试书 ", ["author name"], None)
        assert a == b
        assert a.startswith("bk:")

    def test_different_author_different_code(self):
        a = make_book_code("同名书", ["作者甲"], None)
        b = make_book_code("同名书", ["作者乙"], None)
        assert a != b

    def test_empty_inputs_no_crash(self):
        assert make_book_code("", [], None).startswith("bk:")


class TestContentHash:
    def test_key_order_independent(self):
        assert content_hash({"a": 1, "b": [2, 3]}) == content_hash({"b": [2, 3], "a": 1})

    def test_value_change_changes_hash(self):
        assert content_hash({"a": 1}) != content_hash({"a": 2})


class TestParseDuration:
    def test_variants(self):
        assert parse_duration(3723) == 3723
        assert parse_duration("3723") == 3723
        assert parse_duration("01:02:03") == 3723
        assert parse_duration("30:00") == 1800

    def test_invalid_returns_zero(self):
        assert parse_duration(None) == 0
        assert parse_duration("abc") == 0
        assert parse_duration(-5) == 0
        assert parse_duration("1:2:3:4") == 0


class TestTransformLibrivox:
    def test_full_fixture(self):
        u = transform_librivox(LIBRIVOX_RAW)
        assert u["source"] == "librivox"
        assert u["external_id"] == "12345"
        assert u["title"] == "it_ab_测试有声书"
        assert u["authors"] == ["it_ab_作者 甲"]
        assert u["narrators"] == ["it_ab_朗读乙", "it_ab_朗读丙"]
        assert u["language"] == "en"
        assert u["is_audiobook"] is True
        assert u["duration_seconds"] == 3723
        assert u["chapter_count"] == 2
        assert u["chapters"][0] == {
            "chapter_no": 1,
            "title": "Chapter One",
            "duration_seconds": 1800,
        }
        assert u["categories"] == ["Fiction", "Literature"]
        assert u["publication_year"] == 1920
        assert u["source_url"] == "https://librivox.org/it-ab-test/"

    def test_redline_fields_fixed(self):
        u = transform_librivox(LIBRIVOX_RAW)
        assert u["license_status"] == "needs_review"
        assert u["audio_download_allowed"] is False

    def test_missing_id_or_title_skipped(self):
        assert transform_librivox({"title": "无 id"}) is None
        assert transform_librivox({"id": "1"}) is None
        assert transform_librivox({"id": "1", "title": "   "}) is None
        assert transform_librivox("not a dict") is None

    def test_dirty_sections_tolerated(self):
        raw = {
            "id": "9",
            "title": "脏数据书",
            "authors": ["纯字符串作者", {"first_name": None, "last_name": None}, 42],
            "sections": [
                "not a dict",
                {"section_number": "bad", "title": None, "duration": "xx"},
            ],
            "num_sections": "not-int",
        }
        u = transform_librivox(raw)
        assert u["authors"] == ["纯字符串作者"]
        # 非法 section_number 回退为顺序编号；缺标题回退 Section N
        assert u["chapters"] == [{"chapter_no": 1, "title": "Section 1", "duration_seconds": 0}]
        assert u["chapter_count"] == 1
        assert u["duration_seconds"] == 0

    def test_duration_fallback_to_chapter_sum(self):
        raw = {
            "id": "10",
            "title": "无总时长",
            "sections": [{"section_number": 1, "duration": "00:10:00"}],
        }
        assert transform_librivox(raw)["duration_seconds"] == 600


class TestTransformGoogleBooks:
    def test_full_fixture(self):
        u = transform_google_books(GOOGLE_BOOKS_RAW)
        assert u["source"] == "google_books"
        assert u["external_id"] == "it_ab_gb_1"
        assert u["title"] == "it_ab_谷歌书目"
        assert u["subtitle"] == "副标题"
        assert u["authors"] == ["it_ab_作者丁"]
        assert u["isbn13"] == "9787111123456"
        assert u["isbn10"] == "711112345X"
        assert u["publisher"] == "it_ab_出版社"
        assert u["publication_year"] == 2020
        assert u["is_audiobook"] is False
        assert u["chapters"] == []
        assert u["license_status"] == "needs_review"
        assert u["audio_download_allowed"] is False

    def test_missing_title_or_id_skipped(self):
        assert transform_google_books({"id": "x", "volumeInfo": {}}) is None
        assert transform_google_books({"volumeInfo": {"title": "无 id"}}) is None
        assert transform_google_books(None) is None

    def test_minimal_volume_no_crash(self):
        u = transform_google_books({"id": "min", "volumeInfo": {"title": "极简"}})
        assert u["isbn13"] is None
        assert u["authors"] == []
        assert u["source_url"] == "https://books.google.com/books?id=min"


class TestTransformOpenLibrary:
    def test_full_fixture(self):
        u = transform_open_library(OPEN_LIBRARY_RAW)
        assert u["source"] == "open_library"
        assert u["external_id"] == "/works/it_ab_OL1W"
        assert u["title"] == "it_ab_开放书目"
        assert u["authors"] == ["it_ab_作者戊"]
        # 中文优先（平台定位）
        assert u["language"] == "zh"
        assert u["isbn13"] == "9787111123456"
        assert u["isbn10"] == "711112345X"
        assert u["publisher"] == "it_ab_开放出版社"
        assert u["publication_year"] == 1999
        assert u["cover_url"] == "https://covers.openlibrary.org/b/id/123456-M.jpg"
        assert u["source_url"] == "https://openlibrary.org/works/it_ab_OL1W"
        assert u["is_audiobook"] is False

    def test_missing_key_or_title_skipped(self):
        assert transform_open_library({"title": "无 key"}) is None
        assert transform_open_library({"key": "/works/X"}) is None
        assert transform_open_library([]) is None

    def test_no_language_no_crash(self):
        u = transform_open_library({"key": "/works/X", "title": "无语言"})
        assert u["language"] is None
        assert u["cover_url"] is None


class TestTransformerRegistry:
    def test_all_sources_registered(self):
        assert set(TRANSFORMERS) == {"librivox", "google_books", "open_library"}

    def test_redline_holds_for_every_source(self):
        fixtures = {
            "librivox": LIBRIVOX_RAW,
            "google_books": GOOGLE_BOOKS_RAW,
            "open_library": OPEN_LIBRARY_RAW,
        }
        for source, raw in fixtures.items():
            u = TRANSFORMERS[source](raw)
            assert u["license_status"] == "needs_review", source
            assert u["audio_download_allowed"] is False, source
