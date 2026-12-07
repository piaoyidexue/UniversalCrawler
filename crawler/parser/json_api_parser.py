"""通用 JSON API 解析器：把任意 JSON 接口响应结构化为可检索内容。

分派链路：JsonApiSpider 产 Item 时带 parse_hint=json_api，pg_storage 将其写入
crawl_parse_task.parser_type，离线解析时直接调用本解析器（无需 host 启发式）。

解析规则：
- 顶层 data 为数组 -> 列表页：title 记接口路径，content 存 JSON 原文，
  metadata 记 item_count / sample_keys / first_item_preview（便于盘点字段）；
- 顶层 data 为对象 -> 详情页：title 取常见标题键（title/name），content 存 JSON
  原文，description 为标题或纯文本摘要，metadata 扁平化首层字段（截断）。
"""

import json
import re
from urllib.parse import urlsplit

from crawler.parser.base_parser import BaseParser

# 详情页候选标题键（按优先级）
_TITLE_KEYS = ("title", "name", "school_name", "university_name", "college_name")

# metadata 扁平化限制
_MAX_META_FIELDS = 20
_MAX_META_VALUE_LEN = 200
_PREVIEW_LEN = 500
_DESCRIPTION_LEN = 300


def _strip_tags(text: str) -> str:
    """去除 HTML 标签（详情字段可能为 HTML 片段）。"""
    text = re.sub(r"</(p|div|li|tr|h[1-6])>", " ", text or "")
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


class JsonApiParser(BaseParser):
    """配置无关的通用 JSON API 解析：列表页/详情页按 data 结构区分。"""

    parser_version = "json-api-v1"

    def _parse_list(self, items: list, url: str) -> dict:
        """列表页：JSON 原文 + 条目统计元数据。"""
        sample_keys: list[str] = []
        for item in items[:3]:
            if isinstance(item, dict):
                for key in item:
                    if key not in sample_keys:
                        sample_keys.append(str(key))
        preview = None
        for item in items:
            if isinstance(item, dict):
                preview = json.dumps(item, ensure_ascii=False)[:_PREVIEW_LEN]
                break
        path = urlsplit(url).path or "/"
        return {
            "page_type": "json_api",
            "confidence": 1.0,
            "title": f"JSON API 列表({path})",
            "description": f"共 {len(items)} 条记录",
            "content": json.dumps(items, ensure_ascii=False),
            "metadata": {
                "item_count": len(items),
                "sample_keys": sample_keys[:20],
                "first_item_preview": preview,
            },
            "parser_version": self.parser_version,
        }

    def _parse_detail(self, payload: dict) -> dict:
        """详情页：标题取候选键，content 存 JSON 原文，metadata 扁平化首层字段。"""
        title = None
        for key in _TITLE_KEYS:
            if payload.get(key):
                title = _strip_tags(str(payload[key]))
                break
        if not title and payload.get("content"):
            title = _strip_tags(str(payload["content"]))[:_DESCRIPTION_LEN] or "JSON API 详情"
        if not title:
            title = "JSON API 详情"

        metadata: dict = {}
        for key, value in payload.items():
            if len(metadata) >= _MAX_META_FIELDS:
                break
            if isinstance(value, (dict, list)):
                text = json.dumps(value, ensure_ascii=False)
            else:
                text = str(value)
            metadata[str(key)] = _strip_tags(text)[:_MAX_META_VALUE_LEN]

        description = title
        if payload.get("content"):
            description = _strip_tags(str(payload["content"]))[:_DESCRIPTION_LEN]
        return {
            "page_type": "json_api",
            "confidence": 1.0,
            "title": title[:500],
            "description": description,
            "content": json.dumps(payload, ensure_ascii=False),
            "metadata": metadata,
            "parser_version": self.parser_version,
        }

    def parse(self, html: str, url: str) -> dict | None:
        """解析 JSON 响应体：data 数组 -> 列表页；data 对象 -> 详情页；失败返回 None。"""
        try:
            data = json.loads(html)
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict):
            return None

        payload = data.get("data")
        if isinstance(payload, list):
            return self._parse_list(payload, url)
        if isinstance(payload, dict):
            return self._parse_detail(payload)
        return None
