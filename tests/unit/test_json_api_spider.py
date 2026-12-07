"""JsonApiSpider 单元测试：配置驱动的通用 JSON API 采集。"""

import json
import time

from crawler.spiders.json_api_spider import (
    JsonApiSpider,
    _resolve_path,
    _set_query_params,
)
from scrapy.http import Request, TextResponse

BASE_URL = "https://api.example.com/list.json?type=news&page=1&size=20"

CFG_PAGED = {
    "pagination": "page_param",
    "page_param": "page",
    "page_size_param": "size",
    "page_size": 20,
    "list_path": "data.item",
    "total_path": "data.numFound",
    "ok_code": "0000",
}


def _spider(cfg: dict | None = None) -> JsonApiSpider:
    return JsonApiSpider(
        task_id=1,
        seed_urls=[BASE_URL],
        allowed_domains=["api.example.com"],
        max_depth=3,
        render_mode="http",
        json_api_config=cfg if cfg is not None else CFG_PAGED,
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


def _ok_payload(num_found: int, item_count: int = 20, ids_start: int = 0) -> bytes:
    items = [{"id": ids_start + i, "name": f"条目{ids_start + i}"} for i in range(item_count)]
    return json.dumps(
        {"code": "0000", "message": "成功", "data": {"item": items, "numFound": num_found}}
    ).encode()


def test_set_query_params_updates_page_and_size():
    url = _set_query_params(BASE_URL, 3, CFG_PAGED)
    assert "page=3" in url
    assert "size=20" in url
    assert "type=news" in url  # 业务参数保留
    assert "page=1" not in url


def test_set_query_params_skips_empty_page_size_param():
    """page_size_param 为空串：不追加 size 参数，只更新页码。"""
    cfg = dict(CFG_PAGED, page_size_param="")
    url_no_size = "https://api.example.com/list.json?type=news"
    url = _set_query_params(url_no_size, 2, cfg)
    assert "page=2" in url
    assert "size=" not in url
    assert "type=news" in url


def test_resolve_path():
    data = {"data": {"item": [1, 2], "numFound": 40}}
    assert _resolve_path(data, "data.item") == [1, 2]
    assert _resolve_path(data, "data.numFound") == 40
    assert _resolve_path(data, "data.missing") is None
    assert _resolve_path(data, "data.item.0") is None  # 数组元素不按下标取值


def test_parse_yields_item_with_parse_hint_and_next_page():
    spider = _spider()
    resp = _response(BASE_URL, _ok_payload(num_found=45))  # 45 条 / 20 = 3 页
    results = list(spider.parse(resp))

    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert items[0]["parse_hint"] == "json_api"
    assert items[0]["content_type"] == "application/json"
    assert b"numFound" in items[0]["body"]

    assert len(requests) == 1
    assert "page=2" in requests[0].url
    assert requests[0].callback == spider.parse


def test_parse_last_page_yields_item_only():
    spider = _spider()
    url = BASE_URL.replace("page=1", "page=3")
    resp = _response(url, _ok_payload(num_found=45))
    results = list(spider.parse(resp))

    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert not requests


def test_parse_empty_page_stops_without_total_path():
    """未配置 total_path 时：空列表页不落库、不产下一页（终止信号）。"""
    cfg = dict(CFG_PAGED, total_path=None)
    spider = _spider(cfg)
    resp = _response(BASE_URL, _ok_payload(num_found=0, item_count=0))
    results = list(spider.parse(resp))
    assert results == []


def test_parse_single_page_no_pagination():
    cfg = dict(CFG_PAGED, pagination="none")
    spider = _spider(cfg)
    resp = _response(BASE_URL, _ok_payload(num_found=100))
    results = list(spider.parse(resp))
    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert not requests  # none 模式不翻页


def test_parse_business_error_yields_failure_item():
    spider = _spider()
    body = json.dumps({"code": "1064", "message": "接口请求版本不存在", "data": ""}).encode()
    results = list(spider.parse(_response(BASE_URL, body)))
    items = [r for r in results if isinstance(r, dict)]
    assert len(items) == 1
    assert "api error code=1064" in items[0]["last_error"]


def test_parse_invalid_json_yields_failure_item():
    spider = _spider()
    results = list(spider.parse(_response(BASE_URL, b"<html>not json</html>")))
    items = [r for r in results if isinstance(r, dict)]
    assert len(items) == 1
    assert "invalid json" in items[0]["last_error"]


def test_parse_non_object_payload_yields_failure_item():
    spider = _spider()
    results = list(spider.parse(_response(BASE_URL, b"[1, 2, 3]")))
    items = [r for r in results if isinstance(r, dict)]
    assert len(items) == 1
    assert "not an object" in items[0]["last_error"]


def test_detail_template_yields_detail_requests():
    cfg = dict(
        CFG_PAGED,
        pagination="none",
        detail_url_template="https://api.example.com/detail/{id}.json",
    )
    spider = _spider(cfg)
    resp = _response(BASE_URL, _ok_payload(num_found=3, item_count=3))
    results = list(spider.parse(resp))

    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert len(requests) == 3
    assert {r.url for r in requests} == {
        "https://api.example.com/detail/0.json",
        "https://api.example.com/detail/1.json",
        "https://api.example.com/detail/2.json",
    }
    assert all(r.meta["depth"] == 1 for r in requests)


def test_detail_template_skips_item_with_missing_placeholder():
    cfg = dict(
        CFG_PAGED,
        pagination="none",
        detail_url_template="https://api.example.com/detail/{id}.json",
    )
    spider = _spider(cfg)
    body = json.dumps(
        {
            "code": "0000",
            "data": {"item": [{"id": 1, "name": "有id"}, {"name": "缺id"}], "numFound": 2},
        }
    ).encode()
    results = list(spider.parse(_response(BASE_URL, body)))
    requests = [r for r in results if isinstance(r, Request)]
    # 缺 id 占位符的条目被跳过，仅 1 条详情请求
    assert len(requests) == 1
    assert requests[0].url == "https://api.example.com/detail/1.json"


def test_detail_requests_respect_max_depth():
    """当前深度已达 max_depth 时不再产详情请求。"""
    cfg = dict(
        CFG_PAGED,
        pagination="none",
        detail_url_template="https://api.example.com/detail/{id}.json",
    )
    spider = _spider(cfg)
    resp = _response(BASE_URL, _ok_payload(num_found=2, item_count=2), depth=3)
    results = list(spider.parse(resp))
    requests = [r for r in results if isinstance(r, Request)]
    assert not requests


def test_parse_detail_response_yields_item():
    """详情页（list_path 未命中数组）直接落库为 JSON Item。"""
    spider = _spider()
    body = json.dumps(
        {"code": "0000", "data": {"id": 1, "title": "详情标题", "content": "<p>正文</p>"}}
    ).encode()
    results = list(spider.parse(_response("https://api.example.com/detail/1.json", body)))
    items = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(items) == 1
    assert items[0]["parse_hint"] == "json_api"
    assert not requests
