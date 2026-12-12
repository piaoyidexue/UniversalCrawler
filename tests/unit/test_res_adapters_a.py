"""M2a 适配器单测：telegram/reddit/github/discord（MockTransport/fake 注入，不出网）。"""

import datetime as dt
import types

import httpx
import pytest
from crawler.resfinder.adapters import (
    ADAPTERS,
    DiscordAdapter,
    GithubAdapter,
    RedditAdapter,
    TelegramAdapter,
    resources_from_text,
)
from crawler.resfinder.constants import (
    ADAPTER_DISCORD,
    ADAPTER_GITHUB,
    ADAPTER_REDDIT,
    ADAPTER_TELEGRAM,
)

NOW = dt.datetime(2026, 12, 10, tzinfo=dt.UTC)
SHARE_TEXT = "【电影】流浪地球3 4K https://pan.quark.cn/s/abc123def456 提取码: ab12"


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


class TestRegistry:
    def test_m2a_adapters_registered(self):
        assert ADAPTERS[ADAPTER_TELEGRAM] is TelegramAdapter
        assert ADAPTERS[ADAPTER_REDDIT] is RedditAdapter
        assert ADAPTERS[ADAPTER_GITHUB] is GithubAdapter
        assert ADAPTERS[ADAPTER_DISCORD] is DiscordAdapter


class TestResourcesFromText:
    def test_multi_links_one_record(self):
        text = SHARE_TEXT + "\nhttps://www.alipan.com/s/XyZ987"
        items = resources_from_text(text, publish_time=NOW, raw_ref="ref-1")
        assert len(items) == 2
        assert items[0].platform == "quark"
        assert items[0].access_code == "ab12"
        assert items[0].category == "影视"
        assert items[0].raw_ref == "ref-1"
        assert items[1].platform == "alipan"
        assert len(items[0].fingerprint) == 64

    def test_no_links_empty(self):
        assert resources_from_text("普通聊天消息，无分享链接") == []

    def test_title_hint_priority(self):
        items = resources_from_text(SHARE_TEXT, title_hint="流浪地球3 蓝光原盘")
        assert items[0].title == "流浪地球3 蓝光原盘"


