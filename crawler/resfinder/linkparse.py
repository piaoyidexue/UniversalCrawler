"""网盘分享链接识别引擎（纯函数，无 IO）。

职责：从任意文本（Telegram 消息/帖子/README/RSS 正文）中识别 14 类平台分享链接，
关联提取码、归一化 URL、计算去重指纹、清洗标题与启发式分类/质量评分。
"""

import datetime as dt
import hashlib
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from crawler.resfinder.constants import CODE_REQUIRED_PLATFORMS

# 通用 URL 捕获：到空白/中文/常见包裹符为止（中文分享文案常紧贴链接）
_URL_RE = re.compile(r"https?://[^\s<>\"'`\u4e00-\u9fff（）【】]+", re.IGNORECASE)
_MAGNET_RE = re.compile(r"magnet:\?xt=urn:btih:[0-9a-zA-Z]{32,40}[^\s<>\"'）【】]*", re.IGNORECASE)

# 平台判定：(platform, 域名/路径特征正则)，按顺序匹配
_PLATFORM_RULES: list[tuple[str, re.Pattern]] = [
    ("baidu", re.compile(r"(pan|yun)\.baidu\.com/(s/|share/)", re.I)),
    ("quark", re.compile(r"pan\.quark\.cn/s/", re.I)),
    ("alipan", re.compile(r"(www\.)?(alipan|aliyundrive)\.com/s/", re.I)),
    ("115", re.compile(r"(115|115cdn)\.com/s/", re.I)),
    ("xunlei", re.compile(r"pan\.xunlei\.com/s/", re.I)),
    ("uc", re.compile(r"(drive\.uc\.cn|uc\.cn)/s/", re.I)),
    ("tianyi", re.compile(r"cloud\.189\.cn/(t/|web/share)", re.I)),
    ("123", re.compile(r"(www\.)?(123pan|123684|123865|123912)\.(com|cn)/s/", re.I)),
    ("cmcc", re.compile(r"(yun\.139\.com|caiyun\.feixin\.10086\.cn)/s/", re.I)),
    ("gdrive", re.compile(r"drive\.google\.com/(file/d/|open\?|drive/(u/\d+/)?folders/)", re.I)),
    ("onedrive", re.compile(r"(1drv\.ms|sharepoint\.com/:f:/|onedrive\.live\.com)", re.I)),
    ("dropbox", re.compile(r"(www\.)?dropbox\.com/(scl/fi/|sh/|s/)", re.I)),
]

# 归一化时保留的查询参数（其余视为跟踪参数剔除）
_KEEP_PARAMS: dict[str, set[str]] = {
    "baidu": {"pwd"},
    "tianyi": {"code"},
    "gdrive": {"id", "resourcekey"},
    "magnet": {"xt"},
}

# 提取码模式：显式标注优先
_CODE_RE = re.compile(
    r"(?:提取码|访问码|解压码|密码|口令|pwd|pass(?:word)?|code)\s*[:：=]?\s*([a-zA-Z0-9]{4,8})",
    re.IGNORECASE,
)
# 独立 4 位码行（百度常见「链接 + 换行 + abcd」排版）
_BARE_CODE_RE = re.compile(r"(?:^|\n)\s*([a-zA-Z0-9]{4})\s*(?:\n|$)")

# 标题噪声前缀：【电影】[4K]「资源」等分类标签
_TITLE_NOISE_RE = re.compile(r"[【\[「（(][^】\]」）)]{0,20}[】\]」）)]")
_WS_RE = re.compile(r"\s+")

# 分类关键词（按优先级顺序匹配标题）
_CATEGORY_RULES: list[tuple[str, re.Pattern]] = [
    (
        "影视",
        re.compile(
            r"电影|电视剧|剧集|动漫|综艺|纪录片|蓝光|4K|REMUX|蓝光原盘|S\d{1,2}E\d{1,2}|全\d+集",
            re.I,
        ),
    ),
    ("电子书", re.compile(r"电子书|小说|图书|epub|mobi|azw3|kindle|pdf|漫画|绘本|文集", re.I)),
    (
        "课程",
        re.compile(r"课程|教程|网课|培训|讲座|lecture|course|udemy|得到|混沌|考研|考证", re.I),
    ),
    (
        "软件",
        re.compile(r"软件|破解|激活|绿色版|安装包|插件|windows|macos|apk|exe|android|ios", re.I),
    ),
    ("音频", re.compile(r"有声|广播剧|播客|音乐|专辑|flac|mp3|audiobook|评书", re.I)),
]


