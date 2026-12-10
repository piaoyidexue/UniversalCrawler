"""intel.profile 单元测试：地区解析/行业映射/状态规范化/质量分。"""

from decimal import Decimal
from types import SimpleNamespace

from crawler.intel.profile import (
    enrich_company,
    infer_industry,
    normalize_business_status,
    parse_region,
    quality_score,
)


def test_parse_region_full_address():
    province, city, district = parse_region("辽宁省铁岭市银州区工人街1号")
    assert province == "辽宁省"
    assert city == "铁岭市"
    assert district == "银州区"


def test_parse_region_skips_development_zone():
    province, city, district = parse_region("辽宁省铁岭市高新技术产业开发区万泉路1号218室")
    assert province == "辽宁省"
    assert city == "铁岭市"
    # 开发区非标准行政区划，不臆造区县
    assert district is None


def test_parse_region_municipality():
    assert parse_region("北京市朝阳区望京街道")[0] == "北京市"
    assert parse_region("上海市浦东新区张江镇")[0] == "上海市"
    assert parse_region("重庆市渝北区")[0] == "重庆市"


def test_parse_region_autonomous_region():
    assert parse_region("广西壮族自治区南宁市青秀区")[0] == "广西壮族自治区"
    assert parse_region("内蒙古自治区呼和浩特市")[0] == "内蒙古自治区"
    assert parse_region("新疆维吾尔自治区乌鲁木齐市")[0] == "新疆维吾尔自治区"


def test_parse_region_city_only():
    province, city, district = parse_region("襄阳市高新区佳海工业园A35幢5号")
    assert province is None
    assert city == "襄阳市"
    assert district is None


def test_parse_region_empty():
    assert parse_region(None) == (None, None, None)
    assert parse_region("") == (None, None, None)
    assert parse_region("660800") == (None, None, None)


def test_infer_industry_manufacturing():
    assert infer_industry(["机械制造，机械加工"])[0] == "C34"
    assert infer_industry(["汽车零部件的生产、销售"])[0] == "C36"
    assert infer_industry(["仪器仪表研发"])[0] == "C40"


def test_infer_industry_software():
    assert infer_industry(["工业软件开发与信息系统集成"])[0] == "I65"


def test_infer_industry_none():
    assert infer_industry([None, ""]) is None
    assert infer_industry(["日用百货零售"]) is None


def test_normalize_business_status():
    assert normalize_business_status("存续（在营、开业、在册）") == "存续"
    assert normalize_business_status("注销") == "注销"
    assert normalize_business_status("吊销，未注销") == "吊销"
    assert normalize_business_status(None) is None


def test_quality_score_and_enrich():
    company = SimpleNamespace(
        credit_code="91210100MA0YL664X1",
        company_name="辽宁银隆机械制造有限公司",
        company_type=None,
        industry_code=None,
        industry_name=None,
        province=None,
        city=None,
        district=None,
        registered_address="辽宁省铁岭市银州区工人街1号",
        registered_capital=Decimal("3000000"),
        establish_date=None,
        business_status="存续（在营、开业、在册）",
        business_scope="金属材料锻造，热加工处理，机械加工",
        official_website=None,
        data_quality_score=None,
    )
    enrich_company(company)
    assert company.industry_code == "C34"
    assert company.province == "辽宁省"
    assert company.city == "铁岭市"
    assert company.business_status == "存续"
    # 12 个质量字段中 9 个非空（含富集后的行业/省/市）
    assert company.data_quality_score == Decimal(900) / Decimal(12)
    assert quality_score(company) == company.data_quality_score
