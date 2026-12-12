"""资源发现集成测试：MockTransport 采集/搜索/公开限流/下架全链路/探活/熔断。

- 真实 PG + NullPool 注入；RSS/插件/探活响应用 httpx.MockTransport 模拟（不出网）；
- 测试数据统一 it_res_ 前缀（源/资源/下架原因），测试后自清理；
- res_config 原值测试后恢复；不触碰 gaokao/crawl/audiobook 既有表数据。
"""

import datetime as dt
import hashlib
import json
from email.utils import format_datetime

import httpx
import pytest
from crawler.api.app import app
from crawler.api.routers import pan as pan_mod
from crawler.api.routers.resfinder import resources as resources_mod
from crawler.api.routers.resfinder import search as res_search_mod
from crawler.api.routers.resfinder import sources as sources_mod
from crawler.core.config import settings
from crawler.resfinder import linkparse
from crawler.resfinder.collect_service import ResCollectService, mark_source_result
from crawler.resfinder.search_service import ResSearchService
from httpx import ASGITransport, AsyncClient
from sqlalchemy import bindparam, text

# 公开搜索默认参数（limit=30，无过滤）下测试查询词的缓存 hash：
# 空结果缓存行不含 it_res_ 字样，需按 hash 精确清理（含上次运行残留）
_CACHE_HASHES = [
    hashlib.sha256(
        json.dumps([q, None, None, None, None, 30], ensure_ascii=False).encode()
    ).hexdigest()
    for q in ("it_res_", "it_res_电影甲", "it_res_资源乙")
]

RSS_ITEMS = [
    (
        "it_res_电影甲 4K",
        "https://rss.example.test/post/1",
        "https://pan.baidu.com/s/1itresA1 提取码: ab12",
    ),
    ("it_res_资源乙", "https://rss.example.test/post/2", "https://pan.quark.cn/s/itresQ1"),
]

PLUGIN_ITEMS = [{"title": "it_res_实时资源丙", "url": "https://pan.quark.cn/s/itresRT1"}]


def _rss_xml(items: list[tuple[str, str, str]]) -> str:
    pub = format_datetime(dt.datetime.now(dt.UTC))
    entries = "".join(
        f"<item><title>{t}</title><link>{link}</link><description>{d}</description>"
        f"<pubDate>{pub}</pubDate></item>"
        for t, link, d in items
    )
    return (
        '<?xml version="1.0"?><rss version="2.0"><channel>'
        f"<title>it</title>{entries}</channel></rss>"
    )


@pytest.fixture
def payloads() -> dict:
    """可变 mock 载荷：测试内改内容验证实时合并/探活分支。"""
    return {"rss_items": list(RSS_ITEMS), "plugin_items": list(PLUGIN_ITEMS)}


@pytest.fixture
def mock_transport(payloads) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path
        if host == "rss.example.test":
            return httpx.Response(200, text=_rss_xml(payloads["rss_items"]))
        if host == "plugin.example.test":
            return httpx.Response(200, json={"data": {"list": payloads["plugin_items"]}})
        if host == "fail.example.test":
            return httpx.Response(500)
        if host == "pan.baidu.com":
            if "itresDEAD" in path:
                return httpx.Response(200, text="<html>啊哦，你来晚了</html>")
            if "itresALIVE" in path:
                return httpx.Response(200, text="<html><title>t</title>share-title</html>")
        # 其余一律中性 200（探活 unknown，不误伤库内既有资源）
        return httpx.Response(200, text="<html>neutral</html>")

    return httpx.MockTransport(handler)


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac


@pytest.fixture
async def auth_headers(client):
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture(autouse=True)
def _fast_res(monkeypatch):
    """测试内取消采集限速与重试（真实采集仍遵守限速）。"""
    monkeypatch.setattr(settings, "res_collect_delay", 0.0)
    monkeypatch.setattr(settings, "res_collect_max_retries", 0)


