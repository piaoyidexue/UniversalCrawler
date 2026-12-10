"""ggzy 全国公共资源交易平台数据服务 JSON 解析器（离线）。

来源：data.ggzy.gov.cn 门户为 Vue SPA 壳，数据来自 /yjcx/* 后端 JSON 接口
（2026-12 实测无签名可直采，见 scripts/probe_intel_sources.py）。响应信封为
`{"code": 200, "result": ...}`（区别于通用 JsonApiParser 的顶层 data 键），
按 URL path 分支处理：

- /yjcx/index/search            企业搜索列表（result.records，total 截断 1 万）；
- /yjcx/index/show              企业注册详情（result 对象：经营范围/注册资本等）；
- /yjcx/index/bid_list          企业交易项目列表（result.data.records）；
- /yjcx/index/bid_show          交易公告详情（result.content 为公告 HTML 全文）；
- /yjcx/index/searchDateTypeCount 信用统计（result 为类型计数字典）。

合规：不采集法定代表人姓名 —— search 条目与 show 详情中的 `name` 字段
（法定代表人）在入库前剥离；仅保留企业主体与业务字段。
"""

import datetime as dt
import json
import re
from urllib.parse import parse_qsl, urlsplit

from crawler.parser.base_parser import BaseParser

# metadata 扁平化限制（与 JsonApiParser 一致）
_MAX_META_FIELDS = 20
_MAX_META_VALUE_LEN = 200
_DESCRIPTION_LEN = 300

# epoch 秒时间戳字段（转换为 ISO 日期字符串便于画像使用）
_EPOCH_DATE_KEYS = ("estdate", "apprdate", "createTime")


def _strip_tags(text: str) -> str:
    """去除 HTML 标签（公告 content 字段为 HTML 片段）。"""
    text = re.sub(r"</(p|div|li|tr|h[1-6])>", " ", text or "")
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _epoch_to_date(value) -> str | None:
    """epoch 秒（可能为浮点）-> ISO 日期字符串；非法值返回 None。"""
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    try:
        return dt.datetime.fromtimestamp(ts, dt.UTC).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _sanitize_record(record: dict) -> dict:
    """剥离个人字段（法定代表人 name）并转换 epoch 日期字段。"""
    cleaned = {k: v for k, v in record.items() if k != "name"}
    for key in _EPOCH_DATE_KEYS:
        if key in cleaned:
            converted = _epoch_to_date(cleaned[key])
            if converted:
                cleaned[key] = converted
    return cleaned


def _flatten_meta(payload: dict) -> dict:
    """扁平化首层字段（截断），跳过 dict/list 深层结构。"""
    metadata: dict = {}
    for key, value in payload.items():
        if len(metadata) >= _MAX_META_FIELDS:
            break
        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
        else:
            text = str(value)
        metadata[str(key)] = _strip_tags(text)[:_MAX_META_VALUE_LEN]
    return metadata


