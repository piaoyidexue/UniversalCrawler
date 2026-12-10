"""ccgp 公告/列表解析器单元测试：字段提取 + 公告类型判定 + 列表链接。"""

import json

from crawler.parser.ccgp_notice_parser import CcgpListParser, CcgpNoticeParser

NOTICE_HTML = """
<html><head><title>某单位数控车床采购项目中标公告_中国政府采购网</title></head>
<body>
<div class="vF_detail_content">
<h2>某单位数控车床采购项目中标公告</h2>
<p>发布时间：2026-12-01 10:00</p>
<table>
<tr><td>项目名称</td><td>数控车床采购项目</td></tr>
<tr><td>采购人名称</td><td>青岛某制造有限公司</td></tr>
<tr><td>行政区域</td><td>山东省青岛市</td></tr>
<tr><td>中标供应商名称</td><td>沈阳某装备股份有限公司</td></tr>
<tr><td>预算金额</td><td>1,300,000.00 元</td></tr>
<tr><td>中标金额</td><td>120.5 万元</td></tr>
<tr><td>代理机构名称</td><td>某招标代理有限公司</td></tr>
</table>
<p>投标截止时间：2026年11月20日 09时30分</p>
</div>
</body></html>
"""

NOTICE_URL = "http://www.ccgp.gov.cn/cggg/dfgg/zbgg/202612/t20261201_12345.htm"


def test_notice_extracts_core_fields():
    parsed = CcgpNoticeParser().parse(NOTICE_HTML, NOTICE_URL)
    assert parsed is not None
    assert parsed["page_type"] == "ccgp_notice"
    assert parsed["parser_version"] == "ccgp-notice-v1"
    assert parsed["title"] == "某单位数控车床采购项目中标公告"
    meta = parsed["metadata"]
    assert meta["notice_type"] == "中标"
    assert meta["purchaser"] == "青岛某制造有限公司"
    assert meta["supplier"] == "沈阳某装备股份有限公司"
    assert meta["project_name"] == "数控车床采购项目"
    assert meta["region"] == "山东省青岛市"
    assert meta["agency"] == "某招标代理有限公司"
    assert meta["budget_amount"] == "1300000.00"
    assert meta["budget_unit"] == "元"
    assert meta["bid_amount"] == "120.5"
    assert meta["bid_unit"] == "万元"
    assert meta["deadline"] == "2026年11月20日 09时30分"
    assert parsed["publish_time"] == "2026-12-01"


def test_notice_type_classification():
    parser = CcgpNoticeParser()
    body = "<p>正文内容足够长以通过最小长度校验，采购需求如下。</p>"
    cases = (
        (f"<title>某项目公开招标公告</title>{body}", "招标"),
        (f"<title>某项目采购意向公示</title>{body}", "采购"),
        (f"<title>某项目合同公告</title>{body}", "合同"),
    )
    for html, expected in cases:
        parsed = parser.parse(html, NOTICE_URL)
        assert parsed is not None
        assert parsed["metadata"]["notice_type"] == expected


def test_notice_missing_fields_are_none():
    html = (
        "<html><head><title>某单位采购公告</title></head>"
        "<body><p>无结构化字段的公告正文，长度超过三十个字符以通过校验。</p></body></html>"
    )
    parsed = CcgpNoticeParser().parse(html, NOTICE_URL)
    assert parsed is not None
    assert parsed["metadata"]["purchaser"] is None
    assert parsed["metadata"]["budget_amount"] is None


def test_notice_invalid_returns_none():
    parser = CcgpNoticeParser()
    assert parser.parse("", NOTICE_URL) is None
    assert parser.parse("plain text without tags", NOTICE_URL) is None
    assert parser.parse("<html><body>短</body></html>", NOTICE_URL) is None


LIST_HTML = """
<html><body>
<ul class="vT-srch-result">
<li><a href="http://www.ccgp.gov.cn/cggg/dfgg/zbgg/202612/t20261201_1.htm">某项目中标公告</a><span>2026-12-01</span></li>
<li><a href="http://www.ccgp.gov.cn/cggg/dfgg/zbgg/202612/t20261201_2.htm">另一项目采购公告</a></li>
<li><a href="http://www.ccgp.gov.cn/cggg/dfgg/zbgg/202612/t20261201_1.htm">重复链接去重</a></li>
<li><a href="http://www.ccgp.gov.cn/">首页短链接</a></li>
</ul>
</body></html>
"""

LIST_URL = "http://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index=2&kw=数控"


def test_list_extracts_notice_links():
    parsed = CcgpListParser().parse(LIST_HTML, LIST_URL)
    assert parsed is not None
    assert parsed["page_type"] == "ccgp_list"
    assert parsed["parser_version"] == "ccgp-list-v1"
    assert parsed["metadata"]["keyword"] == "数控"
    assert parsed["metadata"]["page_index"] == "2"
    notices = json.loads(parsed["content"])
    # 去重后 2 条（重复链接与短标题被过滤）
    assert len(notices) == 2
    assert notices[0]["title"] == "某项目中标公告"
    assert notices[0]["url"].endswith("t20261201_1.htm")


def test_list_empty_result():
    parsed = CcgpListParser().parse("<html><body>无结果</body></html>", LIST_URL)
    assert parsed is not None
    assert parsed["metadata"]["item_count"] == 0