@pytest.fixture
def res_services(nullpool_factory, mock_transport, monkeypatch):
    """注入 NullPool + MockTransport 服务实例，替换路由模块级单例引用。"""
    collect_svc = ResCollectService(nullpool_factory, mock_transport)
    search_svc = ResSearchService(nullpool_factory, mock_transport)
    monkeypatch.setattr(sources_mod, "service", collect_svc)
    monkeypatch.setattr(resources_mod, "service", collect_svc)
    monkeypatch.setattr(res_search_mod, "service", search_svc)
    monkeypatch.setattr(pan_mod, "service", search_svc)
    return collect_svc, search_svc


@pytest.fixture(autouse=True)
async def _res_cleanup(nullpool_factory):
    """保存 res_config 原值；测试前后清理 it_res_ 前缀数据与测试缓存，恢复配置。

    另隔离真实数据：测试期间禁用真实网盘搜索插件（避免计入 plugins_ok/failed），
    并把真实待探活资源排到队尾（避免抢占 alive-check 批次），结束后恢复。
    """
    async with nullpool_factory() as session:
        await session.execute(
            text("DELETE FROM res_search_cache WHERE query_hash IN :hashes").bindparams(
                bindparam("hashes", expanding=True)
            ),
            {"hashes": _CACHE_HASHES},
        )
        await session.commit()
        config = (
            await session.execute(
                text(
                    "SELECT realtime_enabled, plugin_timeout_ms, alive_interval_hours, "
                    "public_daily_quota FROM res_config WHERE id = 1"
                )
            )
        ).fetchone()
        real_plugins = [
            r[0]
            for r in (
                await session.execute(
                    text(
                        "SELECT id FROM res_source WHERE adapter_type = 'netdisk_search' "
                        "AND enabled = TRUE AND source_code NOT LIKE 'it_res_%'"
                    )
                )
            ).fetchall()
        ]
        if real_plugins:
            await session.execute(
                text("UPDATE res_source SET enabled = FALSE WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": real_plugins},
            )
        real_unchecked = [
            r[0]
            for r in (
                await session.execute(
                    text(
                        "SELECT id FROM res_resource WHERE last_checked_at IS NULL "
                        "AND platform <> 'direct' AND title NOT LIKE 'it_res_%'"
                    )
                )
            ).fetchall()
        ]
        if real_unchecked:
            await session.execute(
                text("UPDATE res_resource SET last_checked_at = now() WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": real_unchecked},
            )
        await session.commit()
    yield
    src_ids = "(SELECT id FROM res_source WHERE source_code LIKE 'it_res_%')"
    res_ids = "(SELECT id FROM res_resource WHERE title LIKE 'it_res_%')"
    async with nullpool_factory() as session:
        for sql in (
            f"DELETE FROM res_resource_source WHERE resource_id IN {res_ids} "
            f"OR source_id IN {src_ids}",
            f"DELETE FROM res_collect_job WHERE source_id IN {src_ids}",
            "DELETE FROM res_takedown WHERE reason LIKE 'it_res_%'",
            "DELETE FROM res_blocklist WHERE reason LIKE 'it_res_%' "
            "OR fingerprint IN (SELECT fingerprint FROM res_resource WHERE title LIKE 'it_res_%')",
            "DELETE FROM res_search_cache WHERE results::text LIKE '%it_res_%'",
            "DELETE FROM res_resource WHERE title LIKE 'it_res_%'",
            "DELETE FROM res_source WHERE source_code LIKE 'it_res_%'",
        ):
            await session.execute(text(sql))
        await session.execute(
            text("DELETE FROM res_search_cache WHERE query_hash IN :hashes").bindparams(
                bindparam("hashes", expanding=True)
            ),
            {"hashes": _CACHE_HASHES},
        )
        if config is not None:
            await session.execute(
                text(
                    "UPDATE res_config SET realtime_enabled = :r, plugin_timeout_ms = :t, "
                    "alive_interval_hours = :a, public_daily_quota = :q WHERE id = 1"
                ),
                {"r": config[0], "t": config[1], "a": config[2], "q": config[3]},
            )
        if real_plugins:
            await session.execute(
                text("UPDATE res_source SET enabled = TRUE WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": real_plugins},
            )
        if real_unchecked:
            await session.execute(
                text("UPDATE res_resource SET last_checked_at = NULL WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": real_unchecked},
            )
        await session.commit()


