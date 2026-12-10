"""中国政府采购网（ccgp）公告离线解析器。

分派链路：CcgpSpider 搜索列表页带 parse_hint=ccgp_list、公告详情页带
parse_hint=ccgp_notice，pg_storage 写入 crawl_parse_task.parser_type 后直通分派。

解析规则（纯文本正则，不依赖页面 DOM 结构稳定性）：
- 公告类型：标题/正文关键词判定（采购/招标/中标/合同/其他）；
- 采购人 / 供应商 / 预算金额 / 中标金额 / 截止时间 / 行政区域 / 项目名称：
  标签后取值（兼容"字段名：值"与表格拆行两种排版）；
- 提取失败的字段置 None，不臆造（情报引擎按字段完整率计质量分）。
"""

import html as html_lib
import json
import re
from urllib.parse import parse_qsl, urlsplit

from crawler.parser.base_parser import BaseParser

# 公告类型关键词（按优先级判定）
_NOTICE_TYPE_RULES = (
    ("中标", ("中标", "成交", "结果公告")),
    ("合同", ("合同公告", "合同公示")),
    ("招标", ("招标", "公开招标", "竞争性谈判", "竞争性磋商", "询价", "邀请招标")),
    ("采购", ("采购", "采购意向", "需求公示")),
)

# 字段提取正则：标签 + 分隔符（冒号/空白）+ 值（截断到常见分隔符）
_VALUE = r"[：:\s]*([^\s，,。;；：:]{2,80})"
_FIELD_PATTERNS = {
    "purchaser": re.compile(r"采购人(?:名称|信息)?" + _VALUE),
    "supplier": re.compile(r"(?:(?:中标|成交)(?:供应商|候选人)|供应商)(?:名称)?" + _VALUE),
    "project_name": re.compile(r"项目名称" + _VALUE),
    "region": re.compile(r"行政区域" + _VALUE),
    "agency": re.compile(r"代理机构(?:名称)?" + _VALUE),
}
_BUDGET_PATTERN = re.compile(r"预算金额[：:\s]*([\d,，.]+)\s*(万元|元)?")
_BID_AMOUNT_PATTERN = re.compile(r"(?:中标|成交)金额[：:\s]*([\d,，.]+)\s*(万元|元)?")
_DEADLINE_PATTERN = re.compile(
    r"截止(?:时间|日期)[：:\s]*(\d{4}[年/-]\d{1,2}[月/-]\d{1,2}日?"
    r"(?:\s*\d{1,2}[时:点]\d{0,2}(?:分)?)?)"
)
_DATE_PATTERN = re.compile(r"(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})")

# 搜索列表公告链接（www.ccgp.gov.cn 公告详情页）
_LIST_LINK_PATTERN = re.compile(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)


def _strip_tags(text: str) -> str:
    """去除 HTML 标签并压缩空白（表格单元格以空格分隔）。"""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text or "", flags=re.DOTALL)
    text = re.sub(r"</(p|div|li|tr|td|h[1-6])>", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def _extract_title(html: str) -> str | None:
    match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if match:
        title = _strip_tags(match.group(1))
        # 去除站点后缀（如 "_中国政府采购网"）
        title = re.split(r"[_|]\s*中国政府采购网", title)[0].strip()
        if title:
            return title[:500]
    match = re.search(r"<h[12][^>]*>(.*?)</h[12]>", html, re.IGNORECASE | re.DOTALL)
    if match:
        return _strip_tags(match.group(1))[:500] or None
    return None


def _classify_notice(title: str, text: str) -> str:
    """按标题优先、正文兜底判定公告类型。"""
    for notice_type, keywords in _NOTICE_TYPE_RULES:
        if any(kw in title for kw in keywords):
            return notice_type
    head = text[:2000]
    for notice_type, keywords in _NOTICE_TYPE_RULES:
        if any(kw in head for kw in keywords):
            return notice_type
    return "其他"


def _parse_amount(match: re.Match | None) -> tuple[str | None, str | None]:
    """金额正则命中 -> (数值字符串, 单位)；未命中 (None, None)。"""
    if not match:
        return None, None
    return match.group(1).replace(",", "").replace("，", ""), match.group(2) or "元"


class CcgpNoticeParser(BaseParser):
    """ccgp 公告详情页解析：公告类型 + 交易主体 + 金额 + 截止时间。"""

    parser_version = "ccgp-notice-v1"

    def parse(self, html: str, url: str) -> dict | None:
        if not html or "<" not in html:
            return None
        text = _strip_tags(html)
        if len(text) < 30:
            return None
        title = _extract_title(html) or text[:100]
        notice_type = _classify_notice(title, text)

        fields: dict = {}
        for key, pattern in _FIELD_PATTERNS.items():
            match = pattern.search(text)
            fields[key] = match.group(1).strip() if match else None
        budget_amount, budget_unit = _parse_amount(_BUDGET_PATTERN.search(text))
        bid_amount, bid_unit = _parse_amount(_BID_AMOUNT_PATTERN.search(text))
        deadline_match = _DEADLINE_PATTERN.search(text)

        # 发布时间：优先"发布时间"标签附近日期，兜底正文首个日期
        publish_time = None
        pub_match = re.search(r"发布时间[：:\s]*" + _DATE_PATTERN.pattern, text)
        date_match = pub_match or _DATE_PATTERN.search(text[:1500])
        if date_match:
            groups = date_match.groups()[-3:]
            publish_time = f"{groups[0]}-{int(groups[1]):02d}-{int(groups[2]):02d}"

        metadata = {
            "notice_type": notice_type,
            **fields,
            "budget_amount": budget_amount,
            "budget_unit": budget_unit,
            "bid_amount": bid_amount,
            "bid_unit": bid_unit,
            "deadline": deadline_match.group(1) if deadline_match else None,
        }
        return {
            "page_type": "ccgp_notice",
            "confidence": 1.0,
            "title": title,
            "description": fields.get("project_name") or text[:300],
            "content": text,
            "publish_time": publish_time,
            "metadata": metadata,
            "parser_version": self.parser_version,
        }


class CcgpListParser(BaseParser):
    """ccgp 搜索列表页解析：公告链接清单 + 关键词/页码元数据。"""

    parser_version = "ccgp-list-v1"

    def parse(self, html: str, url: str) -> dict | None:
        if not html or "<" not in html:
            return None
        query = dict(parse_qsl(urlsplit(url).query))
        notices: list[dict] = []
        seen: set[str] = set()
        for href, anchor in _LIST_LINK_PATTERN.findall(html):
            href = html_lib.unescape(href.strip())
            if "ccgp.gov.cn" not in href or not href.startswith(("http://", "https://")):
                continue
            title = _strip_tags(anchor)
            if not title or len(title) < 6 or href in seen:
                continue
            seen.add(href)
            notices.append({"url": href, "title": title[:300]})
        return {
            "page_type": "ccgp_list",
            "confidence": 1.0,
            "title": f"ccgp 搜索列表({query.get('kw', '')})",
            "description": f"本页 {len(notices)} 条公告",
            "content": json.dumps(notices, ensure_ascii=False),
            "metadata": {
                "keyword": query.get("kw", ""),
                "page_index": query.get("page_index", "1"),
                "item_count": len(notices),
            },
            "parser_version": self.parser_version,
        }
