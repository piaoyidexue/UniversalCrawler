"""EOL（中国教育在线掌上高考）JSON API 响应解析器。

- 完全离线：仅解析已落库的 JSON 响应体，禁止发起任何网络请求；
- 将 `{"code":"0000","data":{"item":[...],"numFound":N}}` 结构化为
  title/description/content/metadata（uri 语义映射为可读标题）；
- 解析失败返回 None（调用方回退 GenericParser 兜底）。
"""

import json
from urllib.parse import parse_qsl, urlsplit

from crawler.parser.base_parser import BaseParser

# uri -> 可读标题映射（按 apidata/api/gk/ 接口语义）
_URI_TITLES = {
    "apidata/api/gk/school/lists": "院校库列表",
    "apidata/api/gk/score/special": "专业分数线",
    "apidata/api/gk/score/province": "院校分数线",
}

# 兜底：uri 末段转标题（school_detail -> School Detail）
_FALLBACK_TITLE = "EOL 数据接口"


class EolJsonParser(BaseParser):
    """EOL JSON 接口响应 -> ParsedPageContent 字典。"""

    parser_version = "eol-json-v1"

    @staticmethod
    def _extract_uri(url: str) -> str:
        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True):
            if k == "uri":
                return v
        return ""

    @staticmethod
    def _extract_params(url: str) -> dict:
        """提取 uri/page 之外的业务参数（province_id/school_id/year 等）。"""
        result = {}
        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True):
            if k not in ("uri", "page", "size"):
                result[k] = v
        return result

    def parse(self, html: str, url: str) -> dict | None:
        """解析 JSON 响应体，返回 ParsedPageContent 兼容字典；失败返回 None。"""
        try:
            data = json.loads(html)
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict) or data.get("code") != "0000":
            return None

        payload = data.get("data") or {}
        if not isinstance(payload, dict):
            return None
        items = payload.get("item") or []
        num_found = int(payload.get("numFound") or 0)
        item_count = len(items) if isinstance(items, list) else 0

        uri = self._extract_uri(url)
        title = _URI_TITLES.get(uri, _FALLBACK_TITLE)
        params = self._extract_params(url)
        if params:
            title += "(" + ",".join(f"{k}={v}" for k, v in params.items()) + ")"

        # 首条记录的关键字段作为内容摘要（供检索/预览）
        sample = {}
        if item_count:
            first = items[0]
            if isinstance(first, dict):
                sample = {
                    k: first.get(k)
                    for k in ("school_id", "name", "year", "province_name", "min", "max")
                    if first.get(k) not in (None, "")
                }
        metadata = {
            "uri": uri,
            "num_found": num_found,
            "item_count": item_count,
            "sample": sample,
        }

        return {
            "page_type": "eol_json",
            "confidence": 1.0,
            "title": title,
            "description": f"共 {num_found} 条记录，本页 {item_count} 条",
            "content": json.dumps(items, ensure_ascii=False),
            "metadata": metadata,
            "parser_version": self.parser_version,
        }