@dataclass(frozen=True)
class ParsedLink:
    """一条识别出的分享链接（span 为原文中的起止偏移，供提取码窗口定位）。"""

    url: str
    platform: str
    access_code: str | None
    start: int
    end: int


def classify_platform(url: str) -> str:
    """按域名/路径特征判定网盘平台；磁力与未识别分别归 magnet/other。"""
    if url.lower().startswith("magnet:"):
        return "magnet"
    for platform, rule in _PLATFORM_RULES:
        if rule.search(url):
            return platform
    return "other"


def normalize_url(url: str, platform: str) -> str:
    """归一化：去跟踪参数/碎片、小写化磁力哈希、去尾部标点。"""
    url = url.rstrip(".,;:!?、。，；：！？")  # noqa: RUF001 - 中文标点需一并剥离
    if platform == "magnet":
        m = re.search(r"xt=urn:btih:([0-9a-zA-Z]{32,40})", url, re.I)
        if m:
            return f"magnet:?xt=urn:btih:{m.group(1).lower()}"
        return url
    parts = urlsplit(url)
    keep = _KEEP_PARAMS.get(platform, set())
    query_pairs = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() in keep]
    # 百度短链 /s/1xxx 尾随斜杠无语义
    path = parts.path.rstrip("/") if platform != "gdrive" else parts.path
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query_pairs), "")
    )


def fingerprint(url: str) -> str:
    """去重指纹：归一化 URL 的 sha256（调用方须先 normalize_url）。"""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def fingerprint_for_url(url: str) -> str:
    """便捷入口：识别平台 + 归一化 + 指纹（下架提交/审核关联资源用）。"""
    return fingerprint(normalize_url(url.strip(), classify_platform(url.strip())))


def _find_access_code(text: str, start: int, end: int) -> str | None:
    """链接前后 200 字符窗口内关联提取码（显式标注优先，独立 4 位码行兜底）。"""
    window = text[max(0, start - 200) : min(len(text), end + 200)]
    m = _CODE_RE.search(window)
    if m:
        return m.group(1)
    m = _BARE_CODE_RE.search(window)
    return m.group(1) if m else None


def extract_links(text: str) -> list[ParsedLink]:
    """从文本识别全部分享链接（含磁力），关联提取码；other 平台丢弃。"""
    if not text:
        return []
    found: list[ParsedLink] = []
    seen: set[str] = set()
    for m in list(_URL_RE.finditer(text)) + list(_MAGNET_RE.finditer(text)):
        raw = m.group(0)
        platform = classify_platform(raw)
        if platform == "other":
            continue
        url = normalize_url(raw, platform)
        if url in seen:
            continue
        seen.add(url)
        code = _find_access_code(text, m.start(), m.end())
        # 百度 ?pwd=xxxx 参数即提取码
        if not code and platform == "baidu":
            pm = re.search(r"[?&]pwd=([a-zA-Z0-9]{4})", raw, re.I)
            if pm:
                code = pm.group(1)
        found.append(ParsedLink(url, platform, code, m.start(), m.end()))
    return found


def clean_title(text: str, max_len: int = 500) -> str:
    """标题清洗：去分类标签噪声、折叠空白、截断。"""
    title = _TITLE_NOISE_RE.sub(" ", text or "")
    title = _WS_RE.sub(" ", title).strip(" -—|·:：")
    return title[:max_len]


def guess_category(title: str) -> str:
    """关键词启发式分类（无命中归「其他」）。"""
    for category, rule in _CATEGORY_RULES:
        if rule.search(title or ""):
            return category
    return "其他"


def title_norm(title: str) -> str:
    """检索归一化：小写 + 折叠空白（trgm 相似度检索目标列）。"""
    return _WS_RE.sub(" ", (title or "").lower()).strip()


def quality_score(
    title: str,
    access_code: str | None,
    platform: str,
    source_count: int = 1,
    publish_time: dt.datetime | None = None,
    now: dt.datetime | None = None,
) -> int:
    """0-100 质量分：标题完整度 30 + 提取码齐全 20 + 多源佐证 ≤20 + 新鲜度 ≤30。"""
    score = 0
    if len(title or "") >= 4:
        score += 30
    if access_code or platform not in CODE_REQUIRED_PLATFORMS:
        score += 20
    score += min(20, 5 * max(1, source_count))
    if publish_time is not None:
        now = now or dt.datetime.now(dt.UTC)
        if publish_time.tzinfo is None:
            publish_time = publish_time.replace(tzinfo=dt.UTC)
        age_days = max(0.0, (now - publish_time).total_seconds() / 86400)
        score += max(0, int(30 * (1 - age_days / 90)))
    return min(100, score)