async def _create_source(
    session, code: str, adapter: str, config: dict, channel: str | None = None
) -> int:
    row = (
        await session.execute(
            text(
                "INSERT INTO res_source "
                "(source_code, source_name, channel_type, adapter_type, config, enabled) "
                "VALUES (:code, :name, :channel, :adapter, CAST(:config AS jsonb), TRUE) "
                "RETURNING id"
            ),
            {
                "code": code,
                "name": f"it_res_测试源_{adapter}",
                "channel": channel or adapter,
                "adapter": adapter,
                "config": json.dumps(config, ensure_ascii=False),
            },
        )
    ).fetchone()
    await session.commit()
    return row[0]


def _plugin_config(host: str = "plugin.example.test") -> dict:
    return {
        "search_url_template": f"https://{host}/search?q={{q}}",
        "parse": "json",
        "jsonpath": "data.list",
    }


async def _collect_rss(client, auth_headers, pg_session) -> int:
    """建 RSS 源并触发采集（BackgroundTasks 在响应返回前执行完毕），返回源 id。"""
    sid = await _create_source(
        pg_session, "it_res_rss1", "rss", {"feed_url": "https://rss.example.test/feed.xml"}
    )
    resp = await client.post(f"/api/v1/res/sources/{sid}/collect", headers=auth_headers)
    assert resp.status_code == 200
    return sid


class TestSourceCrud:
    async def test_crud_and_validation(self, client, auth_headers, res_services):
        body = {
            "source_code": "it_res_rss_crud",
            "source_name": "it_res_测试源",
            "channel_type": "rss",
            "adapter_type": "rss",
            "config": {"feed_url": "https://rss.example.test/feed.xml"},
        }
        resp = await client.post("/api/v1/res/sources", json=body, headers=auth_headers)
        assert resp.status_code == 201
        item = resp.json()
        assert item["credentials_ready"] is None
        sid = item["id"]

        dup = await client.post("/api/v1/res/sources", json=body, headers=auth_headers)
        assert dup.status_code == 409
        bad = await client.post(
            "/api/v1/res/sources",
            json={**body, "source_code": "it_res_bad", "channel_type": "nope"},
            headers=auth_headers,
        )
        assert bad.status_code == 422

        listed = await client.get(
            "/api/v1/res/sources", params={"q": "it_res_rss_crud"}, headers=auth_headers
        )
        assert listed.status_code == 200
        assert listed.json()["total"] == 1

        put = await client.put(
            f"/api/v1/res/sources/{sid}", json={"enabled": False}, headers=auth_headers
        )
        assert put.status_code == 200
        assert put.json()["enabled"] is False

        deleted = await client.delete(f"/api/v1/res/sources/{sid}", headers=auth_headers)
        assert deleted.status_code == 200

    async def test_manual_source_collect_rejected(
        self, client, auth_headers, res_services, pg_session
    ):
        sid = await _create_source(pg_session, "it_res_manual", "manual", {}, channel="social")
        resp = await client.post(f"/api/v1/res/sources/{sid}/collect", headers=auth_headers)
        assert resp.status_code == 422
        deleted = await client.delete(f"/api/v1/res/sources/{sid}", headers=auth_headers)
        assert deleted.status_code == 200


