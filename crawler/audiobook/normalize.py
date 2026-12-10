"""三源元数据标准化纯函数：原始 JSON -> 统一结构 -> 去重键。

统一结构约定（商业计划第六节）：
- license_status 恒为 needs_review、audio_download_allowed 恒为 False（红线：只采元数据）；
- is_audiobook 区分有声书源（LibriVox）与纯书目源（Google Books / Open Library）；
- 简繁转换首批不做，language 归一为 ISO 639-1 双字母码（zh/en/...）。
"""

import hashlib
import json
import re

# 常见语言名 -> ISO 639-1（LibriVox 返回英文名，Open Library 返回三字母码）
_LANGUAGE_MAP = {
    "english": "en",
    "chinese": "zh",
    "mandarin": "zh",
    "cantonese": "zh",
    "french": "fr",
    "german": "de",
    "spanish": "es",
    "japanese": "ja",
    "korean": "ko",
    "russian": "ru",
    "italian": "it",
    "portuguese": "pt",
    "dutch": "nl",
    "latin": "la",
    "chi": "zh",
    "zho": "zh",
    "eng": "en",
    "fre": "fr",
    "fra": "fr",
    "ger": "de",
    "deu": "de",
    "spa": "es",
    "jpn": "ja",
    "kor": "ko",
    "rus": "ru",
    "ita": "it",
    "por": "pt",
    "dut": "nl",
    "nld": "nl",
    "lat": "la",
}


def language_code(value) -> str | None:
    """语言归一：双字母码原样小写，已知名称/三字母码映射，未知返回 None。"""
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip().lower()
    if len(v) == 2 and v.isalpha():
        return v
    return _LANGUAGE_MAP.get(v)


def normalize_isbn(value) -> str | None:
    """ISBN 归一：去连字符/空格，X 大写；仅接受合法长度的 ISBN10/13。"""
    if value is None:
        return None
    v = re.sub(r"[\s-]", "", str(value)).upper()
    if len(v) == 13 and v.isdigit():
        return v
    if len(v) == 10 and v[:9].isdigit() and v[9] in "0123456789X":
        return v
    return None


def pick_isbns(values) -> tuple[str | None, str | None]:
    """从 ISBN 候选列表挑出 (isbn13, isbn10)，各取首个合法值。"""
    isbn13 = isbn10 = None
    for raw in values or []:
        v = normalize_isbn(raw)
        if v is None:
            continue
        if len(v) == 13 and isbn13 is None:
            isbn13 = v
        elif len(v) == 10 and isbn10 is None:
            isbn10 = v
    return isbn13, isbn10


def make_book_code(title: str, authors: list[str], isbn13: str | None) -> str:
    """书籍去重键：ISBN13 优先，否则 标题+主作者 的确定性 hash（同书异源合并）。"""
    if isbn13:
        return f"isbn:{isbn13}"
    norm_title = re.sub(r"\s+", " ", (title or "").strip()).casefold()
    first_author = (authors[0] if authors else "").strip().casefold()
    digest = hashlib.sha1(f"{norm_title}|{first_author}".encode()).hexdigest()[:24]
    return f"bk:{digest}"


def content_hash(raw: dict) -> str:
    """原始记录内容指纹（键排序 JSON 的 sha256，幂等 upsert 判重依据）。"""
    payload = json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def parse_duration(value) -> int:
    """时长归一为秒：支持 int 秒、'HH:MM:SS' / 'MM:SS' 字符串，非法返回 0。"""
    if isinstance(value, (int, float)) and value >= 0:
        return int(value)
    if isinstance(value, str):
        v = value.strip()
        if v.isdigit():
            return int(v)
        parts = v.split(":")
        if 2 <= len(parts) <= 3 and all(p.strip().isdigit() for p in parts):
            nums = [int(p) for p in parts]
            if len(nums) == 2:
                return nums[0] * 60 + nums[1]
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
    return 0


def _year(value) -> int | None:
    """出版年份：从 '2020' / '2020-01-15' 等提取四位年份。"""
    if isinstance(value, int) and 0 < value < 3000:
        return value
    if isinstance(value, str):
        m = re.search(r"\d{4}", value)
        if m:
            year = int(m.group())
            if 0 < year < 3000:
                return year
    return None


def _unified(source: str, external_id: str, title: str, **kw) -> dict:
    """统一结构骨架：授权红线字段在此固化，任何源不得覆盖。"""
    base = {
        "source": source,
        "external_id": str(external_id),
        "title": title,
        "subtitle": None,
        "original_title": None,
        "authors": [],
        "narrators": [],
        "language": None,
        "description": None,
        "isbn13": None,
        "isbn10": None,
        "publisher": None,
        "publication_year": None,
        "categories": [],
        "cover_url": None,
        "source_url": "",
        "is_audiobook": False,
        "audio_type": "human",
        "duration_seconds": 0,
        "chapter_count": 0,
        "chapters": [],
        "license_status": "needs_review",
        "audio_download_allowed": False,
    }
    base.update(kw)
    return base


