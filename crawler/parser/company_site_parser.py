"""企业官网页面离线解析器（官网富集通道）。

分派链路：官网采集复用 GeneralSpider（render_mode=auto），任务声明
parse_hint=company_site 后直通分派本解析器。

解析规则：
- 页面分类：URL 路径段 + 标题关键词判定
  （home/about/product/solution/news/jobs/contact/other）；
- 业务描述：meta description 优先，兜底正文首段；
- 产品列表：product/solution 页的标题与列表项（启发式，限量）；
- 官方联系渠道：仅企业官方业务渠道（400/800/座机电话、公开邮箱），
  不采集个人手机号（合规红线）；
- 招聘页：岗位标题清单（供 RECRUITMENT_GROWTH 信号规则使用）。
"""

import html as html_lib
import json
import re
from urllib.parse import urlsplit

import trafilatura

from crawler.parser.base_parser import BaseParser

# 页面分类：URL 路径段关键词（小写包含匹配）
_PATH_CATEGORY_RULES = (
    ("jobs", ("job", "zhaopin", "recruit", "career", "join", "hr")),
    ("contact", ("contact", "lianxi", "lxwm")),
    ("product", ("product", "chanpin", "cpzx", "goods")),
    ("solution", ("solution", "fangan", "jiejue")),
    ("news", ("news", "xinwen", "dongtai", "zixun", "gonggao")),
    ("about", ("about", "guanyu", "jianjie", "intro", "company", "gywm")),
)
# 标题关键词兜底（中文站点 URL 无语义时）
_TITLE_CATEGORY_RULES = (
    ("jobs", ("招聘", "诚聘英才", "加入我们", "人才")),
    ("contact", ("联系我们", "联系方式")),
    ("product", ("产品", "产品中心")),
    ("solution", ("解决方案", "方案")),
    ("news", ("新闻", "动态", "资讯")),
    ("about", ("关于我们", "公司简介", "企业简介")),
)

# 官方业务联系渠道（不含个人手机号段）
_PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:400|800)[- ]?\d{3}[- ]?\d{4}(?!\d)"
    r"|(?<!\d)0\d{2,3}[- ]?\d{7,8}(?!\d)"
)
_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# 个人手机号（11 位移动号段）：显式排除，不入联系渠道
_MOBILE_PATTERN = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")

_MAX_PRODUCTS = 30
_MAX_JOBS = 50
_MAX_TEXT_LEN = 20000


def _strip_tags(text: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text or "", flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def _extract_title(html: str) -> str | None:
    match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if match:
        return _strip_tags(match.group(1))[:500] or None
    return None


def _meta_description(html: str) -> str | None:
    match = re.search(
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
        html,
        re.IGNORECASE,
    )
    if not match:
        match = re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']description["\']',
            html,
            re.IGNORECASE,
        )
    return html_lib.unescape(match.group(1)).strip()[:1000] if match else None


def _classify_page(url: str, title: str) -> str:
    """URL 路径段优先，标题关键词兜底；首页单独判定。"""
    path = urlsplit(url).path.lower()
    segments = [s for s in path.split("/") if s]
    for category, keywords in _PATH_CATEGORY_RULES:
        if any(kw in seg for seg in segments for kw in keywords):
            return category
    if not segments or segments[0] in ("index.html", "index.htm", "index.php"):
        return "home"
    for category, keywords in _TITLE_CATEGORY_RULES:
        if any(kw in title for kw in keywords):
            return category
    return "other"


def _extract_headings(html: str, limit: int) -> list[str]:
    """提取 h2/h3 标题与列表项文本（产品/岗位启发式清单）。"""
    items: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"<(h2|h3|li)[^>]*>(.*?)</\1>", html, re.IGNORECASE | re.DOTALL):
        text = _strip_tags(match.group(2))
        if not text or len(text) < 2 or len(text) > 80 or text in seen:
            continue
        seen.add(text)
        items.append(text)
        if len(items) >= limit:
            break
    return items


class CompanySiteParser(BaseParser):
    """企业官网解析：页面分类 + 业务描述 + 产品/岗位清单 + 官方联系渠道。"""

    parser_version = "company-site-v1"

    def parse(self, html: str, url: str) -> dict | None:
        if not html or "<" not in html:
            return None
        title = _extract_title(html) or ""
        category = _classify_page(url, title)

        text = None
        try:
            text = trafilatura.extract(html, include_tables=False, include_links=False)
        except Exception:
            text = None
        if not text:
            text = _strip_tags(html)
        if len(text) < 20:
            return None
        text = text[:_MAX_TEXT_LEN]

        description = _meta_description(html) or text[:300]

        # 官方联系渠道：全文扫描，排除个人手机号
        phones = sorted({m.group(0) for m in _PHONE_PATTERN.finditer(text)})
        emails = sorted(
            {
                m.group(0).lower()
                for m in _EMAIL_PATTERN.finditer(text)
                if not _MOBILE_PATTERN.search(m.group(0))
            }
        )

        metadata: dict = {
            "page_category": category,
            "contact": {"phones": phones[:10], "emails": emails[:10]},
        }
        if category in ("product", "solution"):
            metadata["products"] = _extract_headings(html, _MAX_PRODUCTS)
        if category == "jobs":
            metadata["job_titles"] = _extract_headings(html, _MAX_JOBS)

        return {
            "page_type": "company_site",
            "confidence": 1.0,
            "title": title or urlsplit(url).hostname or "企业官网",
            "description": description,
            "content": json.dumps({"text": text, "page_category": category}, ensure_ascii=False),
            "metadata": metadata,
            "parser_version": self.parser_version,
        }
