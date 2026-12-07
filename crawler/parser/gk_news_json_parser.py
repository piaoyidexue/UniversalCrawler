"""掌上高考（www.gaokao.cn）招生快讯 JSON 静态数据解析器。

- 完全离线：仅解析已落库的 JSON 响应体，禁止发起任何网络请求；
- 两种响应结构：
  1. 院校快讯列表 `{"code":"0000","data":[{id, school_id, type, title, year, ...}]}`
     -> title 为"院校招生快讯列表"，content 为条目 JSON，metadata 含类型/年份分布；
  2. 快讯详情 `{"code":"0000","data":{id, school_id, type, title, content, year, ...}}`
     -> title 用快讯标题，content 为章程/简章 HTML 全文，description 为纯文本摘要；
- 解析失败返回 None（调用方回退 GenericParser 兜底）。
"""

import contextlib
import datetime as dt
import json
import re
from collections import Counter
from urllib.parse import urlsplit

from crawler.parser.base_parser import BaseParser

# 快讯类型 -> 中文语义（与 spider 侧保持一致，用于 metadata.type_name）
NEWS_TYPE_NAMES = {
    "68000": "招生简章",
    "68001": "政策解读",
    "68002": "本科招生章程",
    "68003": "自主招生",
    "68004": "高水平运动员/艺术团",
    "68005": "艺术类招生",
    "68007": "常见问题",
    "68008": "保送生",
    "68009": "招生计划",
    "68011": "食宿条件",
    "68012": "录取分数线",
    "68014": "自强计划",
    "68016": "招生政策",
    "68017": "院校动态",
    "68019": "单招录取分数线",
    "68022": "招生信息",
}

_DETAIL_SUMMARY_LEN = 300


class GkNewsJsonParser(BaseParser):
    """掌上高考招生快讯 JSON -> ParsedPageContent 字典。"""

    parser_version = "gk-news-v1"

    @staticmethod
    def _extract_school_id(path: str) -> str:
        """从 /www/2.0/school/{id}/news/... 路径提取 school_id。"""
        m = re.search(r"/school/(\d+)/", path)
        return m.group(1) if m else ""

    @staticmethod
    def _strip_tags(html: str) -> str:
        """去除 HTML 标签，返回纯文本（用于描述摘要）。"""
        # 块级标签边界先替换为空格，避免 </p><p> 相邻导致文字粘连
        text = re.sub(r"</(p|div|li|tr|h[1-6])>", " ", html or "")
        text = re.sub(r"<[^>]+>", "", text)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def _parse_update_time(value) -> dt.datetime | None:
        try:
            return dt.datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None

    def _parse_list(self, items: list, url: str) -> dict:
        """快讯列表页 -> 结构化结果。"""
        school_id = self._extract_school_id(urlsplit(url).path)
        types = Counter()
        years = []
        for item in items:
            if isinstance(item, dict):
                types[str(item.get("type"))] += 1
                with contextlib.suppress(TypeError, ValueError):
                    years.append(int(item.get("year") or 0))
        type_names = {t: NEWS_TYPE_NAMES.get(t, t) for t, _ in types.most_common(8)}
        metadata = {
            "school_id": school_id,
            "item_count": len(items),
            "type_distribution": type_names,
            "year_range": [min(years), max(years)] if years else [],
        }
        title = f"院校招生快讯列表(school_id={school_id})"
        return {
            "page_type": "gk_news",
            "confidence": 1.0,
            "title": title,
            "description": f"共 {len(items)} 条招生快讯",
            "content": json.dumps(items, ensure_ascii=False),
            "metadata": metadata,
            "parser_version": self.parser_version,
        }

    def _parse_detail(self, payload: dict) -> dict:
        """快讯详情页 -> 结构化结果（content 为章程/简章 HTML 全文）。"""
        news_id = str(payload.get("id") or "")
        news_type = str(payload.get("type") or "")
        school_id = str(payload.get("school_id") or "")
        year = payload.get("year")
        html_content = payload.get("content") or ""
        plain = self._strip_tags(html_content)
        metadata = {
            "school_id": school_id,
            "news_id": news_id,
            "news_type": news_type,
            "news_type_name": NEWS_TYPE_NAMES.get(news_type, news_type),
            "year": year,
            "is_full": payload.get("is_full"),
            "is_single": payload.get("is_single"),
        }
        return {
            "page_type": "gk_news",
            "confidence": 1.0,
            "title": str(payload.get("title") or "").strip() or "招生快讯详情",
            "description": plain[:_DETAIL_SUMMARY_LEN],
            "content": html_content,
            "publish_time": self._parse_update_time(payload.get("update_time")),
            "metadata": metadata,
            "parser_version": self.parser_version,
        }

    def parse(self, html: str, url: str) -> dict | None:
        """解析 JSON 响应体，返回 ParsedPageContent 兼容字典；失败返回 None。"""
        try:
            data = json.loads(html)
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict) or data.get("code") != "0000":
            return None

        payload = data.get("data")
        if isinstance(payload, list):
            return self._parse_list(payload, url)
        if isinstance(payload, dict) and payload.get("title"):
            return self._parse_detail(payload)
        return None
