"""intel.extraction 规则抽取单元测试（离线，不依赖 DB/网络）。"""

import datetime as dt
import json
from decimal import Decimal

from crawler.intel.extraction import extract_page

SHOW_RECORD = {
    "entname": "辽宁银隆机械制造有限公司",
    "uniscid": "91210100MA0YL664X1",
    "dom": "辽宁省铁岭市高新技术产业开发区万泉路1号218室",
    "opscope": "金属材料锻造，热加工处理，机械加工，汽车租赁.",
    "regcap": 300,
    "regcapcurcn": "人民币元",
    "estdate": "2019-04-18",
    "regstatecn": "存续（在营、开业、在册）",
    "enttypecn": "有限责任公司（自然人独资）",
}
SHOW_URL = "https://data.ggzy.gov.cn/yjcx/index/show?uniscid=91210100MA0YL664X1"


def test_ggzy_show_full_fields():
    result = extract_page(
        "ggzy_json",
        SHOW_RECORD["entname"],
        None,
        json.dumps(SHOW_RECORD, ensure_ascii=False),
        {"endpoint": "show"},
        SHOW_URL,
    )
    assert result is not None
    assert result.content_type == "ggzy_show"
    facts = result.companies[0]
    assert facts.company_name == "辽宁银隆机械制造有限公司"
    assert facts.credit_code == "91210100MA0YL664X1"
    # regcap 万元 -> 元
    assert facts.registered_capital == Decimal("3000000")
    assert facts.establish_date == dt.date(2019, 4, 18)
    assert facts.business_scope.startswith("金属材料锻造")
    assert facts.raw["uniscid"] == "91210100MA0YL664X1"


def test_ggzy_search_record_array():
    records = [
        {"uniscid": "91370283MA94N1GD3E", "entname": "青岛峻诚机械制造科技有限公司"},
        # 旧注册号（15 位）不是 USCC：credit_code 置空，external_id 保留
        {"uniscid": "130183L26976944", "entname": "晋州市宏怡机械制造厂"},
    ]
    result = extract_page(
        "ggzy_json",
        None,
        None,
        json.dumps(records, ensure_ascii=False),
        {"endpoint": "search", "keyword": "机械制造"},
        "https://data.ggzy.gov.cn/yjcx/index/search?keyword=机械制造",
    )
    assert result is not None
    assert len(result.companies) == 2
    assert result.companies[0].credit_code == "91370283MA94N1GD3E"
    assert result.companies[1].credit_code is None
    assert result.companies[1].external_id == "130183L26976944"


def test_ggzy_bid_list_events():
    records = [
        {
            "id": "abc-123",
            "projectName": "某设备采购项目",
            "title": "某设备采购项目成交公示",
            "areaCode": "铁岭市",
            "bidPrice": "342.00",
            "addTime": "2021-12-27",
            "tenderOrgName": "铁岭市自然资源局",
            "bidOrgName": "辽宁银隆机械制造有限公司",
        }
    ]
    result = extract_page(
        "ggzy_json",
        None,
        None,
        json.dumps(records, ensure_ascii=False),
        {"endpoint": "bid_list", "uniscid": "91210100MA0YL664X1"},
        "https://data.ggzy.gov.cn/yjcx/index/bid_list?uniscid=91210100MA0YL664X1",
    )
    assert result is not None
    event = result.events[0]
    assert event.notice_type == "中标"
    assert event.subject_credit_code == "91210100MA0YL664X1"
    # bidPrice 缺省单位按万元惯例
    assert event.bid_amount == Decimal("3420000")
    assert event.purchaser == "铁岭市自然资源局"
    assert event.supplier == "辽宁银隆机械制造有限公司"
    assert event.external_id == "bid:abc-123"
    assert event.occurred_at == dt.datetime(2021, 12, 27, tzinfo=dt.UTC)


def test_ggzy_bid_show_extracts_parties_from_content():
    record = {
        "title": "国有土地使用权出让成交公示",
        "content": "<p>出让人：平度市自然资源局</p><p>受让人：青岛某制造有限公司</p>",
        "addTime": "2021-12-27",
    }
    result = extract_page(
        "ggzy_json",
        None,
        None,
        json.dumps(record, ensure_ascii=False),
        {"endpoint": "bid_show"},
        "https://data.ggzy.gov.cn/yjcx/index/bid_show?id=xyz-9",
    )
    assert result is not None
    event = result.events[0]
    assert event.purchaser == "平度市自然资源局"
    assert event.supplier == "青岛某制造有限公司"
    assert event.external_id == "bid:xyz-9"
    assert "<p>" not in (event.snippet or "")


def test_ggzy_no_data_returns_none():
    result = extract_page(
        "ggzy_json",
        "ggzy 数据服务(无数据)",
        None,
        '{"code":200,"result":null}',
        {"endpoint": "show", "no_data": True},
        SHOW_URL,
    )
    assert result is None


def test_legacy_json_api_envelope_unwrap():
    envelope = {"code": 200, "result": SHOW_RECORD}
    result = extract_page(
        "json_api",
        None,
        None,
        json.dumps(envelope, ensure_ascii=False),
        {},
        SHOW_URL,
    )
    assert result is not None
    assert result.companies[0].company_name == SHOW_RECORD["entname"]


def test_ccgp_notice_extraction():
    metadata = {
        "notice_type": "招标",
        "purchaser": "某市人民医院",
        "supplier": None,
        "project_name": "医疗设备采购项目",
        "region": "山东省",
        "budget_amount": "150.5",
        "budget_unit": "万元",
        "bid_amount": None,
        "bid_unit": None,
        "deadline": "2026年12月20日",
    }
    result = extract_page(
        "ccgp_notice",
        "某市人民医院医疗设备采购公开招标公告",
        None,
        "正文",
        metadata,
        "http://www.ccgp.gov.cn/cggg/dfgg/gkzb/202612/t1.htm",
        publish_time="2026-12-01",
    )
    assert result is not None
    assert result.source_code == "ccgp"
    assert len(result.companies) == 1
    assert result.companies[0].company_name == "某市人民医院"
    event = result.events[0]
    assert event.budget_amount == Decimal("1505000")
    assert event.deadline == "2026年12月20日"
    assert event.occurred_at == dt.datetime(2026, 12, 1, tzinfo=dt.UTC)


def test_ccgp_placeholder_purchaser_rejected():
    metadata = {"notice_type": "采购", "purchaser": "详见公告正文", "supplier": None}
    result = extract_page(
        "ccgp_notice", "标题", None, "正文", metadata, "http://www.ccgp.gov.cn/x.htm"
    )
    assert result is not None
    assert result.companies == []
    assert result.events[0].purchaser is None


def test_company_site_extraction():
    content = json.dumps(
        {"text": "辽宁银隆机械制造有限公司主营机械加工。", "page_category": "product"},
        ensure_ascii=False,
    )
    metadata = {
        "page_category": "product",
        "products": ["数控车床", "加工中心"],
        "contact": {"phones": ["024-12345678"], "emails": []},
    }
    result = extract_page(
        "company_site",
        "产品中心 - 辽宁银隆机械制造有限公司",
        "机械加工企业",
        content,
        metadata,
        "https://www.example.com/product/",
    )
    assert result is not None
    site = result.site
    assert site.page_category == "product"
    assert site.products == ["数控车床", "加工中心"]
    assert site.company_name_hint == "辽宁银隆机械制造有限公司"


def test_ccgp_list_returns_none():
    assert (
        extract_page("ccgp_list", None, None, "[]", {}, "http://search.ccgp.gov.cn/bxsearch")
        is None
    )
