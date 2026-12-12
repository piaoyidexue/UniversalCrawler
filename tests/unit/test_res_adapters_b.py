"""M2b 适配器单测：forum/rss/blog/search_engine（MockTransport 注入，不出网）。"""

import datetime as dt

import httpx
import pytest
from crawler.resfinder.adapters import (
    ADAPTERS,
    BlogAdapter,
    ForumAdapter,
    RssAdapter,
    SearchEngineAdapter,
)
from crawler.resfinder.constants import (
    ADAPTER_BLOG,
    ADAPTER_FORUM,
    ADAPTER_RSS,
    ADAPTER_SEARCH_ENGINE,
)

NOW = dt.datetime(2026, 12, 10, tzinfo=dt.UTC)

RSS_XML = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>test feed</title>
<item>
  <title>流浪地球3 4K 资源</title>
  <link>https://blog.example.com/post-1</link>
  <description>分享 https://pan.quark.cn/s/abc123def456 提取码: ab12</description>
  <pubDate>Wed, 09 Dec 2026 12:00:00 GMT</pubDate>
</item>
<item>
  <title>旧文章</title>
  <link>https://blog.example.com/post-0</link>
  <description>https://pan.baidu.com/s/1OldLink 密码: ol99</description>
  <pubDate>Mon, 01 Jun 2026 12:00:00 GMT</pubDate>
</item>
</channel></rss>"""

SITEMAP_XML = """<?xml version="1.0"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://blog.example.com/post-1</loc><lastmod>2026-12-09</lastmod></url>
<url><loc>https://blog.example.com/post-0</loc><lastmod>2026-06-01</lastmod></url>
</urlset>"""

ARTICLE_HTML = """<html><head><title>流浪地球3 4K 蓝光</title></head>
<body><article><p>本片资源分享：https://pan.quark.cn/s/abc123def456 提取码: ab12</p>
<p>欢迎下载观看，高清蓝光原盘版本，内嵌字幕。</p></article></body></html>"""


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


class TestRegistry:
    def test_m2b_adapters_registered(self):
        assert ADAPTERS[ADAPTER_FORUM] is ForumAdapter
        assert ADAPTERS[ADAPTER_RSS] is RssAdapter
        assert ADAPTERS[ADAPTER_BLOG] is BlogAdapter
        assert ADAPTERS[ADAPTER_SEARCH_ENGINE] is SearchEngineAdapter


class TestRssAdapter:
    async def test_fetch_and_normalize(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.host == "blog.example.com"
            return httpx.Response(200, text=RSS_XML)

        async with _client(handler) as client:
            adapter = RssAdapter(client, {"feed_url": "https://blog.example.com/feed"}, delay=0.0)
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 2
        res = adapter.normalize(items[0])
        assert res[0].platform == "quark"
        assert res[0].access_code == "ab12"
        assert res[0].title == "流浪地球3 4K 资源"
        assert res[0].raw_ref == "https://blog.example.com/post-1"
        assert res[0].publish_time == dt.datetime(2026, 12, 9, 12, tzinfo=dt.UTC)

    async def test_since_incremental(self):
        async with _client(lambda r: httpx.Response(200, text=RSS_XML)) as client:
            adapter = RssAdapter(client, {"feed_url": "https://blog.example.com/feed"}, delay=0.0)
            items = [raw async for raw in adapter.fetch_items(since=NOW - dt.timedelta(days=7))]
        assert len(items) == 1  # 6 月旧条目被过滤

    async def test_endpoint_fallback(self):
        async with _client(lambda r: httpx.Response(200, text=RSS_XML)) as client:
            adapter = RssAdapter(client, {"endpoint": "https://blog.example.com/feed"}, delay=0.0)
            assert len([raw async for raw in adapter.fetch_items()]) == 2


class TestForumAdapter:
    async def test_rss_mode_delegates(self):
        async with _client(lambda r: httpx.Response(200, text=RSS_XML)) as client:
            adapter = ForumAdapter(
                client,
                {"mode": "rss", "endpoint": "https://forum.example.com/forum.php?mod=rss"},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 2
        assert adapter.normalize(items[0])[0].platform == "quark"

    async def test_page_mode_extracts_threads(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/forum":
                return httpx.Response(
                    200,
                    text='<a href="/thread-1">帖1</a><a href="/thread-1">重复</a>'
                    '<a href="/other">无关</a>',
                )
            assert request.url.path == "/thread-1"
            return httpx.Response(200, text=ARTICLE_HTML)

        async with _client(handler) as client:
            adapter = ForumAdapter(
                client,
                {
                    "mode": "page",
                    "page_url": "https://forum.example.com/forum",
                    "link_pattern": r'href="(/thread-\d+)"',
                },
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 1  # 去重后仅一帖
        res = adapter.normalize(items[0])
        assert res[0].platform == "quark"
        assert res[0].raw_ref == "https://forum.example.com/thread-1"


class TestBlogAdapter:
    async def test_sitemap_discovery_and_extract(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/sitemap.xml":
                return httpx.Response(200, text=SITEMAP_XML)
            return httpx.Response(200, text=ARTICLE_HTML)

        async with _client(handler) as client:
            adapter = BlogAdapter(
                client,
                {"sitemap_url": "https://blog.example.com/sitemap.xml", "max_pages": 5},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 2
        assert items[0]["url"].endswith("post-1")  # lastmod 新→旧
        res = adapter.normalize(items[0])
        assert res[0].platform == "quark"
        assert res[0].publish_time == dt.datetime(2026, 12, 9, tzinfo=dt.UTC)

    async def test_since_filters_old_pages(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/sitemap.xml":
                return httpx.Response(200, text=SITEMAP_XML)
            return httpx.Response(200, text=ARTICLE_HTML)

        async with _client(handler) as client:
            adapter = BlogAdapter(
                client, {"sitemap_url": "https://blog.example.com/sitemap.xml"}, delay=0.0
            )
            items = [raw async for raw in adapter.fetch_items(since=NOW - dt.timedelta(days=7))]
        assert [i["url"] for i in items] == ["https://blog.example.com/post-1"]

    async def test_sitemap_index_one_level(self):
        index_xml = """<?xml version="1.0"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://blog.example.com/sitemap-posts.xml</loc></sitemap>
