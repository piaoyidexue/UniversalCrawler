"""GkNewsJsonParser 单元测试：招生快讯列表页与详情页 JSON 结构化。"""

import json

from crawler.parser.gk_news_json_parser import GkNewsJsonParser

LIST_BODY = json.dumps(
    {
        "code": "0000",
        "message": "成功",
        "data": [
            {
                "id": "234502",
                "school_id": "140",
                "type": "68002",
                "title": "清华大学2026年本科招生章程",
                "year": "2026",
                "update_time": "2026-05-29 17:25:32",
            },
            {
                "id": "7",
                "school_id": "140",
                "type": "68014",
                "title": "清华大学2018年自强计划招生简章",
                "year": "2018",
                "update_time": "2018-06-18 11:17:58",
            },
        ],
    }
)

DETAIL_BODY = json.dumps(
    {
        "code": "0000",
        "message": "成功",
        "data": {
            "id": "234502",
            "school_id": "140",
            "type": "68002",
            "title": "清华大学2026年本科招生章程",
            "content": "<p>第一章 总则</p><p>第一条 为了进一步规范招生工作，制定本章程。</p>",
            "year": "2026",
            "update_time": "2026-05-29 17:25:32",
            "is_full": "2",
            "is_single": "6",
        },
    }
)

LIST_URL = "https://static-data.gaokao.cn/www/2.0/school/140/news/list.json?a=www.gaokao.cn"
DETAIL_URL = (
    "https://static-data.gaokao.cn/www/2.0/school/140/news/68002/234502.json?a=www.gaokao.cn"
)


def test_gk_news_parser_list_page():
    parser = GkNewsJsonParser()
    result = parser.parse(LIST_BODY, LIST_URL)
    assert result is not None
    assert result["page_type"] == "gk_news"
    assert result["confidence"] == 1.0
    assert result["title"] == "院校招生快讯列表(school_id=140)"
    assert result["description"] == "共 2 条招生快讯"
    assert result["parser_version"] == "gk-news-v1"
    metadata = result["metadata"]
    assert metadata["school_id"] == "140"
    assert metadata["item_count"] == 2
    assert metadata["type_distribution"]["68002"] == "本科招生章程"
    assert metadata["year_range"] == [2018, 2026]
    items = json.loads(result["content"])
    assert len(items) == 2
    assert items[0]["title"] == "清华大学2026年本科招生章程"


def test_gk_news_parser_detail_page():
    parser = GkNewsJsonParser()
    result = parser.parse(DETAIL_BODY, DETAIL_URL)
    assert result is not None
    assert result["page_type"] == "gk_news"
    assert result["title"] == "清华大学2026年本科招生章程"
    assert result["content"].startswith("<p>第一章 总则</p>")
    assert result["description"] == "第一章 总则 第一条 为了进一步规范招生工作，制定本章程。"
    assert result["publish_time"].isoformat() == "2026-05-29T17:25:32"
    metadata = result["metadata"]
    assert metadata["school_id"] == "140"
    assert metadata["news_id"] == "234502"
    assert metadata["news_type"] == "68002"
    assert metadata["news_type_name"] == "本科招生章程"
    assert metadata["year"] == "2026"


def test_gk_news_parser_invalid_json_returns_none():
    parser = GkNewsJsonParser()
    assert parser.parse("not json", LIST_URL) is None


def test_gk_news_parser_non_ok_code_returns_none():
    parser = GkNewsJsonParser()
    body = json.dumps({"code": "1064", "message": "uri not found"})
    assert parser.parse(body, LIST_URL) is None


def test_gk_news_parser_unexpected_structure_returns_none():
    parser = GkNewsJsonParser()
    body = json.dumps({"code": "0000", "data": {"no_title": 1}})
    assert parser.parse(body, DETAIL_URL) is None


def test_gk_news_parser_score_type_names():
    """68012/68019（录取分数线类）必须有中文类型名，不得回落为数字 id。"""
    parser = GkNewsJsonParser()
    body = json.dumps(
        {
            "code": "0000",
            "data": {
                "id": 1,
                "school_id": 140,
                "type": "68012",
                "title": "2022年录取分数线",
                "content": "<p>正文</p>",
                "year": 2022,
                "update_time": "2022-08-01 10:00:00",
            },
        },
        ensure_ascii=False,
    )
    parsed = parser.parse(body, DETAIL_URL)
    assert parsed["metadata"]["news_type_name"] == "录取分数线"

    body = body.replace("68012", "68019")
    parsed = parser.parse(body, DETAIL_URL)
    assert parsed["metadata"]["news_type_name"] == "单招录取分数线"