class TestCollectFlow:
    async def test_collect_jobs_upsert_and_traces(
        self, client, auth_headers, res_services, pg_session
    ):
        sid = await _collect_rss(client, auth_headers, pg_session)

        jobs = await client.get(
            "/api/v1/res/sources/jobs", params={"source_id": sid}, headers=auth_headers
        )
        assert jobs.status_code == 200
        job = jobs.json()["items"][0]
        assert job["status"] == "success"
        assert job["found_count"] == 2
        assert job["new_count"] == 2

        listed = await client.get(
            "/api/v1/res/resources", params={"q": "it_res_"}, headers=auth_headers
        )
        # LIKE 下划线通配符/trgm 相似度可能命中库内真实数据，只断言 it_res_ 前缀子集
        items = [i for i in listed.json()["items"] if i["title"].startswith("it_res_")]
        assert len(items) == 2
        baidu = next(i for i in items if i["platform"] == "baidu")
        assert baidu["access_code"] == "ab12"

        detail = await client.get(f"/api/v1/res/resources/{baidu['id']}", headers=auth_headers)
        assert detail.status_code == 200
        traces = detail.json()["traces"]
        assert len(traces) == 1
        assert traces[0]["source_code"] == "it_res_rss1"

        # 第二源同 feed：fingerprint upsert 不新增资源，溯源 +1、source_count=2
        await pg_session.execute(
            text("UPDATE res_source SET last_collect_at = NULL WHERE id = :sid"), {"sid": sid}
        )
        await pg_session.commit()
        sid2 = await _create_source(
            pg_session, "it_res_rss2", "rss", {"feed_url": "https://rss.example.test/feed.xml"}
        )
        collect_svc, _ = res_services
        await collect_svc.run_collect("manual", [sid2])
        detail2 = await client.get(f"/api/v1/res/resources/{baidu['id']}", headers=auth_headers)
        body = detail2.json()
        assert len(body["traces"]) == 2
        assert body["source_count"] == 2

        # 有溯源的源禁止删除
        blocked_delete = await client.delete(f"/api/v1/res/sources/{sid}", headers=auth_headers)
        assert blocked_delete.status_code == 409

    async def test_recollect_idempotent(self, client, auth_headers, res_services, pg_session):
        sid = await _collect_rss(client, auth_headers, pg_session)
        await pg_session.execute(
            text("UPDATE res_source SET last_collect_at = NULL WHERE id = :sid"), {"sid": sid}
        )
        await pg_session.commit()
        resp = await client.post(f"/api/v1/res/sources/{sid}/collect", headers=auth_headers)
        assert resp.status_code == 200
        jobs = await client.get(
            "/api/v1/res/sources/jobs", params={"source_id": sid}, headers=auth_headers
        )
        job = jobs.json()["items"][0]
        assert job["found_count"] == 2
        assert job["new_count"] == 0


