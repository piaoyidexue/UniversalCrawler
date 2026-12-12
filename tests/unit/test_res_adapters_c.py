"""M2c 适配器单测：social/netdisk_search/open_library/netdisk_official（不出网）。"""

import asyncio
import json

import httpx
import pytest
from crawler.resfinder.adapters import (
    ADAPTERS,
    NetdiskOfficialAdapter,
    NetdiskSearchAdapter,
    OpenLibraryAdapter,
    SocialAdapter,
)
from crawler.resfinder.adapters.social import _mixin_key, _wbi_sign
from crawler.resfinder.constants import (
    ADAPTER_NETDISK_OFFICIAL,
    ADAPTER_NETDISK_SEARCH,
    ADAPTER_OPEN_LIBRARY,
    ADAPTER_SOCIAL,
    ALIVE_ALIVE,
    ALIVE_DEAD,
    ALIVE_UNKNOWN,
)

QUARK_LINK = "https://pan.quark.cn/s/abc123def456"


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


class TestRegistry:
    def test_all_12_adapters_registered(self):
        assert len(ADAPTERS) == 12
        assert ADAPTERS[ADAPTER_SOCIAL] is SocialAdapter
        assert ADAPTERS[ADAPTER_NETDISK_SEARCH] is NetdiskSearchAdapter
        assert ADAPTERS[ADAPTER_OPEN_LIBRARY] is OpenLibraryAdapter
        assert ADAPTERS[ADAPTER_NETDISK_OFFICIAL] is NetdiskOfficialAdapter


class TestWbi:
    def test_mixin_key_length(self):
        key = _mixin_key("a" * 32, "b" * 32)
        assert len(key) == 32

    def test_sign_adds_wts_and_wrid(self):
        signed = _wbi_sign({"keyword": "网盘"}, "k" * 32)
        assert "wts" in signed
        assert len(signed["w_rid"]) == 32


