"""JsonApiParser 单元测试：通用 JSON API 解析（列表页 / 详情页）。"""

import json

from crawler.parser.json_api_parser import JsonApiParser

LIST_URL = "https://api.example.com/list.json"


def test_parse_list_page():
    parser = JsonApiParser()
    body = json.dumps({"code": "0000", "data": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]})
    result = parser.parse(body, LIST_URL)

    assert result is not None
    assert result["page_type"] == "json_api"
    assert result["confidence"] == 1.0
    assert "JSON API 列表" in result["title"]
    assert "/list.json" in result["title"]
    assert result["description"] == "共 2 条记录"
    assert result["metadata"]["item_count"] == 2
    assert result["metadata"]["sample_keys"] == ["id", "name"]
    assert result["parser_version"] == "json-api-v1"
    # content 为 JSON 原文
    assert json.loads(result["content"])[0]["id"] == 1


def test_parse_detail_page_title_from_candidate_keys():
    parser = JsonApiParser()
    body = json.dumps(
        {
            "code": "0000",
            "data": {
                "school_id": 42,
                "name": "清华大学",
                "content": "<p>招生章程正文</p>",
            },
        }
    )
    result = parser.parse(body, "https://api.example.com/detail/42.json")

    assert result is not None
    assert result["page_type"] == "json_api"
    assert result["title"] == "清华大学"
    assert result["description"] == "招生章程正文"
    # metadata 扁平化首层字段
    assert result["metadata"]["school_id"] == "42"
    assert result["metadata"]["name"] == "清华大学"


def test_parse_detail_page_falls_back_to_content_summary():
    parser = JsonApiParser()
    body = json.dumps({"code": "0000", "data": {"uuid": "x", "content": "<p>无标题正文内容</p>"}})
    result = parser.parse(body, "https://api.example.com/detail/x.json")

    assert result is not None
    assert result["title"] == "无标题正文内容"


def test_parse_detail_page_without_any_title_key():
    parser = JsonApiParser()
    body = json.dumps({"code": "0000", "data": {"uuid": "x", "count": 3}})
    result = parser.parse(body, "https://api.example.com/detail/x.json")

    assert result is not None
    assert result["title"] == "JSON API 详情"


def test_parse_invalid_json_returns_none():
    parser = JsonApiParser()
    assert parser.parse("<html>oops</html>", LIST_URL) is None
    assert parser.parse("", LIST_URL) is None


def test_parse_non_object_or_missing_data_returns_none():
    parser = JsonApiParser()
    assert parser.parse("[1, 2, 3]", LIST_URL) is None  # 顶层非对象
    assert parser.parse(json.dumps({"code": "0000"}), LIST_URL) is None  # data 缺失
    assert parser.parse(json.dumps({"code": "0000", "data": "text"}), LIST_URL) is None


def test_parse_metadata_truncation():
    """metadata 扁平化字段数上限 20，超长值截断。"""
    parser = JsonApiParser()
    payload = {f"field_{i}": "x" * 500 for i in range(25)}
    body = json.dumps({"code": "0000", "data": payload})
    result = parser.parse(body, "https://api.example.com/detail/x.json")

    assert result is not None
    assert len(result["metadata"]) == 20
    assert len(result["metadata"]["field_0"]) == 200