</sitemapindex>"""

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/sitemap.xml":
                return httpx.Response(200, text=index_xml)
            if request.url.path == "/sitemap-posts.xml":
                return httpx.Response(200, text=SITEMAP_XML)
            return httpx.Response(200, text=ARTICLE_HTML)

        async with _client(handler) as client:
            adapter = BlogAdapter(
                client, {"sitemap_url": "https://blog.example.com/sitemap.xml"}, delay=0.0
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 2


class TestSearchEngineAdapter:
    async def test_brave(self, monkeypatch):
        monkeypatch.setattr("crawler.core.config.settings.res_brave_key", "brave-key")

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["X-Subscription-Token"] == "brave-key"
            return httpx.Response(
                200,
                json={
                    "web": {
                        "results": [
                            {
                                "title": "夸克资源分享",
                                "url": "https://pan.quark.cn/s/abc123def456",
                                "description": "最新电影合集",
                            }
                        ]
                    }
                },
            )

        async with _client(handler) as client:
            adapter = SearchEngineAdapter(
                client,
                {
                    "engine": "brave",
                    "endpoint": "https://api.search.brave.com/res/v1/web/search",
                    "queries": ["夸克网盘"],
                },
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        res = adapter.normalize(items[0])
        assert res[0].platform == "quark"

    async def test_brave_missing_key_raises(self, monkeypatch):
        monkeypatch.setattr("crawler.core.config.settings.res_brave_key", "")
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = SearchEngineAdapter(
                client,
                {"engine": "brave", "endpoint": "https://api.search.brave.com/x", "queries": ["q"]},
                delay=0.0,
            )
            with pytest.raises(RuntimeError, match="RES_BRAVE_KEY"):
                _ = [raw async for raw in adapter.fetch_items()]

    async def test_google_cse(self, monkeypatch):
        monkeypatch.setattr("crawler.core.config.settings.res_google_cse_key", "cse-key")

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params["cx"] == "cx-1"
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "title": "阿里云盘合集",
                            "link": "https://www.alipan.com/s/XyZ987",
                            "snippet": "电子书",
                        }
                    ]
                },
            )

        async with _client(handler) as client:
            adapter = SearchEngineAdapter(
                client,
                {
                    "engine": "google_cse",
                    "endpoint": "https://www.googleapis.com/customsearch/v1",
                    "cx": "cx-1",
                    "queries": ["alipan"],
                },
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert adapter.normalize(items[0])[0].platform == "alipan"

    async def test_cse_missing_cx_raises(self, monkeypatch):
        monkeypatch.setattr("crawler.core.config.settings.res_google_cse_key", "cse-key")
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = SearchEngineAdapter(
                client,
                {
                    "engine": "google_cse",
                    "endpoint": "https://www.googleapis.com/customsearch/v1",
                    "cx": "",
                    "queries": ["q"],
                },
                delay=0.0,
            )
            with pytest.raises(RuntimeError, match=r"config\.cx"):
                _ = [raw async for raw in adapter.fetch_items()]

    async def test_baidu_serp_best_effort(self):
        html = (
            '<div data-tools=\'{"title":"资源","url":"https://pan.baidu.com/s/1AbCdEf"}\'>x</div>'
        )

        async with _client(lambda r: httpx.Response(200, text=html)) as client:
            adapter = SearchEngineAdapter(
                client,
                {
                    "engine": "baidu_serp",
                    "endpoint": "https://www.baidu.com/s",
                    "queries": ["阿里云盘资源分享"],
                },
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        res = adapter.normalize(items[0])
        assert res[0].platform == "baidu"

    async def test_unknown_engine_raises(self):
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = SearchEngineAdapter(
                client,
                {"engine": "bing", "endpoint": "https://x.example.com", "queries": ["q"]},
                delay=0.0,
            )
            with pytest.raises(RuntimeError, match="unknown search engine"):
                _ = [raw async for raw in adapter.fetch_items()]
