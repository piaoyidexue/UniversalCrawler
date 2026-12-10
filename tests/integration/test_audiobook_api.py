"""有声书平台集成测试：MockTransport 采集幂等 + 版权审核/发布/到期下架全链路。

- 真实 PG + NullPool 注入；三源响应用 httpx.MockTransport 模拟（不出网）；
- 测试数据统一 it_ab_ 前缀（源/书目/合同/出版社/作者），测试后自清理；
- 不触碰 gaokao/crawl 既有表数据；ab_sync_config 原值测试后恢复。
"""

import datetime as dt
import json

import httpx
import pytest
from crawler.api.app import app
from crawler.audiobook.license_service import review_service
from crawler.audiobook.sync_service import AudiobookSyncService
from crawler.core.config import settings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import bindparam, text

TODAY = dt.date.today()

LV_SOURCE = "it_ab_librivox"
GB_SOURCE = "it_ab_google_books"
OL_SOURCE = "it_ab_open_library"


def _librivox_raw(**overrides) -> dict:
    raw = {
        "id": "it_ab_lv_1",
        "title": "it_ab_采集有声书",
        "language": "English",
        "totaltimesecs": 3723,
        "authors": [{"first_name": "it_ab_作者", "last_name": "甲"}],
        "sections": [
            {
                "section_number": "1",
                "title": "Chapter One",
                "duration": "00:30:00",
                "readers": [{"display_name": "it_ab_朗读乙"}],
            },
            {
                "section_number": "2",
                "title": "Chapter Two",
                "duration": "00:32:03",
                "readers": [{"display_name": "it_ab_朗读乙"}],
            },
        ],
    }
    raw.update(overrides)
    return raw


def _google_books_raw() -> dict:
    return {
        "id": "it_ab_gb_1",
        "volumeInfo": {
            "title": "it_ab_采集书目",
            "authors": ["it_ab_作者丙"],
            "publisher": "it_ab_出版社",
            "language": "zh",
            "industryIdentifiers": [{"type": "ISBN_13", "identifier": "978-7-111-12345-6"}],
        },
    }


def _open_library_raw() -> dict:
    return {
        "key": "/works/it_ab_OL1W",
        "title": "it_ab_开放采集书目",
        "author_name": ["it_ab_作者戊"],
        "language": ["chi"],
        "first_publish_year": 1999,
    }


def _mock_transport(payloads: dict) -> httpx.MockTransport:
    """按 host 路由三源响应；payloads 可变（测试内改内容验证 hash 更新）。"""

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "librivox.org":
            return httpx.Response(200, json={"books": payloads["librivox"]})
        if host == "www.googleapis.com":
            items = payloads["google_books"]
            return httpx.Response(200, json={"items": items, "totalItems": len(items)})
        if host == "openlibrary.org":
            docs = payloads["open_library"]
            return httpx.Response(200, json={"docs": docs, "numFound": len(docs)})
        return httpx.Response(404)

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
def _fast_collect(monkeypatch):
    """测试内取消采集限速（真实采集仍遵守 >=1s 间隔）。"""
    monkeypatch.setattr(settings, "ab_collect_delay", 0.0)


@pytest.fixture
def ab_jobs() -> list[int]:
    """登记测试创建的 ab_sync_job id，清理时精确删除（不动真实作业）。"""
    return []


