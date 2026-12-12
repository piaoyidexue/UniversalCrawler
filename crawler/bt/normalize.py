"""资源名称归一化、分类推断与 NUL 清洗（入库统一防护）。"""

import re

from crawler.bt.constants import (
    CATEGORY_EXTENSIONS,
    CATEGORY_OTHER,
    MAX_NAME_LEN,
)
from crawler.bt.magnet import TorrentFile

_WS = re.compile(r"\s+")


def clean_name(name: str | None) -> str:
    """名称清洗：剔除 NUL、压缩空白、截断（PostgreSQL text 不接受 \\u0000）。"""
    text = (name or "").replace("\x00", "").strip()
    return _WS.sub(" ", text)[:MAX_NAME_LEN]


def name_norm(name: str) -> str:
    """搜索归一化：小写 + 压缩空白（pg_trgm GIN 索引列）。"""
    return _WS.sub(" ", (name or "").lower()).strip()[:MAX_NAME_LEN]


def sanitize_nul(obj):
    """递归剔除 NUL 字符（JSONB 入库前统一调用，沿用 audiobook _sanitize 模式）。"""
    if isinstance(obj, str):
        return obj.replace("\x00", "")
    if isinstance(obj, dict):
        return {k: sanitize_nul(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_nul(v) for v in obj]
    return obj


def guess_category(files: list[TorrentFile]) -> str:
    """按文件扩展名多数决推断分类（无命中归"其他"）。"""
    counts: dict[str, int] = {}
    for file in files:
        dot = file.path.rfind(".")
        if dot < 0:
            continue
        ext = file.path[dot:].lower()
        for category, extensions in CATEGORY_EXTENSIONS.items():
            if ext in extensions:
                counts[category] = counts.get(category, 0) + 1
                break
    if not counts:
        return CATEGORY_OTHER
    return max(counts, key=lambda c: counts[c])