class TestSearchMerge:
    async def test_offline_realtime_merge_and_filters(
        self, client, auth_headers, res_services, pg_session, payloads
    ):
        await _collect_rss(client, auth_headers, pg_session)
        await _create_source(pg_session, "it_res_plugin", "netdisk_search", _plugin_config())
        # 插件返回一条与离线重复（itresQ1）+ 一条新资源（itresRT1）
        payloads["plugin_items"] = [
            {"title": "it_res_资源乙", "url": "https://pan.quark.cn/s/itresQ1"},
            *PLUGIN_ITEMS,
        ]

        offline = await client.get(
            "/api/v1/res/search",
            params={"q": "it_res_", "realtime": "false"},
            headers=auth_headers,
        )
        assert offline.status_code == 200
        data = offline.json()
        ours = [i for i in data["items"] if i["title"].startswith("it_res_")]
        assert len(ours) == 2
        assert all(i["origin"] == "offline" for i in ours)

        merged = await client.get(
            "/api/v1/res/search",
            params={"q": "it_res_", "realtime": "true"},
            headers=auth_headers,
        )
        data = merged.json()
        assert data["plugins_ok"] == 1
        by_url = {i["share_url"]: i for i in data["items"]}
        assert by_url["https://pan.quark.cn/s/itresQ1"]["origin"] == "both"
        assert by_url["https://pan.quark.cn/s/itresRT1"]["origin"] == "realtime"

        filtered = await client.get(
            "/api/v1/res/search",
            params={"q": "it_res_", "realtime": "true", "platform": "baidu"},
            headers=auth_headers,
        )
        assert all(i["platform"] == "baidu" for i in filtered.json()["items"])

        # alive 过滤时实时结果（未探活）不混入
        alive_only = await client.get(
            "/api/v1/res/search",
            params={"q": "it_res_", "realtime": "true", "alive": "alive"},
            headers=auth_headers,
        )
        assert all("itres" not in i["share_url"] for i in alive_only.json()["items"])

    async def test_public_search_whitelist_and_cache(
        self, client, auth_headers, res_services, pg_session
    ):
        await _collect_rss(client, auth_headers, pg_session)
        first = await client.get("/api/v1/pan/search", params={"q": "it_res_"})
        assert first.status_code == 200
        data = first.json()
        assert len([i for i in data["items"] if i["title"].startswith("it_res_")]) == 2
        assert data["cached"] is False
        allowed = {
            "id",
            "title",
            "platform",
            "share_url",
            "access_code",
            "category",
            "alive_status",
            "publish_time",
            "source_count",
            "origin",
        }
        for item in data["items"]:
            assert set(item.keys()) == allowed

        second = await client.get("/api/v1/pan/search", params={"q": "it_res_"})
        assert second.json()["cached"] is True

        daily = await client.get("/api/v1/pan/daily")
        assert daily.status_code == 200
        stats = await client.get("/api/v1/pan/stats")
        assert stats.status_code == 200
        assert stats.json()["total"] >= 2


class TestPublicLimits:
    async def test_token_bucket_429(self, client, res_services, monkeypatch):
        monkeypatch.setattr(pan_mod, "_limiter", pan_mod._RateLimiter(2))
        headers = {"X-Forwarded-For": "203.0.113.77"}
        for _ in range(2):
            ok = await client.get("/api/v1/pan/stats", headers=headers)
            assert ok.status_code == 200
        limited = await client.get("/api/v1/pan/stats", headers=headers)
        assert limited.status_code == 429

    async def test_daily_quota_429(self, client, res_services, pg_session, monkeypatch):
        await pg_session.execute(text("UPDATE res_config SET public_daily_quota = 1 WHERE id = 1"))
        await pg_session.commit()
        monkeypatch.setattr(pan_mod, "_limiter", pan_mod._RateLimiter(100))
        headers = {"X-Forwarded-For": "203.0.113.88"}
        first = await client.get("/api/v1/pan/search", params={"q": "it_res_"}, headers=headers)
        assert first.status_code == 200
        second = await client.get("/api/v1/pan/search", params={"q": "it_res_"}, headers=headers)
        assert second.status_code == 429
        assert "quota" in second.json()["message"]