class TestSocialAdapter:
    async def test_bilibili_search_flow(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "www.bilibili.com":
                return httpx.Response(
                    200, headers={"Set-Cookie": "buvid3=abc; Path=/"}, text="<html></html>"
                )
            if request.url.path == "/x/web-interface/nav":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "wbi_img": {
                                "img_url": "https://i0.hdslb.com/bfs/wbi/" + "a" * 32 + ".png",
                                "sub_url": "https://i0.hdslb.com/bfs/wbi/" + "b" * 32 + ".png",
                            }
                        }
                    },
                )
            assert request.url.path == "/x/web-interface/wbi/search/type"
            assert "w_rid" in request.url.params
            assert "wts" in request.url.params
            return httpx.Response(
                200,
                json={
                    "data": {
                        "result": [
                            {
                                "title": '<em class="keyword">网盘</em>资源分享',
                                "description": f"链接 {QUARK_LINK}",
                                "arcurl": "https://www.bilibili.com/video/BV1xx",
                                "pubdate": 1765300000,
                            }
                        ]
                    }
                },
            )

        async with _client(handler) as client:
            adapter = SocialAdapter(
                client, {"engine": "bilibili", "queries": ["网盘资源"]}, delay=0.0
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert items[0]["title"] == "网盘资源分享"  # em 标签剥离
        res = adapter.normalize(items[0])
        assert res[0].platform == "quark"
        assert res[0].raw_ref == "https://www.bilibili.com/video/BV1xx"

    async def test_weibo_container(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/api/container/getIndex"
            assert "100103type=1&q=" in request.url.params["containerid"]
            return httpx.Response(
                200,
                json={
                    "data": {
                        "cards": [
                            {
                                "mblog": {
                                    "id": "49001",
                                    "text": f'分享 <a href="#">链接</a> {QUARK_LINK}',
                                }
                            },
                            {"card_group": []},  # 非 mblog 卡片跳过
                        ]
                    }
                },
            )

        async with _client(handler) as client:
            adapter = SocialAdapter(client, {"engine": "weibo", "queries": ["夸克网盘"]}, delay=0.0)
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 1
        res = adapter.normalize(items[0])
        assert res[0].platform == "quark"
        assert res[0].raw_ref == "https://m.weibo.cn/detail/49001"

    async def test_unknown_engine_raises(self):
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = SocialAdapter(client, {"engine": "douyin", "queries": ["q"]}, delay=0.0)
            with pytest.raises(RuntimeError, match="unknown social engine"):
                _ = [raw async for raw in adapter.fetch_items()]


class TestNetdiskSearchAdapter:
    async def test_json_get_plugin(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params["kw"] == "电影"
            return httpx.Response(
                200,
                json={
                    "data": {
                        "list": [
                            {"title": "流浪地球3", "url": QUARK_LINK, "code": "提取码: ab12"},
                        ]
                    }
                },
            )

        async with _client(handler) as client:
            adapter = NetdiskSearchAdapter(
                client,
                {
                    "search_url_template": "https://plugin.example.com/api?kw={q}",
                    "method": "GET",
                    "parse": "json",
                    "jsonpath": "data.list",
                },
                delay=0.0,
            )
            results = await adapter.search("电影")
        assert len(results) == 1
        assert results[0].platform == "quark"
        assert results[0].access_code == "ab12"

    async def test_json_post_plugin(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "POST"
            assert json.loads(request.content) == {"keyword": "电影"}
            return httpx.Response(200, json={"data": {"list": [{"url": QUARK_LINK}]}})

        async with _client(handler) as client:
            adapter = NetdiskSearchAdapter(
                client,
                {
                    "search_url_template": "https://plugin.example.com/search",
                    "method": "POST",
                    "parse": "json",
                    "jsonpath": "data.list",
                    "body_template": '{"keyword":"{q}"}',
                },
                delay=0.0,
            )
            results = await adapter.search("电影")
        assert results[0].platform == "quark"

    async def test_html_plugin(self):
        html = f"<html><title>搜索结果</title><div>{QUARK_LINK} 提取码: ab12</div></html>"
        async with _client(lambda r: httpx.Response(200, text=html)) as client:
            adapter = NetdiskSearchAdapter(
                client,
                {"search_url_template": "https://plugin.example.com/s?q={q}", "parse": "html"},
                delay=0.0,
            )
            results = await adapter.search("电影")
        assert results[0].platform == "quark"

    async def test_html_plugin_json_escaped_urls(self):
        # SSR 页内嵌 JSON 转义链接（https:\/\/...）应还原后识别
        escaped = QUARK_LINK.replace("/", "\\/")
        html = f'<html><script>const items = [{{"url":"{escaped}"}}];</script></html>'
        async with _client(lambda r: httpx.Response(200, text=html)) as client:
            adapter = NetdiskSearchAdapter(
                client,
                {"search_url_template": "https://plugin.example.com/s?q={q}", "parse": "html"},
                delay=0.0,
            )
            results = await adapter.search("电影")
        assert len(results) == 1
        assert results[0].platform == "quark"
        assert results[0].share_url == QUARK_LINK

    async def test_html_pair_pattern_extracts_titles(self):
        # SSR 内嵌 JS 对象：pair_pattern 逐条配对真实标题/链接/更新时间
        html = (
            '<html><title>“电影”搜索结果 - 盘小子</title><script>'
            '$R[30]={id:1,title:"【电影】魂断蓝桥",desc:"1080P",diskType:"夸克",'
            'url:"https://pan.quark.cn/s/5f728c1161ff",hotNum:0,'
            'updatedAt:$R[31]=new Date("2026-12-11T16:13:17.000Z")},'
            '$R[32]={id:2,title:"【电影】流浪地球",url:"https://pan.baidu.com/s/1abcDEF"}'
            "</script></html>"
        )
        pattern = (
            r'title:"(?P<title>[^"]+)"[\s\S]{0,1500}?url:"(?P<url>https?://[^"]+)"'
            r'(?:[\s\S]{0,80}?new Date\("(?P<date>[^"]+)"\))?'
        )
        async with _client(lambda r: httpx.Response(200, text=html)) as client:
            adapter = NetdiskSearchAdapter(
                client,
                {
                    "search_url_template": "https://plugin.example.com/s?q={q}",
                    "parse": "html",
                    "pair_pattern": pattern,
                },
                delay=0.0,
            )
            results = await adapter.search("电影")
        assert len(results) == 2
        assert results[0].title == "魂断蓝桥"  # clean_title 剥离【电影】前缀
        assert results[0].platform == "quark"
        assert results[0].publish_time is not None
        assert results[1].title == "流浪地球"
        assert results[1].platform == "baidu"
        assert results[1].publish_time is None

    async def test_empty_template_noop(self):
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = NetdiskSearchAdapter(client, {"search_url_template": ""}, delay=0.0)
            assert await adapter.search("电影") == []

    async def test_timeout_raises(self):
        async def slow_handler(request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.2)
            return httpx.Response(200, json={})

        async with _client(slow_handler) as client:
            adapter = NetdiskSearchAdapter(
                client,
                {
                    "search_url_template": "https://plugin.example.com/api?kw={q}",
                    "parse": "json",
                    "timeout_ms": 10,
                },
                delay=0.0,
            )
            with pytest.raises(asyncio.TimeoutError):
                await adapter.search("电影")

    async def test_fetch_wraps_unified(self):
        async with _client(
            lambda r: httpx.Response(200, json={"data": {"list": [{"url": QUARK_LINK}]}})
        ) as client:
            adapter = NetdiskSearchAdapter(
                client,
                {
                    "search_url_template": "https://plugin.example.com/api?kw={q}",
                    "parse": "json",
                    "jsonpath": "data.list",
                    "queries": ["电影"],
                },
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 1
        assert adapter.normalize(items[0])[0].platform == "quark"


class TestOpenLibraryAdapter:
    async def test_archive(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "response": {
                        "docs": [
                            {
                                "identifier": "item-1",
                                "title": "中文有声书合集",
                                "mediatype": "audio",
                                "date": "2026-01-01",
                            }
                        ]
                    }
                },
            )

        async with _client(handler) as client:
            adapter = OpenLibraryAdapter(
                client,
                {
                    "engine": "archive",
                    "endpoint": "https://archive.org/advancedsearch.php",
                    "query": "mediatype:audio",
                    "rows": 50,
                },
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        res = adapter.normalize(items[0])
        assert res[0].platform == "direct"
        assert res[0].share_url == "https://archive.org/details/item-1"
        assert res[0].category == "音频"

    async def test_gutendex_pagination(self):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(
                    200,
                    json={
                        "results": [{"id": 100, "title": "红楼梦"}],
                        "next": "https://gutendex.com/books?page=2&languages=zh",
                    },
                )
            return httpx.Response(200, json={"results": [], "next": None})

        async with _client(handler) as client:
            adapter = OpenLibraryAdapter(
                client,
                {"engine": "gutendex", "endpoint": "https://gutendex.com/books", "max_pages": 3},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert calls["n"] == 2
        res = adapter.normalize(items[0])
        assert res[0].share_url == "https://www.gutenberg.org/ebooks/100"
        assert res[0].category == "电子书"

    async def test_zenodo(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "hits": {
                        "hits": [
                            {
                                "id": 777,
                                "metadata": {
                                    "title": "开放数据集",
                                    "publication_date": "2026-05-01",
                                },
                            }
                        ]
                    }
                },
            )

        async with _client(handler) as client:
            adapter = OpenLibraryAdapter(
                client,
                {"engine": "zenodo", "endpoint": "https://zenodo.org/api/records", "size": 50},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        res = adapter.normalize(items[0])
        assert res[0].share_url == "https://zenodo.org/records/777"

    async def test_huggingface(self):
        async with _client(
            lambda r: httpx.Response(
                200, json=[{"id": "org/ds-1", "lastModified": "2026-06-01T00:00:00Z"}]
            )
        ) as client:
            adapter = OpenLibraryAdapter(
                client,
                {"engine": "huggingface", "endpoint": "https://huggingface.co/api/datasets"},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        res = adapter.normalize(items[0])
        assert res[0].share_url == "https://huggingface.co/datasets/org/ds-1"

    async def test_commons(self):
        async with _client(
            lambda r: httpx.Response(
                200, json={"query": {"search": [{"title": "File:Example audio.ogg"}]}}
            )
        ) as client:
            adapter = OpenLibraryAdapter(
                client,
                {"engine": "commons", "endpoint": "https://commons.wikimedia.org/w/api.php"},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        res = adapter.normalize(items[0])
        assert res[0].share_url == "https://commons.wikimedia.org/wiki/File:Example_audio.ogg"

    async def test_openculture_rss_direct(self):
        xml = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Free Audio Books</title><link>https://www.openculture.com/post-1</link>
</item></channel></rss>"""
        async with _client(lambda r: httpx.Response(200, text=xml)) as client:
            adapter = OpenLibraryAdapter(
                client,
                {"engine": "openculture_rss", "endpoint": "https://www.openculture.com/feed"},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        res = adapter.normalize(items[0])
        assert res[0].platform == "direct"
        assert res[0].share_url == "https://www.openculture.com/post-1"


class TestNetdiskOfficialAdapter:
    async def test_dead_marker(self):
        html = "<html><title>百度网盘</title>啊哦，你来晚了，分享的文件已经被取消了</html>"
        async with _client(lambda r: httpx.Response(200, text=html)) as client:
            adapter = NetdiskOfficialAdapter(client, {}, delay=0.0)
            result = await adapter.probe("https://pan.baidu.com/s/1AbCdEf", "baidu")
        assert result["alive_status"] == ALIVE_DEAD

    async def test_alive_marker(self):
        html = '<html><title>流浪地球3</title><div class="share-title">文件名列表</div></html>'
        async with _client(lambda r: httpx.Response(200, text=html)) as client:
            adapter = NetdiskOfficialAdapter(client, {}, delay=0.0)
            result = await adapter.probe("https://pan.baidu.com/s/1AbCdEf", "baidu")
        assert result["alive_status"] == ALIVE_ALIVE
        assert result["title"] == "流浪地球3"

    async def test_404_dead(self):
        async with _client(lambda r: httpx.Response(404)) as client:
            adapter = NetdiskOfficialAdapter(client, {}, delay=0.0)
            result = await adapter.probe("https://pan.baidu.com/s/1AbCdEf", "baidu")
        assert result["alive_status"] == ALIVE_DEAD

    async def test_spa_shell_unknown(self):
        shell = "<html><body></body></html>"
        async with _client(lambda r: httpx.Response(200, text=shell)) as client:
            adapter = NetdiskOfficialAdapter(client, {}, delay=0.0)
            result = await adapter.probe("https://pan.quark.cn/s/abc", "quark")
        assert result["alive_status"] == ALIVE_UNKNOWN  # 保守不误杀

    async def test_fetch_share_urls_and_normalize_empty(self):
        html = "<html>分享地址已失效</html>"
        async with _client(lambda r: httpx.Response(200, text=html)) as client:
            adapter = NetdiskOfficialAdapter(client, {"share_urls": [QUARK_LINK]}, delay=0.0)
            items = [raw async for raw in adapter.fetch_items()]
        assert items[0]["alive_status"] == ALIVE_DEAD
        assert items[0]["platform"] == "quark"
        assert adapter.normalize(items[0]) == []