@pytest.fixture(autouse=True)
async def _ab_cleanup(nullpool_factory, ab_jobs):
    """保存 ab_sync_config 原值；测试后清理 it_ab_ 前缀数据并恢复配置。"""
    async with nullpool_factory() as session:
        config = (
            await session.execute(
                text(
                    "SELECT enabled, interval_hours, last_run_at, last_run_status "
                    "FROM ab_sync_config WHERE id = 1"
                )
            )
        ).fetchone()
    yield
    ab_ids = "(SELECT id FROM ab_audiobook WHERE external_id LIKE 'it_ab_%')"
    book_ids = "(SELECT id FROM ab_book WHERE title LIKE 'it_ab_%')"
    source_ids = "(SELECT id FROM ab_resource_source WHERE source_code LIKE 'it_ab_%')"
    async with nullpool_factory() as session:
        for sql in (
            f"DELETE FROM ab_review_log WHERE audiobook_id IN {ab_ids}",
            "DELETE FROM ab_license_scope WHERE contract_id IN "
            "(SELECT id FROM ab_license_contract WHERE contract_no LIKE 'it_ab_%')",
            "DELETE FROM ab_license_contract WHERE contract_no LIKE 'it_ab_%'",
            f"DELETE FROM ab_audio_transcript WHERE chapter_id IN "
            f"(SELECT id FROM ab_audio_chapter WHERE audiobook_id IN {ab_ids})",
            f"DELETE FROM ab_audio_chapter WHERE audiobook_id IN {ab_ids}",
            f"DELETE FROM ab_user_library WHERE audiobook_id IN {ab_ids}",
            f"DELETE FROM ab_play_history WHERE audiobook_id IN {ab_ids}",
            "DELETE FROM ab_audiobook WHERE external_id LIKE 'it_ab_%'",
            f"DELETE FROM ab_book_author WHERE book_id IN {book_ids}",
            f"DELETE FROM ab_book_edition WHERE book_id IN {book_ids}",
            "DELETE FROM ab_book WHERE title LIKE 'it_ab_%'",
            "DELETE FROM ab_author WHERE name LIKE 'it_ab_%'",
            "DELETE FROM ab_publisher WHERE name LIKE 'it_ab_%'",
            f"DELETE FROM ab_resource_source_item WHERE source_id IN {source_ids}",
            "DELETE FROM ab_resource_source WHERE source_code LIKE 'it_ab_%'",
        ):
            await session.execute(text(sql))
        if ab_jobs:
            await session.execute(
                text("DELETE FROM ab_sync_job WHERE id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": ab_jobs},
            )
        if config is not None:
            await session.execute(
                text(
                    "UPDATE ab_sync_config SET enabled = :enabled, interval_hours = :hours, "
                    "last_run_at = :last_run_at, last_run_status = :last_status WHERE id = 1"
                ),
                {
                    "enabled": config.enabled,
                    "hours": config.interval_hours,
                    "last_run_at": config.last_run_at,
                    "last_status": config.last_run_status,
                },
            )
        await session.commit()


async def _create_source(session, code: str, adapter: str, policy: dict | None = None) -> int:
    row = (
        await session.execute(
            text(
                "INSERT INTO ab_resource_source "
                "(source_code, source_name, source_domain, source_type, adapter_type, "
                " collection_policy, enabled) "
                "VALUES (:code, :name, 'example.test', 'E', :adapter, "
                " CAST(:policy AS jsonb), TRUE) RETURNING id"
            ),
            {
                "code": code,
                "name": f"it_ab_测试源_{adapter}",
                "adapter": adapter,
                "policy": json.dumps(policy or {}),
            },
        )
    ).fetchone()
    await session.commit()
    return row.id


async def _collect(nullpool_factory, ab_jobs, payloads, codes, max_pages=None) -> int:
    service = AudiobookSyncService(
        session_factory=nullpool_factory, transport=_mock_transport(payloads)
    )
    job_id = await service.run_sync("manual", codes, max_pages=max_pages)
    ab_jobs.append(job_id)
    return job_id


async def _job_stats(session, job_id: int) -> dict:
    row = (
        await session.execute(
            text("SELECT status, stats FROM ab_sync_job WHERE id = :jid"), {"jid": job_id}
        )
    ).fetchone()
    assert row.status == "success", row
    return row.stats


async def _audiobook_id(session, external_id: str = "it_ab_lv_1") -> int:
    return (
        await session.execute(
            text("SELECT id FROM ab_audiobook WHERE external_id = :eid"), {"eid": external_id}
        )
    ).scalar_one()