class TestTakedownChain:
    async def test_full_chain(self, client, auth_headers, res_services, pg_session):
        await _collect_rss(client, auth_headers, pg_session)
        collect_svc, _ = res_services
        listed = await client.get(
            "/api/v1/res/resources", params={"q": "it_res_电影甲"}, headers=auth_headers
        )
        rid = next(i for i in listed.json()["items"] if "itresA1" in i["share_url"])["id"]

        # 公开提交（带跟踪参数，fingerprint 归一化后仍命中资源）
        submit = await client.post(
            "/api/v1/pan/takedown",
            json={
                "url": "https://pan.baidu.com/s/1itresA1?utm_source=weibo",
                "reason": "it_res_侵权投诉",
                "contact": "it_res@example.test",
            },
        )
        assert submit.status_code == 201
        tid = submit.json()["id"]
        pending = await client.get(
            "/api/v1/res/takedowns", params={"status": "pending"}, headers=auth_headers
        )
        item = next(i for i in pending.json()["items"] if i["id"] == tid)
        assert item["resource_id"] == rid

        # accept 必填处理备注
        no_note = await client.post(
            f"/api/v1/res/takedowns/{tid}/accept", json={}, headers=auth_headers
        )
        assert no_note.status_code == 422
        blank = await client.post(
            f"/api/v1/res/takedowns/{tid}/accept",
            json={"handler_note": "   "},
            headers=auth_headers,
        )
        assert blank.status_code == 422
        accepted = await client.post(
            f"/api/v1/res/takedowns/{tid}/accept",
            json={"handler_note": "it_res_核实侵权，下架"},
            headers=auth_headers,
        )
        assert accepted.status_code == 200

        # 搜索排除 + 公开详情 404（trgm 相似度可能带出同前缀其他资源，只断言目标被排除）
        search = await client.get("/api/v1/pan/search", params={"q": "it_res_电影甲"})
        assert all("itresA1" not in i["share_url"] for i in search.json()["items"])
        gone = await client.get(f"/api/v1/pan/resource/{rid}")
        assert gone.status_code == 404

        # 再采集被 blocklist 前置拦截，不复活
        await pg_session.execute(
            text("UPDATE res_source SET last_collect_at = NULL WHERE source_code = 'it_res_rss1'")
        )
        await pg_session.commit()
        sid = (
            await pg_session.execute(
                text("SELECT id FROM res_source WHERE source_code = 'it_res_rss1'")
            )
        ).scalar_one()
        await collect_svc.run_collect("manual", [sid])
        job = (
            await pg_session.execute(
                text(
                    "SELECT blocked_count FROM res_collect_job "
                    "WHERE source_id = :sid ORDER BY id DESC LIMIT 1"
                ),
                {"sid": sid},
            )
        ).scalar_one()
        assert job == 1
        still_blocked = (
            await pg_session.execute(
                text("SELECT blocked FROM res_resource WHERE id = :rid"), {"rid": rid}
            )
        ).scalar_one()
        assert still_blocked is True

        # 重复审核 409
        again = await client.post(
            f"/api/v1/res/takedowns/{tid}/accept",
            json={"handler_note": "it_res_重复"},
            headers=auth_headers,
        )
        assert again.status_code == 409

        # 解封后 blocklist 移除，再采集不再拦截
        unblock = await client.post(f"/api/v1/res/resources/{rid}/unblock", headers=auth_headers)
        assert unblock.status_code == 200
        fp = linkparse.fingerprint_for_url("https://pan.baidu.com/s/1itresA1")
        in_blocklist = (
            await pg_session.execute(
                text("SELECT COUNT(*) FROM res_blocklist WHERE fingerprint = :fp"), {"fp": fp}
            )
        ).scalar_one()
        assert in_blocklist == 0
        await pg_session.execute(
            text("UPDATE res_source SET last_collect_at = NULL WHERE id = :sid"), {"sid": sid}
        )
        await pg_session.commit()
        await collect_svc.run_collect("manual", [sid])
        job2 = (
            await pg_session.execute(
                text(
                    "SELECT blocked_count FROM res_collect_job "
                    "WHERE source_id = :sid ORDER BY id DESC LIMIT 1"
                ),
                {"sid": sid},
            )
        ).scalar_one()
        assert job2 == 0

    async def test_reject_keeps_resource(self, client, auth_headers, res_services, pg_session):
        await _collect_rss(client, auth_headers, pg_session)
        submit = await client.post(
            "/api/v1/pan/takedown",
            json={"url": "https://pan.quark.cn/s/itresQ1", "reason": "it_res_误报"},
        )
        tid = submit.json()["id"]
        rejected = await client.post(
            f"/api/v1/res/takedowns/{tid}/reject",
            json={"handler_note": "it_res_核实不构成侵权"},
            headers=auth_headers,
        )
        assert rejected.status_code == 200
        search = await client.get("/api/v1/pan/search", params={"q": "it_res_资源乙"})
        assert any("itresQ1" in i["share_url"] for i in search.json()["items"])