def _clean_str(value) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def transform_librivox(raw: dict) -> dict | None:
    """LibriVox extended feed 单条 -> 统一结构（公版朗读录音，仍须逐条版权核验）。"""
    if not isinstance(raw, dict):
        return None
    external_id = raw.get("id")
    title = _clean_str(raw.get("title"))
    if external_id is None or title is None:
        return None
    authors = []
    for a in raw.get("authors") or []:
        if isinstance(a, dict):
            name = " ".join(
                p for p in (a.get("first_name"), a.get("last_name")) if isinstance(p, str) and p
            ).strip()
            if name:
                authors.append(name)
        elif isinstance(a, str) and a.strip():
            authors.append(a.strip())
    chapters = []
    narrators: list[str] = []
    for sec in raw.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        no = sec.get("section_number")
        try:
            no = int(no)
        except (TypeError, ValueError):
            no = len(chapters) + 1
        chapters.append(
            {
                "chapter_no": no,
                "title": _clean_str(sec.get("title")) or f"Section {no}",
                "duration_seconds": parse_duration(sec.get("duration")),
            }
        )
        for reader in sec.get("readers") or []:
            name = None
            if isinstance(reader, dict):
                name = _clean_str(reader.get("display_name") or reader.get("name"))
            elif isinstance(reader, str):
                name = _clean_str(reader)
            if name and name not in narrators:
                narrators.append(name)
    duration = parse_duration(raw.get("totaltimesecs")) or parse_duration(raw.get("totaltime"))
    if not duration and chapters:
        duration = sum(c["duration_seconds"] for c in chapters)
    try:
        num_sections = int(raw.get("num_sections") or 0)
    except (TypeError, ValueError):
        num_sections = 0
    chapter_count = len(chapters) or max(num_sections, 0)
    return _unified(
        "librivox",
        external_id,
        title,
        authors=authors,
        narrators=narrators,
        language=language_code(raw.get("language")),
        description=_clean_str(raw.get("description")),
        publication_year=_year(raw.get("copyright_year")),
        categories=[g.strip() for g in (raw.get("genre") or "").split(",") if g.strip()]
        if isinstance(raw.get("genre"), str)
        else [],
        cover_url=_clean_str(raw.get("coverart_jpg")),
        source_url=_clean_str(raw.get("url_librivox")) or f"https://librivox.org/{external_id}",
        is_audiobook=True,
        duration_seconds=duration,
        chapter_count=chapter_count,
        chapters=chapters,
    )


def transform_google_books(raw: dict) -> dict | None:
    """Google Books volumes 单条 -> 统一结构（纯书目元数据，非有声书）。"""
    if not isinstance(raw, dict):
        return None
    external_id = raw.get("id")
    info = raw.get("volumeInfo") or {}
    title = _clean_str(info.get("title"))
    if not external_id or title is None:
        return None
    identifiers = [
        i.get("identifier") for i in info.get("industryIdentifiers") or [] if isinstance(i, dict)
    ]
    isbn13, isbn10 = pick_isbns(identifiers)
    images = info.get("imageLinks") or {}
    return _unified(
        "google_books",
        external_id,
        title,
        subtitle=_clean_str(info.get("subtitle")),
        authors=[a.strip() for a in info.get("authors") or [] if isinstance(a, str) and a.strip()],
        language=language_code(info.get("language")),
        description=_clean_str(info.get("description")),
        isbn13=isbn13,
        isbn10=isbn10,
        publisher=_clean_str(info.get("publisher")),
        publication_year=_year(info.get("publishedDate")),
        categories=[
            c.strip() for c in info.get("categories") or [] if isinstance(c, str) and c.strip()
        ],
        cover_url=_clean_str(images.get("thumbnail") or images.get("smallThumbnail")),
        source_url=_clean_str(info.get("canonicalVolumeLink") or info.get("infoLink"))
        or f"https://books.google.com/books?id={external_id}",
    )


def transform_open_library(raw: dict) -> dict | None:
    """Open Library search.json doc 单条 -> 统一结构（纯书目元数据）。"""
    if not isinstance(raw, dict):
        return None
    key = raw.get("key")
    title = _clean_str(raw.get("title"))
    if not key or title is None:
        return None
    isbn13, isbn10 = pick_isbns(raw.get("isbn") or [])
    languages = raw.get("language") or []
    # 中文优先（平台定位），否则取首个可识别语言
    lang = None
    codes = [language_code(x) for x in languages if isinstance(x, str)]
    codes = [c for c in codes if c]
    if "zh" in codes:
        lang = "zh"
    elif codes:
        lang = codes[0]
    cover_i = raw.get("cover_i")
    cover_url = f"https://covers.openlibrary.org/b/id/{cover_i}-M.jpg" if cover_i else None
    publishers = raw.get("publisher") or []
    return _unified(
        "open_library",
        key,
        title,
        authors=[
            a.strip() for a in raw.get("author_name") or [] if isinstance(a, str) and a.strip()
        ],
        language=lang,
        isbn13=isbn13,
        isbn10=isbn10,
        publisher=_clean_str(publishers[0]) if publishers else None,
        publication_year=_year(raw.get("first_publish_year")),
        cover_url=cover_url,
        source_url=f"https://openlibrary.org{key}",
    )


TRANSFORMERS = {
    "librivox": transform_librivox,
    "google_books": transform_google_books,
    "open_library": transform_open_library,
}
