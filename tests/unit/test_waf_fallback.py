"""WAF 反爬失败可见性单元测试：403/412 浏览器降级、非 2xx 放行与失败 Item 产出。

背景：gaokao.chsi.com.cn 等站点对非浏览器 UA 返回 412，此前被 HttpErrorMiddleware
静默忽略，任务"completed"但 0 抓取、0 失败、无任何错误记录。
"""

import scrapy
from crawler.middlewares.dynamic_render import DynamicRenderMiddleware
from crawler.spiders.general_spider import GeneralSpider
from twisted.python.failure import Failure

SEED = "https://site.test/"

# 足够长的真实页面正文，避免触发 SPA 空壳判定
LONG_BODY = b"<html><body>" + b"<p>real content " * 200 + b"</p></body></html>"


def _response(status, url=SEED, body=b"<html><body>blocked</body></html>", meta=None):
    request = scrapy.Request(url=url, meta=meta or {})
    return request, scrapy.http.TextResponse(
        url=url, status=status, request=request, body=body, encoding="utf-8"
    )


def _spider() -> GeneralSpider:
    return GeneralSpider(task_id=7, seed_urls=[SEED], allowed_domains=["site.test"])


# ---- DynamicRenderMiddleware ----


def test_waf_412_auto_mode_downgrades_to_playwright():
    request, response = _response(412, meta={"render_mode": "auto"})
    result = DynamicRenderMiddleware().process_response(request, response)
    assert isinstance(result, scrapy.Request)
    assert result.meta["playwright"] is True
    assert result.meta["_pw_retried"] is True
    assert result.dont_filter is True


def test_waf_403_auto_mode_downgrades_to_playwright():
    request, response = _response(403, meta={"render_mode": "auto"})
    result = DynamicRenderMiddleware().process_response(request, response)
    assert isinstance(result, scrapy.Request)
    assert result.meta["playwright"] is True


def test_robots_txt_waf_not_downgraded():
    request, response = _response(
        412, url="https://site.test/robots.txt", meta={"render_mode": "auto"}
    )
    result = DynamicRenderMiddleware().process_response(request, response)
    assert result is response
    assert request.meta.get("handle_httpstatus_all") is True


def test_retried_waf_passes_through_to_spider():
    request, response = _response(412, meta={"render_mode": "auto", "_pw_retried": True})
    result = DynamicRenderMiddleware().process_response(request, response)
    assert result is response
    assert request.meta.get("handle_httpstatus_all") is True


def test_http_mode_4xx_passes_through():
    request, response = _response(404, meta={"render_mode": "http"})
    result = DynamicRenderMiddleware().process_response(request, response)
    assert result is response
    assert request.meta.get("handle_httpstatus_all") is True


def test_browser_mode_5xx_passes_through():
    request, response = _response(500, meta={"render_mode": "browser", "playwright": True})
    result = DynamicRenderMiddleware().process_response(request, response)
    assert result is response
    assert request.meta.get("handle_httpstatus_all") is True


def test_ok_response_untouched():
    request, response = _response(200, body=LONG_BODY, meta={"render_mode": "auto"})
    result = DynamicRenderMiddleware().process_response(request, response)
    assert result is response
    assert "handle_httpstatus_all" not in request.meta


# ---- GeneralSpider 失败 Item ----


def test_parse_waf_response_yields_failure_item():
    spider = _spider()
    request = scrapy.Request(url=SEED, meta=spider._build_request_meta(depth=0, origin_url=SEED))
    response = scrapy.http.TextResponse(
        url=SEED, status=412, request=request, body=b"blocked", encoding="utf-8"
    )
    items = list(spider.parse(response))
    assert len(items) == 1
    item = items[0]
    assert item["task_id"] == 7
    assert item["origin_url"] == SEED
    assert item["normalized_url"] == SEED
    assert item["status_code"] == 412
    assert item["last_error"] == "HTTP 412"
    assert "body" not in item  # 失败 Item 不入 CAS


def test_parse_download_error_yields_failure_item():
    spider = _spider()
    request = scrapy.Request(url=SEED, meta=spider._build_request_meta(depth=0, origin_url=SEED))
    response = scrapy.http.TextResponse(
        url=SEED, status=0, request=request, body=b"", encoding="utf-8"
    )
    response.meta["download_error"] = "TimeoutError: timed out"
    items = list(spider.parse(response))
    assert len(items) == 1
    assert items[0]["last_error"] == "TimeoutError: timed out"


def test_parse_ok_response_still_yields_page_item():
    spider = _spider()
    request = scrapy.Request(url=SEED, meta=spider._build_request_meta(depth=0, origin_url=SEED))
    response = scrapy.http.TextResponse(
        url=SEED, status=200, request=request, body=LONG_BODY, encoding="utf-8"
    )
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    items = list(spider.parse(response))
    assert len(items) == 1
    assert "body" in items[0]
    assert "last_error" not in items[0]


def test_errback_http_error_returns_failure_item():
    from scrapy.spidermiddlewares.httperror import HttpError

    spider = _spider()
    request = scrapy.Request(url=SEED, meta=spider._build_request_meta(depth=0, origin_url=SEED))
    response = scrapy.http.TextResponse(
        url=SEED, status=404, request=request, body=b"nf", encoding="utf-8"
    )
    item = spider._handle_download_error(Failure(HttpError(response)))
    assert item["task_id"] == 7
    assert item["origin_url"] == SEED
    assert item["status_code"] == 404
    assert item["last_error"] == "HTTP 404"
    assert "body" not in item


def test_errback_network_error_builds_failure_item():
    spider = _spider()
    request = scrapy.Request(url=SEED, meta=spider._build_request_meta(depth=0, origin_url=SEED))
    failure = Failure(TimeoutError("timed out"))
    failure.request = request
    item = spider._handle_download_error(failure)
    assert item["status_code"] == 0
    assert item["origin_url"] == SEED
    assert item["last_error"].startswith("TimeoutError")
    assert "body" not in item