class TestTelegramAdapter:
    async def test_fetch_backfill_and_cursor(self):
        messages = [
            types.SimpleNamespace(id=3, date=NOW, message=SHARE_TEXT),
            types.SimpleNamespace(id=2, date=NOW, message="无链接"),
            types.SimpleNamespace(id=1, date=NOW, message=None),
        ]

        class FakeTG:
            def __init__(self):
                self.kwargs = None

            async def iter_messages(self, channel, **kwargs):
                self.kwargs = kwargs
                for m in messages:
                    yield m

        fake = FakeTG()
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = TelegramAdapter(
                client,
                {"channels": ["ch_a"], "backfill_limit": 500},
                delay=0.0,
                telegram_client=fake,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 2  # 原始记录含无链接消息，normalize 负责过滤
        assert items[0]["channel"] == "ch_a"
        assert fake.kwargs == {"limit": 500}  # 首次回填
        assert adapter.state["last_ids"] == {"ch_a": 3}
        normalized = adapter.normalize(items[0])
        assert normalized[0].raw_ref == "https://t.me/ch_a/3"
        assert adapter.normalize(items[1]) == []

    async def test_incremental_min_id(self):
        class FakeTG:
            def __init__(self):
                self.kwargs = None

            async def iter_messages(self, channel, **kwargs):
                self.kwargs = kwargs
                yield types.SimpleNamespace(id=9, date=NOW, message=SHARE_TEXT)

        fake = FakeTG()
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = TelegramAdapter(
                client,
                {"channels": ["ch_a"], "last_ids": {"ch_a": 3}},
                delay=0.0,
                telegram_client=fake,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert fake.kwargs == {"min_id": 3}
        assert adapter.state["last_ids"] == {"ch_a": 9}
        assert len(items) == 1

    async def test_empty_channels_noop(self):
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = TelegramAdapter(client, {"channels": []}, delay=0.0)
            assert [raw async for raw in adapter.fetch_items()] == []

    async def test_since_filters_old(self):
        class FakeTG:
            async def iter_messages(self, channel, **kwargs):
                yield types.SimpleNamespace(
                    id=1, date=NOW - dt.timedelta(days=2), message=SHARE_TEXT
                )
                yield types.SimpleNamespace(id=2, date=NOW, message=SHARE_TEXT)

        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = TelegramAdapter(
                client, {"channels": ["ch_a"]}, delay=0.0, telegram_client=FakeTG()
            )
            items = [raw async for raw in adapter.fetch_items(since=NOW - dt.timedelta(days=1))]
        assert [i["id"] for i in items] == [2]


class TestRedditAdapter:
    async def test_search_json_and_normalize(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/r/DataHoarder/search.json"
            assert request.url.params["restrict_sr"] == "1"
            assert "User-Agent" in request.headers
            return httpx.Response(
                200,
                json={
                    "data": {
                        "after": None,
                        "children": [
                            {
                                "data": {
                                    "title": "流浪地球3 4K 分享",
                                    "selftext": "https://pan.quark.cn/s/abc123def456",
                                    "url": "https://i.redd.it/x.jpg",
                                    "created_utc": NOW.timestamp(),
                                    "permalink": "/r/DataHoarder/comments/xyz/",
                                }
                            }
                        ],
                    }
                },
            )

        async with _client(handler) as client:
            adapter = RedditAdapter(
                client,
                {"subreddit": "DataHoarder", "queries": ["quark"]},
                delay=0.0,
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 1
        res = adapter.normalize(items[0])
        assert res[0].platform == "quark"
        assert res[0].title == "流浪地球3 4K 分享"
        assert res[0].raw_ref == "https://www.reddit.com/r/DataHoarder/comments/xyz/"

    async def test_no_query_uses_new_timeline(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/r/Roms/new.json"
            return httpx.Response(200, json={"data": {"children": [], "after": None}})

        async with _client(handler) as client:
            adapter = RedditAdapter(client, {"subreddit": "Roms", "queries": []}, delay=0.0)
            assert [raw async for raw in adapter.fetch_items()] == []

    async def test_since_stops_pagination(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "after": "t3_next",
                        "children": [
                            {"data": {"title": "old", "created_utc": 100.0}},
                        ],
                    }
                },
            )

        async with _client(handler) as client:
            adapter = RedditAdapter(client, {"subreddit": "Roms"}, delay=0.0)
            items = [raw async for raw in adapter.fetch_items(since=NOW)]
        assert items == []  # 旧帖触发停止，不再翻页


class TestGithubAdapter:
    async def test_search_and_readme(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/search/repositories":
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "full_name": "user/pan-list",
                                "html_url": "https://github.com/user/pan-list",
                                "description": "网盘资源合集",
                                "pushed_at": "2026-12-01T00:00:00Z",
                            }
                        ]
                    },
                )
            assert request.url.path == "/repos/user/pan-list/readme"
            assert request.headers["Accept"] == "application/vnd.github.raw"
            return httpx.Response(200, text="# 资源\nhttps://pan.baidu.com/s/1AbCdEf 提取码: zz99")

        async with _client(handler) as client:
            adapter = GithubAdapter(
                client, {"queries": ["网盘资源合集"], "per_page": 30}, delay=0.0
            )
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 1
        res = adapter.normalize(items[0])
        assert res[0].platform == "baidu"
        assert res[0].access_code == "zz99"
        assert res[0].raw_ref == "https://github.com/user/pan-list"
        assert res[0].publish_time == dt.datetime(2026, 12, 1, tzinfo=dt.UTC)

    async def test_readme_404_skips(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/search/repositories":
                return httpx.Response(
                    200,
                    json={"items": [{"full_name": "u/r", "html_url": "https://github.com/u/r"}]},
                )
            return httpx.Response(404)

        async with _client(handler) as client:
            adapter = GithubAdapter(client, {"queries": ["q"]}, delay=0.0)
            items = [raw async for raw in adapter.fetch_items()]
        assert items[0]["readme"] == ""
        assert adapter.normalize(items[0]) == []

    async def test_since_pushed_filter(self):
        seen_params = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen_params.update(dict(request.url.params))
            return httpx.Response(200, json={"items": []})

        async with _client(handler) as client:
            adapter = GithubAdapter(client, {"queries": ["q"]}, delay=0.0)
            _ = [raw async for raw in adapter.fetch_items(since=NOW)]
        assert "pushed:>2026-12-10" in seen_params["q"]


class TestDiscordAdapter:
    async def test_fetch_and_cursor(self, monkeypatch):
        monkeypatch.setattr("crawler.core.config.settings.res_discord_bot_token", "bot-tok")
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(dict(request.url.params))
            assert request.headers["Authorization"] == "Bot bot-tok"
            assert request.url.path == "/api/v10/channels/111/messages"
            if len(calls) == 1:
                return httpx.Response(
                    200,
                    json=[
                        {"id": "100", "content": SHARE_TEXT, "timestamp": NOW.isoformat()},
                        {"id": "99", "content": "无链接", "timestamp": NOW.isoformat()},
                    ],
                )
            return httpx.Response(200, json=[])

        async with _client(handler) as client:
            adapter = DiscordAdapter(client, {"channel_ids": ["111"], "limit": 2}, delay=0.0)
            items = [raw async for raw in adapter.fetch_items()]
        assert len(items) == 2  # 含无链接消息，normalize 过滤
        assert adapter.state["last_ids"] == {"111": 100}
        assert calls[1]["after"] == "100"  # 第二批用最大雪花 ID 翻页
        res = adapter.normalize(items[0])
        assert res[0].raw_ref == "discord:111/100"
        assert adapter.normalize(items[1]) == []

    async def test_missing_token_raises(self, monkeypatch):
        monkeypatch.setattr("crawler.core.config.settings.res_discord_bot_token", "")
        async with _client(lambda r: httpx.Response(200)) as client:
            adapter = DiscordAdapter(client, {"channel_ids": ["111"]}, delay=0.0)
            with pytest.raises(RuntimeError, match="RES_DISCORD_BOT_TOKEN"):
                _ = [raw async for raw in adapter.fetch_items()]

    async def test_incremental_after(self, monkeypatch):
        monkeypatch.setattr("crawler.core.config.settings.res_discord_bot_token", "bot-tok")
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen.update(dict(request.url.params))
            return httpx.Response(200, json=[])

        async with _client(handler) as client:
            adapter = DiscordAdapter(
                client, {"channel_ids": ["111"], "last_ids": {"111": 100}}, delay=0.0
            )
            _ = [raw async for raw in adapter.fetch_items()]
        assert seen["after"] == "100"


class TestBaseRetry:
    async def test_retry_on_429_then_success(self):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(429)
            return httpx.Response(200, json={"data": {"children": []}})

        async with _client(handler) as client:
            adapter = RedditAdapter(client, {"subreddit": "x"}, delay=0.0, max_retries=2)
            data = await adapter._get_json("https://www.reddit.com/r/x/new.json")
        assert data == {"data": {"children": []}}
        assert calls["n"] == 2

    async def test_no_retry_on_403(self):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(403)

        async with _client(handler) as client:
            adapter = RedditAdapter(client, {}, delay=0.0, max_retries=2)
            with pytest.raises(httpx.HTTPStatusError):
                await adapter._get_json("https://www.reddit.com/r/x/new.json")
        assert calls["n"] == 1