class TestAliveCheck:
    async def test_probe_marks_alive_and_dead(self, client, auth_headers, res_services, pg_session):
        for slug, title in (("itresALIVE", "it_res_探活甲"), ("itresDEAD", "it_res_探活乙")):
            url = f"https://pan.baidu.com/s/1{slug}"
            await pg_session.execute(
                text(
                    "INSERT INTO res_resource "
                    "(fingerprint, title, title_norm, platform, share_url, category) "
                    "VALUES (:fp, :title, :norm, 'baidu', :url, '其他')"
                ),
                {
                    "fp": linkparse.fingerprint_for_url(url),
                    "title": title,
                    "norm": linkparse.title_norm(title),
                    "url": url,
                },
            )
        await pg_session.commit()

        resp = await client.post("/api/v1/res/resources/alive-check", headers=auth_headers)
        assert resp.status_code == 200

        alive = await client.get(
            "/api/v1/res/resources",
            params={"q": "it_res_探活", "alive": "alive"},
            headers=auth_headers,
        )
        assert [i["title"] for i in alive.json()["items"]] == ["it_res_探活甲"]
        dead = await client.get(
            "/api/v1/res/resources",
            params={"q": "it_res_探活", "alive": "dead"},
            headers=auth_headers,
        )
        assert [i["title"] for i in dead.json()["items"]] == ["it_res_探活乙"]


class TestCircuitBreaker:
    async def test_fail_streak_opens_and_success_resets(
        self, res_services, pg_session, nullpool_factory
    ):
        _, search_svc = res_services
        sid = await _create_source(
            pg_session, "it_res_fail", "netdisk_search", _plugin_config("fail.example.test")
        )
        for _ in range(3):
            result = await search_svc.search("it_res_熔断", realtime=True, use_cache=False)
            assert result["plugins_failed"] == 1
        row = (
            await pg_session.execute(
                text("SELECT fail_streak, circuit_open_until FROM res_source WHERE id = :sid"),
                {"sid": sid},
            )
        ).fetchone()
        assert row[0] == 3
        assert row[1] is not None

        # 熔断开启后实时搜索跳过该插件
        skipped = await search_svc.search("it_res_熔断", realtime=True, use_cache=False)
        assert skipped["plugins_failed"] == 0
        assert skipped["plugins_ok"] == 0

        await mark_source_result(nullpool_factory, sid, True)
        row2 = (
            await pg_session.execute(
                text("SELECT fail_streak, circuit_open_until FROM res_source WHERE id = :sid"),
                {"sid": sid},
            )
        ).fetchone()
        assert row2[0] == 0
        assert row2[1] is None


class TestConfigAndOverview:
    async def test_config_get_put(self, client, auth_headers, res_services):
        got = await client.get("/api/v1/res/config", headers=auth_headers)
        assert got.status_code == 200
        put = await client.put(
            "/api/v1/res/config",
            json={"public_daily_quota": 123, "realtime_enabled": False},
            headers=auth_headers,
        )
        assert put.status_code == 200
        got2 = await client.get("/api/v1/res/config", headers=auth_headers)
        assert got2.json()["public_daily_quota"] == 123
        assert got2.json()["realtime_enabled"] is False

    async def test_overview(self, client, auth_headers, res_services, pg_session):
        await _create_source(pg_session, "it_res_rss_ov", "rss", {})
        resp = await client.get("/api/v1/res/sources/overview", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert any(c["channel_type"] == "rss" for c in data["channels"])
        assert "resources" in data["counts"]
        assert data["running"] is False
