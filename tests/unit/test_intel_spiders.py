"""情报采集 Spider 单元测试：Spider 选择 / parse_hint 透传 / ccgp 搜索与限流。"""

import json
import time

from crawler.cli import _select_spider_class
from crawler.intel.constants import is_intel_page
from crawler.spiders.ccgp_spider import CcgpSpider
from crawler.spiders.eol_api_spider import EolApiSpider
from crawler.spiders.general_spider import GeneralSpider
from crawler.spiders.ggzy_spider import GgzySpider
from crawler.spiders.gk_news_spider import GkNewsSpider
from crawler.spiders.json_api_spider import JsonApiSpider
from scrapy.http import Request, TextResponse

GGZY_SEARCH_URL = "https://data.ggzy.gov.cn/yjcx/index/search?keyword=制造&pageNo=1&pageSize=20"
GGZY_CFG = {
    "pagination": "page_param",
    "page_param": "pageNo",
    "page_size_param": "pageSize",
    "page_size": 20,
    "list_path": "result.records",
    "total_path": "result.total",
    "ok_code": "200",
    "detail_url_template": "https://data.ggzy.gov.cn/yjcx/index/show?uniscid={uniscid}",
}
CCGP_SEARCH_URL = "http://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index=1&kw=数控"


def _response(
    url: str, body: bytes, depth: int = 0, content_type: str = "application/json"
) -> TextResponse:
    request = Request(url=url)
    request.meta["task_id"] = 1
    request.meta["origin_url"] = url
    request.meta["depth"] = depth
    request.meta["start_time"] = time.monotonic()
    resp = TextResponse(url=url, body=body, request=request, encoding="utf-8")
    resp.headers["Content-Type"] = content_type
    return resp


# ---- Spider 选择 ----


def test_select_ggzy_spider_with_json_config():
    assert _select_spider_class([GGZY_SEARCH_URL], GGZY_CFG) is GgzySpider


def test_select_json_api_spider_for_other_hosts():
    assert (
        _select_spider_class(["https://api.example.com/list.json"], {"pagination": "none"})
        is JsonApiSpider
    )


def test_select_ccgp_spider_by_domain():
    assert _select_spider_class([CCGP_SEARCH_URL]) is CcgpSpider
    assert (
        _select_spider_class(["http://www.ccgp.gov.cn/cggg/dfgg/zbgg/202612/t1.htm"]) is CcgpSpider
    )


def test_select_existing_spiders_unchanged():
    assert _select_spider_class(["https://api.eol.cn/gkcx/api/?uri=x"]) is EolApiSpider
    assert (
        _select_spider_class(["https://static-data.gaokao.cn/www/2.0/news/list.json"])
        is GkNewsSpider
    )
    assert _select_spider_class(["https://example.com/"]) is GeneralSpider


# ---- GgzySpider：parse_hint 覆盖 ----


def test_ggzy_spider_item_parse_hint_and_detail_requests():
    spider = GgzySpider(
        task_id=1,
        seed_urls=[GGZY_SEARCH_URL],
        allowed_domains=["data.ggzy.gov.cn"],
        max_depth=1,
        render_mode="http",
        json_api_config=GGZY_CFG,
    )
    body = json.dumps(
        {
            "code": 200,
            "result": {
                "records": [{"uniscid": "91370283MA94N1GD3E", "entname": "某公司"}],
                "total": 45,
                "current": 1,
                "pages": 3,
            },
        }
    ).encode()
    results = list(spider.parse(_response(GGZY_SEARCH_URL, body)))
    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]

    assert len(items) == 1
    assert items[0]["parse_hint"] == "ggzy_json"
    # 翻页（45/20=3 页）+ 注册详情扩散
    assert len(requests) == 2
    assert any("pageNo=2" in r.url for r in requests)
    detail = next(r for r in requests if "/yjcx/index/show" in r.url)
    assert "uniscid=91370283MA94N1GD3E" in detail.url


# ---- GeneralSpider：任务级 parse_hint 透传 ----


def test_general_spider_task_level_parse_hint():
    spider = GeneralSpider(
        task_id=1,
        seed_urls=["https://example.com/"],
        allowed_domains=["example.com"],
        max_depth=0,
        render_mode="http",
        parse_hint="company_site",
    )
    resp = _response(
        "https://example.com/",
        "<html><body>官网首页</body></html>".encode(),
        content_type="text/html",
    )
    items = list(spider.parse(resp))
    assert len(items) == 1
    assert items[0]["parse_hint"] == "company_site"