class TestCollectIdempotent:
    async def test_three_sources_collect_and_idempotent(
        self, nullpool_factory, pg_session, ab_jobs
    ):
        for code, adapter, policy in (
            (LV_SOURCE, "librivox", {}),
            # 单查询词：默认 5 个主题词会重复拉取同一 mock 记录
            (GB_SOURCE, "google_books", {"queries": ["it_ab_测试"]}),
            (OL_SOURCE, "open_library", {}),
        ):
            await _create_source(pg_session, code, adapter, policy)
        payloads = {
            "librivox": [_librivox_raw()],
            "google_books": [_google_books_raw()],
            "open_library": [_open_library_raw()],
        }
        codes = [LV_SOURCE, GB_SOURCE, OL_SOURCE]

        job_id = await _collect(nullpool_factory, ab_jobs, payloads, codes)
        stats = await _job_stats(pg_session, job_id)
        assert stats[LV_SOURCE]["new"] == 1
        assert stats[LV_SOURCE]["audiobooks"] == 1
        # 纯书目源：只建 book，不建 audiobook
        assert stats[GB_SOURCE]["new"] == 1
        assert stats[GB_SOURCE]["audiobooks"] == 0
        assert stats[OL_SOURCE]["new"] == 1

        # 红线：入库一律 UNKNOWN / 未发布，元数据标记 needs_review / 禁止下载
        ab = (
            await pg_session.execute(
                text(
                    "SELECT copyright_status, publish_status, chapter_count, metadata "
                    "FROM ab_audiobook WHERE external_id = 'it_ab_lv_1'"
                )
            )
        ).fetchone()
        assert ab.copyright_status == "UNKNOWN"
        assert ab.publish_status == 0
        assert ab.chapter_count == 2
        assert ab.metadata["license_status"] == "needs_review"
        assert ab.metadata["audio_download_allowed"] is False
        chapters = (
            await pg_session.execute(
                text(
                    "SELECT COUNT(*) FROM ab_audio_chapter WHERE audiobook_id = "
                    "(SELECT id FROM ab_audiobook WHERE external_id = 'it_ab_lv_1')"
                )
            )
        ).scalar_one()
        assert chapters == 2
        # Google Books 书目带 ISBN 版本
        edition = (
            await pg_session.execute(
                text(
                    "SELECT isbn FROM ab_book_edition WHERE book_id = "
                    "(SELECT id FROM ab_book WHERE title = 'it_ab_采集书目')"
                )
            )
        ).fetchone()
        assert edition.isbn == "9787111123456"

        # 重复采集：内容未变 -> unchanged，不增行
        job2 = await _collect(nullpool_factory, ab_jobs, payloads, codes)
        stats2 = await _job_stats(pg_session, job2)
        for code in codes:
            assert stats2[code]["unchanged"] == 1, code
            assert stats2[code]["new"] == 0, code
        items = (
            await pg_session.execute(
                text(
                    "SELECT COUNT(*) FROM ab_resource_source_item WHERE source_id IN "
                    "(SELECT id FROM ab_resource_source WHERE source_code LIKE 'it_ab_%')"
                )
            )
        ).scalar_one()
        assert items == 3

        # 内容变更 -> updated，raw_data 刷新
        payloads["librivox"] = [_librivox_raw(totaltimesecs=9999)]
        job3 = await _collect(nullpool_factory, ab_jobs, payloads, [LV_SOURCE])
        stats3 = await _job_stats(pg_session, job3)
        assert stats3[LV_SOURCE]["updated"] == 1
        duration = (
            await pg_session.execute(
                text("SELECT duration_seconds FROM ab_audiobook WHERE external_id = 'it_ab_lv_1'")
            )
        ).scalar_one()
        assert duration == 9999

    async def test_source_failure_does_not_abort_others(
        self, nullpool_factory, pg_session, ab_jobs
    ):
        await _create_source(pg_session, LV_SOURCE, "librivox")
        await _create_source(pg_session, GB_SOURCE, "google_books", {"queries": ["it_ab_测试"]})

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "librivox.org":
                return httpx.Response(400)  # 4xx 不重试，单源失败
            return httpx.Response(200, json={"items": [_google_books_raw()], "totalItems": 1})

        service = AudiobookSyncService(
            session_factory=nullpool_factory, transport=httpx.MockTransport(handler)
        )
        job_id = await service.run_sync("manual", [LV_SOURCE, GB_SOURCE])
        ab_jobs.append(job_id)
        row = (
            await pg_session.execute(
                text("SELECT status, stats FROM ab_sync_job WHERE id = :jid"), {"jid": job_id}
            )
        ).fetchone()
        # 部分失败：job 仍 success，失败源记录 error
        assert row.status == "success"
        assert "error" in row.stats[LV_SOURCE]
        assert row.stats[GB_SOURCE]["new"] == 1


