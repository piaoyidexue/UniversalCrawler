"""EolJsonParser 单元测试：JSON 接口响应结构化。"""

import json

from crawler.models.schemas import ParsedPageContent
from crawler.parser.eol_json_parser import EolJsonParser

URL = "https://api.eol.cn/gkcx/api/?page=1&size=20&uri=apidata/api/gk/school/lists&province_id=11"


def _payload(num_found: int = 45, item_count: int = 2):
    items = [
        {"school_id": 140, "name": "清华大学", "province_name": "北京"},
        {"school_id": 141, "name": "北京大学", "province_name": "北京"},
    ][:item_count]
    return json.dumps(
        {"code": "0000", "message": "成功", "data": {"item": items, "numFound": num_found}}
    )


def test_eol_json_parser_school_lists():
    parser = EolJsonParser()
    result = parser.parse(_payload(), URL)
    assert result is not None
    assert result["page_type"] == "eol_json"
    assert result["title"] == "院校库列表(province_id=11)"
    assert result["description"] == "共 45 条记录，本页 2 条"
    assert "清华大学" in result["content"]
    assert result["metadata"]["num_found"] == 45
    assert result["metadata"]["item_count"] == 2
    assert result["metadata"]["uri"] == "apidata/api/gk/school/lists"
    assert result["parser_version"] == "eol-json-v1"
    ParsedPageContent(**result)  # Pydantic 校验通过


def test_eol_json_parser_unknown_uri_fallback_title():
    parser = EolJsonParser()
    url = "https://api.eol.cn/gkcx/api/?uri=apidata/api/gk/other"
    result = parser.parse(_payload(num_found=1, item_count=1), url)
    assert result is not None
    assert result["title"] == "EOL 数据接口"


def test_eol_json_parser_invalid_json_returns_none():
    parser = EolJsonParser()
    assert parser.parse("not json at all", URL) is None
    assert parser.parse("", URL) is None


def test_eol_json_parser_non_ok_code_returns_none():
    parser = EolJsonParser()
    body = json.dumps({"code": "1064", "message": "接口请求版本不存在", "data": ""})
    assert parser.parse(body, URL) is None


def test_eol_json_parser_sample_fields():
    parser = EolJsonParser()
    result = parser.parse(_payload(), URL)
    assert result["metadata"]["sample"] == {
        "school_id": 140,
        "name": "清华大学",
        "province_name": "北京",
    }
