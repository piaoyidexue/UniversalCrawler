"""GgzyJsonParser 单元测试：result 信封 + URL path 分支 + 合规剥离。"""

import json

from crawler.parser.ggzy_json_parser import GgzyJsonParser

BASE = "https://data.ggzy.gov.cn"


def _body(result) -> str:
    return json.dumps({"code": 200, "result": result}, ensure_ascii=False)


def test_parse_search_list():
    parser = GgzyJsonParser()
    result = {
        "records": [
            {
                "uniscid": "91370283MA94N1GD3E",
                "entname": "青岛峻诚机械制造科技有限公司",
                "name": "张晓鹏",  # 法定代表人：必须剥离
                "estdate": 1628697600.0,
                "bidCount": 1,
            }
        ],
        "total": 10768,
        "size": 5,
        "current": 1,
        "pages": 2154,
    }
    parsed = parser.parse(_body(result), f"{BASE}/yjcx/index/search?keyword=制造&pageNo=1")

    assert parsed is not None
    assert parsed["page_type"] == "ggzy_json"
    assert parsed["parser_version"] == "ggzy-json-v1"
    assert parsed["metadata"]["endpoint"] == "search"
    assert parsed["metadata"]["keyword"] == "制造"
    assert parsed["metadata"]["total"] == 10768
    assert parsed["metadata"]["item_count"] == 1
    records = json.loads(parsed["content"])
    assert records[0]["uniscid"] == "91370283MA94N1GD3E"
    assert "name" not in records[0]  # 合规：法定代表人姓名不入库
    assert records[0]["estdate"] == "2021-08-11"  # epoch -> ISO 日期


def test_parse_show_detail():
    parser = GgzyJsonParser()
    result = {
        "uniscid": "91370283MA94N1GD3E",
        "entname": "青岛峻诚机械制造科技有限公司",
        "name": "张晓鹏",
        "regcap": "7000万",
        "enttypecn": "有限责任公司",
        "regstatecn": "在营（开业）企业",
        "opscope": "机械制造；数控设备加工",
        "estdate": 1628697600.0,
    }
    parsed = parser.parse(_body(result), f"{BASE}/yjcx/index/show?uniscid=91370283MA94N1GD3E")

    assert parsed is not None
    assert parsed["title"] == "青岛峻诚机械制造科技有限公司"
    assert "在营（开业）企业" in parsed["description"]
    assert parsed["metadata"]["endpoint"] == "show"
    assert parsed["metadata"]["regcap"] == "7000万"
    assert "name" not in json.loads(parsed["content"])


def test_parse_bid_list():
    parser = GgzyJsonParser()
    result = {
        "data": {
            "records": [
                {
                    "id": 123,
                    "projectName": "数控车床采购项目",
                    "bidPrice": 120.5,
                    "budgetPrice": 130,
                    "tenderOrgName": "某制造企业",
                    "areaCode": "370200",
                    "createTime": 1733011200.0,
                    "tos": "02",
                }
            ],
            "total": 1,
        }
    }
    parsed = parser.parse(
        _body(result), f"{BASE}/yjcx/index/bid_list?uniscid=91370283MA94N1GD3E&tos=&pageNo=1"
    )

    assert parsed is not None
    assert parsed["metadata"]["endpoint"] == "bid_list"
    assert parsed["metadata"]["uniscid"] == "91370283MA94N1GD3E"
    records = json.loads(parsed["content"])
    assert records[0]["projectName"] == "数控车床采购项目"
    assert records[0]["createTime"] == "2024-12-01"


def test_parse_bid_show_html_content():
    parser = GgzyJsonParser()
    result = {
        "id": 123,
        "title": "数控车床采购项目中标公告",
        "content": "<p>中标供应商：某装备公司</p><p>中标金额：120万元</p>",
    }
    parsed = parser.parse(_body(result), f"{BASE}/yjcx/index/bid_show?id=123")

    assert parsed is not None
    assert parsed["title"] == "数控车床采购项目中标公告"
    assert parsed["metadata"]["endpoint"] == "bid_show"
    assert "中标供应商：某装备公司" in parsed["description"]
    assert "<p>" not in parsed["description"]
    # content 保留 JSON 原文（含 HTML 全文，供离线重处理）
    assert json.loads(parsed["content"])["content"].startswith("<p>")


def test_parse_credit_count():
    parser = GgzyJsonParser()
    parsed = parser.parse(
        _body({"行政管理": 3, "信用承诺": 2}),
        f"{BASE}/yjcx/index/searchDateTypeCount?keyword=91370283MA94N1GD3E",
    )
    assert parsed is not None
    assert parsed["metadata"]["endpoint"] == "searchDateTypeCount"
    assert parsed["metadata"]["行政管理"] == "3"


def test_parse_invalid_returns_none():
    parser = GgzyJsonParser()
    url = f"{BASE}/yjcx/index/search?keyword=x"
    assert parser.parse("<html>spa shell</html>", url) is None
    assert parser.parse("", url) is None
    assert parser.parse(json.dumps({"code": 500, "result": {}}), url) is None
    assert parser.parse(_body({"records": []}), f"{BASE}/yjcx/index/unknown") is None
    # code=200 但 result 缺失：同 null 处理，产 no_data 结构
    parsed = parser.parse(json.dumps({"code": 200}), url)
    assert parsed is not None
    assert parsed["metadata"]["no_data"] is True


def test_parse_search_empty_records_still_valid():
    """空列表页：翻页终止信号由 Spider 处理，解析器仍产合法结构。"""
    parser = GgzyJsonParser()
    parsed = parser.parse(
        _body({"records": [], "total": 0, "current": 99, "pages": 0}),
        f"{BASE}/yjcx/index/search?keyword=x&pageNo=99",
    )
    assert parsed is not None
    assert parsed["metadata"]["item_count"] == 0


def test_parse_null_result_yields_no_data_page():
    """result=null（旧注册号企业无详情）：产 no_data 结构而非降级兜底。"""
    parser = GgzyJsonParser()
    body = json.dumps({"success": True, "code": 200, "result": None})
    parsed = parser.parse(body, f"{BASE}/yjcx/index/show?uniscid=130124583610600")
    assert parsed is not None
    assert parsed["page_type"] == "ggzy_json"
    assert parsed["metadata"]["no_data"] is True
    assert parsed["metadata"]["endpoint"] == "show"


def test_generic_fallback_survives_json_body():
    """回归：专用 JSON 解析失败降级 GenericParser 不得抛异常（parsel json 选择器坑）。"""
    from crawler.parser.generic_parser import GenericParser

    parsed = GenericParser().parse('{"code": 500, "result": null}', f"{BASE}/yjcx/index/show")
    assert parsed["page_type"] == "generic"
