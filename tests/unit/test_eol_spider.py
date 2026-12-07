"""EolApiSpider 单元测试：JSON API 分页采集。"""

import json
import time

from crawler.spiders.eol_api_spider import EOL_DEFAULT_SIZE, EolApiSpider, _set_page_param
from scrapy.http import Request, TextResponse

BASE_URL = "https://api.eol.cn/gkcx/api/?page=1&size=20&uri=apidata/api/gk/school/lists"


def _spider() -> EolApiSpider:
    return EolApiSpider(
        task_id=1,
        seed_urls=[BASE_URL],
        allowed_domains=["api.eol.cn"],
        max_depth=3,
        render_mode="http",
    )


def _response(url: str, body: bytes, depth: int = 0, status: int = 200) -> TextResponse:
    request = Request(url=url)
    request.meta["task_id"] = 1
    request.meta["origin_url"] = url
    request.meta["depth"] = depth
    request.meta["start_time"] = time.monotonic()
    resp = TextResponse(url=url, body=body, request=request, status=status, encoding="utf-8")
    resp.headers["Content-Type"] = "application/json"
    return resp


def _ok_payload(num_found: int, item_count: int = 20) -> bytes:
    items = [{"school_id": i, "name": f"学校{i}"} for i in range(item_count)]
    return json.dumps(
        {"code": "0000", "message": "成功", "data": {"item": items, "numFound": num_found}}
    ).encode()


def test_set_page_param_updates_only_page():
    url = _set_page_param(BASE_URL, 3)
    assert "page=3" in url
    assert (
        "uri=apidata%2Fapi%2Fgk%2Fschool%2Flists" in url or "uri=apidata/api/gk/school/lists" in url
    )
    assert "size=20" in url
    # 原 URL 不受影响
    assert "page=1" in BASE_URL


def test_parse_yields_json_item_and_next_page_request():
    spider = _spider()
    resp = _response(BASE_URL, _ok_payload(num_found=45))  # 45 条 / 20 = 3 页
    results = list(spider.parse(resp))

    item = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(item) == 1
    assert item[0]["content_type"] == "application/json"
    assert item[0]["status_code"] == 200
    assert b"numFound" in item[0]["body"]
    assert item[0]["fetch_method"] == "scrapy_http"

    assert len(requests) == 1
    assert requests[0].url == _set_page_param(BASE_URL, 2)
    assert requests[0].callback == spider.parse


def test_parse_last_page_yields_item_only():
    spider = _spider()
    url = _set_page_param(BASE_URL, 3)
    resp = _response(url, _ok_payload(num_found=45))  # 第 3 页 = 末页
    results = list(spider.parse(resp))

    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert not requests


def test_parse_single_page_api_no_pagination():
    spider = _spider()
    resp = _response(BASE_URL, _ok_payload(num_found=0))
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert not requests


def test_parse_business_error_yields_failure_item():
    spider = _spider()
    body = json.dumps({"code": "1064", "message": "接口请求版本不存在", "data": ""}).encode()
    resp = _response(BASE_URL, body)
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    assert len(items) == 1
    assert "eol api error code=1064" in items[0]["last_error"]


def test_parse_invalid_json_yields_failure_item():
    spider = _spider()
    resp = _response(BASE_URL, b"<html>not json</html>")
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    assert len(items) == 1
    assert "invalid json" in items[0]["last_error"]


def test_parse_http_error_yields_failure_item():
    spider = _spider()
    resp = _response(BASE_URL, b"blocked", status=412)
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    assert len(items) == 1
    assert items[0]["status_code"] == 412
    assert "HTTP 412" in items[0]["last_error"]


def test_parse_empty_data_page_stops_pagination():
    """超出实际数据范围时接口返回空 data（list 或空 item）：
    不落库空页、不产下一页（score 系列 numFound 为 10000 截断值的终止信号）。"""
    spider = _spider()
    # 空 list 形态：{"data": []}
    body_list = json.dumps({"code": "0000", "message": "成功", "data": []}).encode()
    results = list(spider.parse(_response(BASE_URL, body_list)))
    assert results == []

    # 空 item 形态：{"data": {"item": [], "numFound": 10000}}
    body_empty = json.dumps(
        {"code": "0000", "message": "成功", "data": {"item": [], "numFound": 10000}}
    ).encode()
    results = list(spider.parse(_response(BASE_URL, body_empty)))
    assert results == []


def test_query_int_defaults():
    assert EolApiSpider._query_int(BASE_URL, "page", 1) == 1
    assert EolApiSpider._query_int(BASE_URL, "size", EOL_DEFAULT_SIZE) == 20
    assert EolApiSpider._query_int(BASE_URL, "missing", 7) == 7
    assert EolApiSpider._query_int(BASE_URL + "&page=abc", "page", 1) == 1