def test_general_spider_request_meta_hint_overrides_task():
    spider = GeneralSpider(
        task_id=1,
        seed_urls=["https://example.com/"],
        allowed_domains=["example.com"],
        max_depth=0,
        render_mode="http",
        parse_hint="company_site",
    )
    resp = _response(
        "https://example.com/news",
        "<html><body>新闻</body></html>".encode(),
        content_type="text/html",
    )
    resp.meta["parse_hint"] = "article"
    items = list(spider.parse(resp))
    assert items[0]["parse_hint"] == "article"


def test_general_spider_auto_hint_not_written():
    spider = GeneralSpider(
        task_id=1,
        seed_urls=["https://example.com/"],
        allowed_domains=["example.com"],
        max_depth=0,
        render_mode="http",
    )
    resp = _response(
        "https://example.com/",
        "<html><body>页面</body></html>".encode(),
        content_type="text/html",
    )
    items = list(spider.parse(resp))
    assert "parse_hint" not in items[0]


# ---- CcgpSpider：搜索翻页 / 详情扩散 / 限流 ----

CCGP_LIST_HTML = """<html><head><title>搜索</title></head><body>
<ul class="vT-srch-result">
<li><a href="http://www.ccgp.gov.cn/cggg/dfgg/zbgg/202612/t1.htm">某项目中标公告</a></li>
</ul></body></html>""".encode()


def _ccgp_spider() -> CcgpSpider:
    return CcgpSpider(
        task_id=1,
        seed_urls=[CCGP_SEARCH_URL],
        allowed_domains=["search.ccgp.gov.cn", "www.ccgp.gov.cn"],
        max_depth=1,
        render_mode="http",
    )


def test_ccgp_search_yields_list_item_detail_and_next_page():
    spider = _ccgp_spider()
    resp = _response(CCGP_SEARCH_URL, CCGP_LIST_HTML, content_type="text/html")
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]

    assert len(items) == 1
    assert items[0]["parse_hint"] == "ccgp_list"
    assert len(requests) == 2
    detail = next(r for r in requests if "www.ccgp.gov.cn" in r.url)
    assert detail.meta["parse_hint"] == "ccgp_notice"
    assert detail.meta["depth"] == 1
    next_page = next(r for r in requests if "search.ccgp.gov.cn" in r.url)
    assert "page_index=2" in next_page.url
    assert "kw=" in next_page.url  # 业务参数保留


def test_ccgp_rate_limit_yields_failure_item():
    spider = _ccgp_spider()
    body = "<html><head><title>频繁访问</title></head><body>您的访问过于频繁</body></html>".encode()
    resp = _response(CCGP_SEARCH_URL, body, content_type="text/html")
    results = list(spider.parse(resp))
    assert len(results) == 1
    assert "rate limited" in results[0]["last_error"]


def test_ccgp_empty_search_stops_pagination():
    spider = _ccgp_spider()
    body = (
        b"<html><head><title>search</title></head>"
        b"<body><ul class='vT-srch-result'></ul></body></html>"
    )
    resp = _response(CCGP_SEARCH_URL, body, content_type="text/html")
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1  # 空列表页仍落库
    assert not requests  # 不翻页不扩散


def test_ccgp_notice_detail_no_link_spread():
    spider = _ccgp_spider()
    url = "http://www.ccgp.gov.cn/cggg/dfgg/zbgg/202612/t1.htm"
    body = b'<html><body><a href="http://www.ccgp.gov.cn/other.htm">x</a></body></html>'
    resp = _response(url, body, depth=1, content_type="text/html")
    resp.meta["parse_hint"] = "ccgp_notice"
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert items[0]["parse_hint"] == "ccgp_notice"
    assert items[0]["discovered_links"] == []
    assert not requests


# ---- intel 入队判定 ----


def test_is_intel_page():
    assert is_intel_page("ggzy_json", "https://data.ggzy.gov.cn/yjcx/index/search")
    assert is_intel_page("ccgp_notice", "http://www.ccgp.gov.cn/cggg/t1.htm")
    assert is_intel_page("company_site", "https://example.com/")
    # 兼容历史 json_api 任务：仅 ggzy 主机入队
    assert is_intel_page("json_api", "https://data.ggzy.gov.cn/yjcx/index/search")
    assert not is_intel_page("json_api", "https://api.eol.cn/gkcx/api/")
    assert not is_intel_page("article", "https://example.com/news")
    assert not is_intel_page("json_api", None)