class GgzyJsonParser(BaseParser):
    """ggzy 数据服务解析：result 信封 + URL path 分支。"""

    parser_version = "ggzy-json-v1"

    def _parse_search(self, result: dict, url: str) -> dict | None:
        """企业搜索列表：records 数组 + 分页统计元数据。"""
        records = result.get("records")
        if not isinstance(records, list):
            return None
        cleaned = [_sanitize_record(r) for r in records if isinstance(r, dict)]
        keyword = dict(parse_qsl(urlsplit(url).query)).get("keyword", "")
        sample_keys: list[str] = []
        for record in cleaned[:3]:
            for key in record:
                if key not in sample_keys:
                    sample_keys.append(str(key))
        return {
            "page_type": "ggzy_json",
            "confidence": 1.0,
            "title": f"ggzy 企业搜索({keyword or '全部'})",
            "description": f"本页 {len(cleaned)} 家企业，总计 {result.get('total', 0)} 条",
            "content": json.dumps(cleaned, ensure_ascii=False),
            "metadata": {
                "endpoint": "search",
                "keyword": keyword,
                "item_count": len(cleaned),
                "total": result.get("total"),
                "current": result.get("current"),
                "pages": result.get("pages"),
                "sample_keys": sample_keys[:20],
            },
            "parser_version": self.parser_version,
        }

    def _parse_show(self, result: dict) -> dict | None:
        """企业注册详情：entname 为标题，注册字段扁平化入 metadata。"""
        cleaned = _sanitize_record(result)
        entname = cleaned.get("entname")
        if not entname:
            return None
        description = " / ".join(
            str(cleaned[k]) for k in ("regstatecn", "enttypecn") if cleaned.get(k)
        )
        return {
            "page_type": "ggzy_json",
            "confidence": 1.0,
            "title": str(entname)[:500],
            "description": description or None,
            "content": json.dumps(cleaned, ensure_ascii=False),
            "metadata": {"endpoint": "show", **_flatten_meta(cleaned)},
            "parser_version": self.parser_version,
        }

    def _parse_bid_list(self, result: dict, url: str) -> dict | None:
        """企业交易项目列表：result.data.records 数组。"""
        data = result.get("data")
        if not isinstance(data, dict):
            return None
        records = data.get("records")
        if not isinstance(records, list):
            return None
        cleaned = [_sanitize_record(r) for r in records if isinstance(r, dict)]
        uniscid = dict(parse_qsl(urlsplit(url).query)).get("uniscid", "")
        return {
            "page_type": "ggzy_json",
            "confidence": 1.0,
            "title": f"ggzy 交易项目({uniscid})",
            "description": f"本页 {len(cleaned)} 个项目，总计 {data.get('total', 0)} 条",
            "content": json.dumps(cleaned, ensure_ascii=False),
            "metadata": {
                "endpoint": "bid_list",
                "uniscid": uniscid,
                "item_count": len(cleaned),
                "total": data.get("total"),
            },
            "parser_version": self.parser_version,
        }

    def _parse_bid_show(self, result: dict) -> dict | None:
        """交易公告详情：content 为公告 HTML 全文，去标签后作摘要。"""
        cleaned = _sanitize_record(result)
        title = _strip_tags(str(cleaned.get("title") or "")) or "ggzy 交易公告"
        content_html = str(cleaned.get("content") or "")
        description = _strip_tags(content_html)[:_DESCRIPTION_LEN] or None
        return {
            "page_type": "ggzy_json",
            "confidence": 1.0,
            "title": title[:500],
            "description": description,
            "content": json.dumps(cleaned, ensure_ascii=False),
            "metadata": {"endpoint": "bid_show", **_flatten_meta(cleaned)},
            "parser_version": self.parser_version,
        }

    def _parse_credit_count(self, result) -> dict | None:
        """信用统计：result 为类型计数字典（如 {"行政管理": 3, "信用承诺": 2}）。"""
        if not isinstance(result, dict):
            return None
        return {
            "page_type": "ggzy_json",
            "confidence": 1.0,
            "title": "ggzy 信用统计",
            "description": "、".join(f"{k} {v} 条" for k, v in result.items())[:_DESCRIPTION_LEN]
            or None,
            "content": json.dumps(result, ensure_ascii=False),
            "metadata": {"endpoint": "searchDateTypeCount", **_flatten_meta(result)},
            "parser_version": self.parser_version,
        }

    def parse(self, html: str, url: str) -> dict | None:
        """解析 ggzy JSON 响应：code=200 信封 + URL path 分支；失败返回 None。"""
        try:
            data = json.loads(html)
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict) or str(data.get("code", "")) != "200":
            return None
        result = data.get("result")
        path = urlsplit(url).path.rstrip("/")
        if result is None:
            # 无数据响应（如旧注册号企业无注册详情，result=null）：
            # 产合法 no_data 结构，避免降级 GenericParser 丢失来源语义
            return {
                "page_type": "ggzy_json",
                "confidence": 1.0,
                "title": "ggzy 数据服务(无数据)",
                "description": None,
                "content": json.dumps(data, ensure_ascii=False),
                "metadata": {
                    "endpoint": path.rsplit("/", 1)[-1],
                    "no_data": True,
                },
                "parser_version": self.parser_version,
            }

        if path.endswith("/yjcx/index/search"):
            return self._parse_search(result, url) if isinstance(result, dict) else None
        if path.endswith("/yjcx/index/show"):
            return self._parse_show(result) if isinstance(result, dict) else None
        if path.endswith("/yjcx/index/bid_list"):
            return self._parse_bid_list(result, url) if isinstance(result, dict) else None
        if path.endswith("/yjcx/index/bid_show"):
            return self._parse_bid_show(result) if isinstance(result, dict) else None
        if path.endswith("/yjcx/index/searchDateTypeCount"):
            return self._parse_credit_count(result)
        return None