class TestLicenseFullChain:
    async def test_contract_scope_review_publish_stream_check(
        self, client, auth_headers, nullpool_factory, pg_session, ab_jobs
    ):
        await _create_source(pg_session, LV_SOURCE, "librivox")
        payloads = {"librivox": [_librivox_raw()], "google_books": [], "open_library": []}
        await _collect(nullpool_factory, ab_jobs, payloads, [LV_SOURCE])
        aid = await _audiobook_id(pg_session)
        licensor_id = (
            await pg_session.execute(
                text("INSERT INTO ab_publisher (name) VALUES ('it_ab_版权方') RETURNING id")
            )
        ).scalar_one()
        await pg_session.commit()
        base = f"/api/v1/ab/audiobooks/{aid}"

        # 初始：未发布 + UNKNOWN -> 拒绝并给出原因
        check = await client.get(f"{base}/stream-check", headers=auth_headers)
        assert check.status_code == 200
        assert check.json()["allowed"] is False
        assert check.json()["reasons"]

        # 未定级直接发布 -> 422
        assert (await client.post(f"{base}/publish", headers=auth_headers)).status_code == 422

        # 提交审核 -> PENDING_REVIEW
        resp = await client.post(f"{base}/submit-review", headers=auth_headers)
        assert resp.status_code == 200
        detail = await client.get(f"/api/v1/ab/audiobooks/{aid}", headers=auth_headers)
        assert detail.json()["copyright_status"] == "PENDING_REVIEW"

        # L3 审批无 contract_id -> 422
        resp = await client.post(
            f"{base}/review", json={"decision": "approve", "level": "L3"}, headers=auth_headers
        )
        assert resp.status_code == 422

        # 建合同（active、期限覆盖今天）
        resp = await client.post(
            "/api/v1/ab/contracts",
            json={
                "contract_no": "it_ab_C001",
                "licensor_id": licensor_id,
                "start_date": str(TODAY - dt.timedelta(days=30)),
                "end_date": str(TODAY + dt.timedelta(days=30)),
                "territory": ["CN"],
                "status": "active",
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        contract_id = resp.json()["id"]

        # 有合同但无 scope -> L3 审批仍 422
        resp = await client.post(
            f"{base}/review",
            json={"decision": "approve", "level": "L3", "contract_id": contract_id},
            headers=auth_headers,
        )
        assert resp.status_code == 422

        # 建商业在线传播 scope
        resp = await client.post(
            f"/api/v1/ab/contracts/{contract_id}/scopes",
            json={
                "audiobook_id": aid,
                "right_type": "information_network_streaming",
                "allowed_actions": ["stream"],
                "territory": ["CN"],
                "commercial_allowed": True,
                "effective_from": str(TODAY - dt.timedelta(days=1)),
                "effective_until": str(TODAY + dt.timedelta(days=30)),
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text

        # L3 审批通过 -> 发布
        resp = await client.post(
            f"{base}/review",
            json={
                "decision": "approve",
                "level": "L3",
                "contract_id": contract_id,
                "reason": "it_ab_合同核验通过",
            },
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert (await client.post(f"{base}/publish", headers=auth_headers)).status_code == 200

        # 全要件满足 + 会员放行 -> 允许
        check = await client.get(
            f"{base}/stream-check", params={"member_allowed": "true"}, headers=auth_headers
        )
        assert check.json()["allowed"] is True
        assert check.json()["reasons"] == []
        # 会员钩子默认 False -> 拒绝
        check = await client.get(f"{base}/stream-check", headers=auth_headers)
        assert check.json()["allowed"] is False
        assert "membership entitlement not granted" in check.json()["reasons"]
        # 地域不符 -> 拒绝
        check = await client.get(
            f"{base}/stream-check",
            params={"region": "US", "member_allowed": "true"},
            headers=auth_headers,
        )
        assert check.json()["allowed"] is False
        assert any("does not cover region US" in r for r in check.json()["reasons"])

        # 审计链完整
        logs = await client.get(f"{base}/review-logs", headers=auth_headers)
        actions = {item["action"] for item in logs.json()["items"]}
        assert {"submit_review", "approve", "publish"} <= actions

        # 采集更新绝不覆盖审核结果：变更内容重采后仍 L3 / 已发布
        payloads["librivox"] = [_librivox_raw(totaltimesecs=8888)]
        await _collect(nullpool_factory, ab_jobs, payloads, [LV_SOURCE])
        detail = await client.get(f"/api/v1/ab/audiobooks/{aid}", headers=auth_headers)
        assert detail.json()["copyright_status"] == "L3"
        assert detail.json()["publish_status"] == 1
        assert detail.json()["duration_seconds"] == 8888

        # 手动下架随时可用
        assert (await client.post(f"{base}/unpublish", headers=auth_headers)).status_code == 200
        check = await client.get(
            f"{base}/stream-check", params={"member_allowed": "true"}, headers=auth_headers
        )
        assert check.json()["allowed"] is False

    async def test_reject_returns_unknown(
        self, client, auth_headers, nullpool_factory, pg_session, ab_jobs
    ):
        await _create_source(pg_session, LV_SOURCE, "librivox")
        payloads = {"librivox": [_librivox_raw()], "google_books": [], "open_library": []}
        await _collect(nullpool_factory, ab_jobs, payloads, [LV_SOURCE])
        aid = await _audiobook_id(pg_session)
        base = f"/api/v1/ab/audiobooks/{aid}"
        assert (await client.post(f"{base}/submit-review", headers=auth_headers)).status_code == 200
        resp = await client.post(
            f"{base}/review",
            json={"decision": "reject", "reason": "it_ab_授权证据不足"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        detail = await client.get(f"/api/v1/ab/audiobooks/{aid}", headers=auth_headers)
        assert detail.json()["copyright_status"] == "UNKNOWN"
        # 驳回后可再次提交审核
        assert (await client.post(f"{base}/submit-review", headers=auth_headers)).status_code == 200


class TestExpireAutoTakedown:
    async def test_expired_scope_triggers_takedown(self, nullpool_factory, pg_session, ab_jobs):
        await _create_source(pg_session, LV_SOURCE, "librivox")
        payloads = {"librivox": [_librivox_raw()], "google_books": [], "open_library": []}
        await _collect(nullpool_factory, ab_jobs, payloads, [LV_SOURCE])
        aid = await _audiobook_id(pg_session)

        # 直接走服务层建合同/scope 并审核发布
        licensor_id = (
            await pg_session.execute(
                text("INSERT INTO ab_publisher (name) VALUES ('it_ab_到期版权方') RETURNING id")
            )
        ).scalar_one()
        contract_id = (
            await pg_session.execute(
                text(
                    "INSERT INTO ab_license_contract "
                    "(contract_no, licensor_id, start_date, end_date, territory, status) "
                    "VALUES ('it_ab_C_EXPIRE', :lid, :start, :end, CAST('[\"CN\"]' AS jsonb), "
                    "'active') RETURNING id"
                ),
                {
                    "lid": licensor_id,
                    "start": TODAY - dt.timedelta(days=30),
                    "end": TODAY + dt.timedelta(days=30),
                },
            )
        ).scalar_one()
        scope_id = (
            await pg_session.execute(
                text(
                    "INSERT INTO ab_license_scope "
                    "(contract_id, audiobook_id, right_type, allowed_actions, territory, "
                    " commercial_allowed, effective_from, effective_until) "
                    "VALUES (:cid, :aid, 'information_network_streaming', "
                    " CAST('[\"stream\"]' AS jsonb), CAST('[\"CN\"]' AS jsonb), TRUE, "
                    " :eff_from, :eff_until) RETURNING id"
                ),
                {
                    "cid": contract_id,
                    "aid": aid,
                    "eff_from": TODAY - dt.timedelta(days=1),
                    "eff_until": TODAY + dt.timedelta(days=30),
                },
            )
        ).scalar_one()
        await pg_session.commit()
        await review_service.submit_review(pg_session, aid)
        await pg_session.commit()
        await review_service.review(
            pg_session, aid, decision="approve", level="L3", contract_id=contract_id
        )
        await pg_session.commit()
        await review_service.publish(pg_session, aid)
        await pg_session.commit()

        # 模拟到期：scope 与合同截止日改为昨天
        yesterday = TODAY - dt.timedelta(days=1)
        await pg_session.execute(
            text("UPDATE ab_license_scope SET effective_until = :d WHERE id = :sid"),
            {"d": yesterday, "sid": scope_id},
        )
        await pg_session.execute(
            text("UPDATE ab_license_contract SET end_date = :d WHERE id = :cid"),
            {"d": yesterday, "cid": contract_id},
        )
        await pg_session.commit()

        result = await review_service.expire_check(pg_session)
        await pg_session.commit()
        assert result["expired_scopes"] >= 1
        assert result["expired_contracts"] >= 1
        assert result["taken_down"] >= 1

        ab = (
            await pg_session.execute(
                text("SELECT publish_status FROM ab_audiobook WHERE id = :aid"), {"aid": aid}
            )
        ).fetchone()
        assert ab.publish_status == 0
        assert (
            await pg_session.execute(
                text("SELECT status FROM ab_license_scope WHERE id = :sid"), {"sid": scope_id}
            )
        ).scalar_one() == "expired"
        assert (
            await pg_session.execute(
                text("SELECT status FROM ab_license_contract WHERE id = :cid"),
                {"cid": contract_id},
            )
        ).scalar_one() == "expired"
        log = (
            await pg_session.execute(
                text(
                    "SELECT operator, reason FROM ab_review_log "
                    "WHERE audiobook_id = :aid AND action = 'auto_takedown'"
                ),
                {"aid": aid},
            )
        ).fetchone()
        assert log is not None
        assert log.operator == "system"


class TestSourcesAndCatalogApi:
    async def test_unauthorized_401(self, client):
        assert (await client.get("/api/v1/ab/sources")).status_code == 401
        assert (await client.get("/api/v1/ab/books")).status_code == 401

    async def test_source_registry_and_sync_endpoints(self, client, auth_headers):
        listed = await client.get(
            "/api/v1/ab/sources", params={"page_size": 100}, headers=auth_headers
        )
        assert listed.status_code == 200
        assert listed.json()["total"] >= 50
        enabled = await client.get(
            "/api/v1/ab/sources", params={"enabled": "true"}, headers=auth_headers
        )
        codes = {item["source_code"] for item in enabled.json()["items"]}
        assert {"librivox", "google_books", "open_library"} <= codes

        overview = await client.get("/api/v1/ab/sources/sync/overview", headers=auth_headers)
        assert overview.status_code == 200
        assert "counts" in overview.json()
        jobs = await client.get("/api/v1/ab/sources/sync/jobs", headers=auth_headers)
        assert jobs.status_code == 200
        config = await client.put(
            "/api/v1/ab/sources/sync/config",
            json={"enabled": False, "interval_hours": 24},
            headers=auth_headers,
        )
        assert config.status_code == 200

    async def test_manual_source_crud_and_collect_422(self, client, auth_headers):
        created = await client.post(
            "/api/v1/ab/sources",
            json={
                "source_code": "it_ab_manual",
                "source_name": "it_ab_合作台账源",
                "source_domain": "example.test",
                "adapter_type": "manual",
            },
            headers=auth_headers,
        )
        assert created.status_code == 201
        sid = created.json()["id"]
        # 合作源无采集适配器 -> 422
        collect = await client.post(f"/api/v1/ab/sources/{sid}/collect", headers=auth_headers)
        assert collect.status_code == 422
        deleted = await client.delete(f"/api/v1/ab/sources/{sid}", headers=auth_headers)
        assert deleted.status_code == 200

    async def test_catalog_endpoints(
        self, client, auth_headers, nullpool_factory, pg_session, ab_jobs
    ):
        await _create_source(pg_session, GB_SOURCE, "google_books", {"queries": ["it_ab_测试"]})
        payloads = {"librivox": [], "google_books": [_google_books_raw()], "open_library": []}
        await _collect(nullpool_factory, ab_jobs, payloads, [GB_SOURCE])

        books = await client.get(
            "/api/v1/ab/books", params={"q": "it_ab_采集书目"}, headers=auth_headers
        )
        assert books.status_code == 200
        assert books.json()["total"] >= 1
        book_id = books.json()["items"][0]["id"]
        detail = await client.get(f"/api/v1/ab/books/{book_id}", headers=auth_headers)
        assert detail.status_code == 200
        assert detail.json()["editions"][0]["isbn"] == "9787111123456"
        assert detail.json()["authors"][0]["name"] == "it_ab_作者丙"

        audiobooks = await client.get(
            "/api/v1/ab/audiobooks", params={"copyright_status": "UNKNOWN"}, headers=auth_headers
        )
        assert audiobooks.status_code == 200
        categories = await client.get("/api/v1/ab/categories", headers=auth_headers)
        assert categories.status_code == 200
        assert len(categories.json()) >= 12
        assert (await client.get("/api/v1/ab/authors", headers=auth_headers)).status_code == 200
        assert (await client.get("/api/v1/ab/publishers", headers=auth_headers)).status_code == 200
