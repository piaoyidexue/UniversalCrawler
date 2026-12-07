"""GkNewsSpider 单元测试：招生快讯列表扩散详情采集。"""

import json
import time

from crawler.spiders.gk_news_spider import GkNewsSpider
from scrapy.http import Request, TextResponse

LIST_URL = "https://static-data.gaokao.cn/www/2.0/school/140/news/list.json?a=www.gaokao.cn"


def _spider() -> GkNewsSpider:
    return GkNewsSpider(
        task_id=1,
        seed_urls=[LIST_URL],
        allowed_domains=["static-data.gaokao.cn"],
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


def _list_body(items: list) -> bytes:
    return json.dumps({"code": "0000", "message": "成功", "data": items}).encode()


def _news_item(news_id: str, news_type: str, year: str) -> dict:
    return {
        "id": news_id,
        "school_id": "140",
        "type": news_type,
        "title": f"测试快讯{news_id}",
        "year": year,
        "update_time": "2026-05-29 17:25:32",
    }


def test_parse_list_yields_item_and_detail_requests():
    spider = _spider()
    items = [
        _news_item("234502", "68002", "2026"),
        _news_item("7", "68014", "2018"),
    ]
    resp = _response(LIST_URL, _list_body(items))
    results = list(spider.parse(resp))

    dicts = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(dicts) == 1
    assert dicts[0]["content_type"] == "application/json"
    assert dicts[0]["status_code"] == 200
    assert dicts[0]["depth"] == 0

    assert len(requests) == 2
    assert requests[0].url == (
        "https://static-data.gaokao.cn/www/2.0/school/140/news/68002/234502.json?a=www.gaokao.cn"
    )
    assert requests[1].url == (
        "https://static-data.gaokao.cn/www/2.0/school/140/news/68014/7.json?a=www.gaokao.cn"
    )
    assert all(r.callback == spider.parse for r in requests)
    assert all(r.meta["depth"] == 1 for r in requests)
    assert all(r.meta["source_url"] == LIST_URL for r in requests)


def test_parse_list_skips_years_before_min_year():
    spider = _spider()
    items = [
        _news_item("234502", "68002", "2026"),
        _news_item("190595", "68000", "2022"),
        _news_item("170082", "68002", "2019"),  # 2019 >= 2017：保留
        _news_item("8290", "68004", "2015"),  # 2015 < 2017：跳过
    ]
    resp = _response(LIST_URL, _list_body(items))
    results = list(spider.parse(resp))

    dicts = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(dicts) == 1  # 列表页本身仍落库
    assert len(requests) == 3
    urls = [r.url for r in requests]
    assert "/news/68004/8290.json" not in " ".join(urls)


def test_parse_list_missing_year_keeps_item():
    """year 缺失或非数字时保留条目（不因元数据缺失而漏采）。"""
    spider = _spider()
    item = _news_item("1", "68002", "2026")
    del item["year"]
    resp = _response(LIST_URL, _list_body([item]))
    results = list(spider.parse(resp))
    requests = [r for r in results if isinstance(r, Request)]
    assert len(requests) == 1


def test_parse_detail_yields_json_item_only():
    spider = _spider()
    detail_url = (
        "https://static-data.gaokao.cn/www/2.0/school/140/news/68002/234502.json?a=www.gaokao.cn"
    )
    body = json.dumps(
        {
            "code": "0000",
            "message": "成功",
            "data": {
                "id": "234502",
                "school_id": "140",
                "type": "68002",
                "title": "清华大学2026年本科招生章程",
                "content": "<p>第一章 总则</p>",
                "year": "2026",
                "update_time": "2026-05-29 17:25:32",
            },
        }
    ).encode()
    resp = _response(detail_url, body, depth=1)
    results = list(spider.parse(resp))

    dicts = [r for r in results if isinstance(r, dict)]
    requests = [r for r in results if isinstance(r, Request)]
    assert len(dicts) == 1
    assert dicts[0]["content_type"] == "application/json"
    assert dicts[0]["depth"] == 1
    assert not requests  # 详情页不再扩散


def test_parse_detail_unexpected_structure_yields_failure():
    spider = _spider()
    detail_url = (
        "https://static-data.gaokao.cn/www/2.0/school/140/news/68002/999.json?a=www.gaokao.cn"
    )
    body = json.dumps({"code": "0000", "message": "成功", "data": {"no_title": 1}}).encode()
    resp = _response(detail_url, body, depth=1)
    results = list(spider.parse(resp))
    dicts = [r for r in results if isinstance(r, dict)]
    assert len(dicts) == 1
    assert "unexpected detail payload structure" in dicts[0]["last_error"]


def test_parse_list_unexpected_structure_yields_failure():
    spider = _spider()
    body = json.dumps({"code": "0000", "message": "成功", "data": {"oops": 1}}).encode()
    resp = _response(LIST_URL, body)
    results = list(spider.parse(resp))
    dicts = [r for r in results if isinstance(r, dict)]
    assert len(dicts) == 1
    assert "unexpected list payload structure" in dicts[0]["last_error"]


def test_parse_http_error_yields_failure_item():
    spider = _spider()
    resp = _response(LIST_URL, b"blocked", status=412)
    results = list(spider.parse(resp))
    dicts = [r for r in results if isinstance(r, dict)]
    assert len(dicts) == 1
    assert "HTTP 412" in dicts[0]["last_error"]


def test_parse_invalid_json_yields_failure_item():
    spider = _spider()
    resp = _response(LIST_URL, b"<html>not json</html>")
    results = list(spider.parse(resp))
    dicts = [r for r in results if isinstance(r, dict)]
    assert len(dicts) == 1
    assert "invalid json" in dicts[0]["last_error"]
