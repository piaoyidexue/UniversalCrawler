"""有声书分类管理 + 音频资产/播放链路集成测试。

- 真实 PG + NullPool 注入 + ASGI 直驱；音频上传真实写 MinIO（cleanup_keys 登记自清理）；
- 测试数据统一 it_abp_ 前缀（书目/有声书/合同/出版社/分类），测试后自清理；
- 不触碰 gaokao/crawl 既有表数据与真实 ab 数据。
"""

import datetime as dt
import hashlib
import io
import wave

import pytest
from crawler.api.app import app
from crawler.api.routers.audiobook.player import create_play_token
from crawler.audiobook.license_service import review_service
from crawler.core.config import settings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

TODAY = dt.date.today()


def _wav_bytes(seconds: float = 0.5, framerate: int = 8000) -> bytes:
    """生成小段静音 WAV（真实可解码音频，供上传与取流断言）。"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(framerate)
        w.writeframes(b"\x00\x00" * int(seconds * framerate))
    return buf.getvalue()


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
async def _ab_player_cleanup(nullpool_factory):
    """测试后清理 it_abp_ 前缀数据（资产按 storage_key 中的有声书 id 归属删除）。"""
    yield
    ab_ids = "(SELECT id FROM ab_audiobook WHERE external_id LIKE 'it_abp_%')"
    contract_ids = "(SELECT id FROM ab_license_contract WHERE contract_no LIKE 'it_abp_%')"
    async with nullpool_factory() as session:
        for sql in (
            f"DELETE FROM ab_review_log WHERE audiobook_id IN {ab_ids}",
            f"DELETE FROM ab_license_scope WHERE contract_id IN {contract_ids}",
            "DELETE FROM ab_license_contract WHERE contract_no LIKE 'it_abp_%'",
            f"DELETE FROM ab_audio_chapter WHERE audiobook_id IN {ab_ids}",
            # storage_key 形如 ab/audio/{aid}/{cid}/{uuid}.{ext}
            "DELETE FROM ab_audio_asset WHERE split_part(storage_key, '/', 3) IN "
            "(SELECT id::text FROM ab_audiobook WHERE external_id LIKE 'it_abp_%')",
            "DELETE FROM ab_audiobook WHERE external_id LIKE 'it_abp_%'",
            "DELETE FROM ab_book WHERE title LIKE 'it_abp_%'",
            "DELETE FROM ab_publisher WHERE name LIKE 'it_abp_%'",
            # 分类自引用 FK：先删子级再删顶级（测试树深度 <= 2）
            "DELETE FROM ab_category WHERE name LIKE 'it_abp_%' AND parent_id IS NOT NULL",
            "DELETE FROM ab_category WHERE name LIKE 'it_abp_%'",
        ):
            await session.execute(text(sql))
        await session.commit()


@pytest.fixture
async def ab_data(pg_session):
    """直插书目 + 有声书 + 两章（第二章无音频），返回 id 映射。"""
    book_id = (
        await pg_session.execute(
            text(
                "INSERT INTO ab_book (book_code, title, language) "
                "VALUES ('it_abp_bk1', 'it_abp_播放书', 'zh') RETURNING id"
            )
        )
    ).scalar_one()
    aid = (
        await pg_session.execute(
            text(
                "INSERT INTO ab_audiobook (book_id, title, external_id, chapter_count) "
                "VALUES (:bid, 'it_abp_播放有声书', 'it_abp_ab1', 2) RETURNING id"
            ),
            {"bid": book_id},
        )
    ).scalar_one()
    chapter_ids = []
    for no in (1, 2):
        cid = (
            await pg_session.execute(
                text(
                    "INSERT INTO ab_audio_chapter (audiobook_id, chapter_no, title, sort_order) "
                    "VALUES (:aid, :no, :title, :no) RETURNING id"
                ),
                {"aid": aid, "no": no, "title": f"it_abp_第{no}章"},
            )
        ).scalar_one()
        chapter_ids.append(cid)
    await pg_session.commit()
    return {"book_id": book_id, "aid": aid, "ch1": chapter_ids[0], "ch2": chapter_ids[1]}


async def _upload(client, auth_headers, aid, cid, data: bytes, name="test.wav"):
    return await client.post(
        f"/api/v1/ab/audiobooks/{aid}/chapters/{cid}/asset",
        files={"file": (name, data, "audio/wav")},
        data={"duration_seconds": "1"},
        headers=auth_headers,
    )


async def _grant_and_publish(pg_session, aid: int) -> int:
    """建出版社/合同/stream scope 并审核发布（服务层直调），返回 scope_id。"""
    licensor_id = (
        await pg_session.execute(
            text("INSERT INTO ab_publisher (name) VALUES ('it_abp_版权方') RETURNING id")
        )
    ).scalar_one()
    contract_id = (
        await pg_session.execute(
            text(
                "INSERT INTO ab_license_contract "
                "(contract_no, licensor_id, start_date, end_date, territory, status) "
                "VALUES ('it_abp_C1', :lid, :start, :end, CAST('[\"CN\"]' AS jsonb), "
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
    return scope_id


class TestCategoryCrud:
    async def test_crud_guards_and_book_assign(self, client, auth_headers, ab_data):
        base = "/api/v1/ab/categories"
        root = await client.post(base, json={"name": "it_abp_根分类"}, headers=auth_headers)
        assert root.status_code == 201, root.text
        root_id = root.json()["id"]
        # 重名 409
        dup = await client.post(base, json={"name": "it_abp_根分类"}, headers=auth_headers)
        assert dup.status_code == 409
        # 父级不存在 422
        bad_parent = await client.post(
            base, json={"name": "it_abp_子分类", "parent_id": 99999999}, headers=auth_headers
        )
        assert bad_parent.status_code == 422
        child = await client.post(
            base, json={"name": "it_abp_子分类", "parent_id": root_id}, headers=auth_headers
        )
        assert child.status_code == 201
        child_id = child.json()["id"]

        # 环检测：父级为自身 / 后代均 422
        assert (
            await client.put(
                f"{base}/{child_id}", json={"parent_id": child_id}, headers=auth_headers
            )
        ).status_code == 422
        assert (
            await client.put(
                f"{base}/{root_id}", json={"parent_id": child_id}, headers=auth_headers
            )
        ).status_code == 422
        # 改名撞重名 409
        assert (
            await client.put(
                f"{base}/{child_id}", json={"name": "it_abp_根分类"}, headers=auth_headers
            )
        ).status_code == 409
        # 有子分类不可删 409
        assert (await client.delete(f"{base}/{root_id}", headers=auth_headers)).status_code == 409

        # 书籍归类：书不存在 404 / 分类不存在 422 / 正常归类
        bid = ab_data["book_id"]
        assert (
            await client.put(
                "/api/v1/ab/books/99999999/category",
                json={"category_id": child_id},
                headers=auth_headers,
            )
        ).status_code == 404
        assert (
            await client.put(
                f"/api/v1/ab/books/{bid}/category",
                json={"category_id": 99999999},
                headers=auth_headers,
            )
        ).status_code == 422
        assert (
            await client.put(
                f"/api/v1/ab/books/{bid}/category",
                json={"category_id": child_id},
                headers=auth_headers,
            )
        ).status_code == 200
        # 有书籍引用不可删 409
        assert (await client.delete(f"{base}/{child_id}", headers=auth_headers)).status_code == 409
        # 取消归类后可删
        assert (
            await client.put(
                f"/api/v1/ab/books/{bid}/category",
                json={"category_id": None},
                headers=auth_headers,
            )
        ).status_code == 200

        # clear_parent 移回顶级；排序更新
        moved = await client.put(
            f"{base}/{child_id}",
            json={"clear_parent": True, "sort_order": 5},
            headers=auth_headers,
        )
        assert moved.status_code == 200
        assert moved.json()["parent_id"] is None
        assert moved.json()["sort_order"] == 5
        assert (await client.delete(f"{base}/{child_id}", headers=auth_headers)).status_code == 200
        assert (await client.delete(f"{base}/{root_id}", headers=auth_headers)).status_code == 200
        # 删除不存在的分类 404
        assert (await client.delete(f"{base}/{root_id}", headers=auth_headers)).status_code == 404


class TestAssetUpload:
    async def test_upload_bind_list_delete_guard(
        self, client, auth_headers, pg_session, ab_data, cleanup_keys
    ):
        aid, ch1 = ab_data["aid"], ab_data["ch1"]
        data = _wav_bytes()
        resp = await _upload(client, auth_headers, aid, ch1, data)
        assert resp.status_code == 201, resp.text
        asset = resp.json()
        cleanup_keys.append(asset["storage_key"])
        assert asset["file_size"] == len(data)
        assert asset["checksum"] == hashlib.sha256(data).hexdigest()
        assert asset["processing_status"] == 1
        assert asset["storage_key"].startswith(f"ab/audio/{aid}/{ch1}/")
        assert asset["chapter_id"] == ch1

        # 章节已绑定
        chapters = await client.get(f"/api/v1/ab/audiobooks/{aid}/chapters", headers=auth_headers)
        bound = {c["id"]: c["asset_id"] for c in chapters.json()}
        assert bound[ch1] == asset["id"]
        assert bound[ab_data["ch2"]] is None

        # 资产列表含绑定章节信息
        assets = await client.get(f"/api/v1/ab/audiobooks/{aid}/assets", headers=auth_headers)
        assert assets.status_code == 200
        row = next(a for a in assets.json() if a["id"] == asset["id"])
        assert row["chapter_no"] == 1

        # 白名单外扩展名 422 / 空文件 422 / 章节不属于该书 404
        assert (
            await _upload(client, auth_headers, aid, ch1, b"not audio", name="evil.txt")
        ).status_code == 422
        assert (await _upload(client, auth_headers, aid, ch1, b"")).status_code == 422
        assert (await _upload(client, auth_headers, aid, 99999999, data)).status_code == 404

        # 被章节绑定不可删 409
        assert (
            await client.delete(f"/api/v1/ab/assets/{asset['id']}", headers=auth_headers)
        ).status_code == 409
        # 解绑后可删（MinIO 对象 + 资产行）
        await pg_session.execute(
            text("UPDATE ab_audio_chapter SET asset_id = NULL WHERE id = :cid"), {"cid": ch1}
        )
        await pg_session.commit()
        assert (
            await client.delete(f"/api/v1/ab/assets/{asset['id']}", headers=auth_headers)
        ).status_code == 200
        remaining = (
            await pg_session.execute(
                text("SELECT COUNT(*) FROM ab_audio_asset WHERE id = :aid"),
                {"aid": asset["id"]},
            )
        ).scalar_one()
        assert remaining == 0


class TestPlayChain:
    async def test_token_and_stream_full_chain(
        self, client, auth_headers, pg_session, ab_data, cleanup_keys
    ):
        aid, ch1, ch2 = ab_data["aid"], ab_data["ch1"], ab_data["ch2"]
        data = _wav_bytes()
        resp = await _upload(client, auth_headers, aid, ch1, data)
        assert resp.status_code == 201
        cleanup_keys.append(resp.json()["storage_key"])
        token_base = f"/api/v1/ab/audiobooks/{aid}/play-token"

        # UNKNOWN 未发布：拒绝 403 + 结构化 reasons
        denied = await client.post(token_base, json={}, headers=auth_headers)
        assert denied.status_code == 403
        assert denied.json()["code"] == "LICENSE_DENIED"
        assert denied.json()["detail"]["reasons"]

        # 合同/scope/审核/发布全链路
        scope_id = await _grant_and_publish(pg_session, aid)

        issued = await client.post(token_base, json={"chapter_id": ch1}, headers=auth_headers)
        assert issued.status_code == 200, issued.text
        token = issued.json()["token"]

        # 取流：无 Bearer，仅 query token；全量 200
        stream = await client.get(f"/api/v1/ab/audio/{ch1}", params={"token": token})
        assert stream.status_code == 200
        assert stream.headers["content-type"].startswith("audio/wav")
        assert stream.headers["accept-ranges"] == "bytes"
        assert stream.content == data

        # Range：闭区间 / 开区间 / 后缀区间 -> 206
        part = await client.get(
            f"/api/v1/ab/audio/{ch1}",
            params={"token": token},
            headers={"Range": "bytes=0-99"},
        )
        assert part.status_code == 206
        assert part.headers["content-range"] == f"bytes 0-99/{len(data)}"
        assert part.content == data[:100]
        tail = await client.get(
            f"/api/v1/ab/audio/{ch1}",
            params={"token": token},
            headers={"Range": "bytes=-50"},
        )
        assert tail.status_code == 206
        assert tail.content == data[-50:]

        # 坏 token 401；他人书的 token 403；无资产章节 404
        assert (
            await client.get(f"/api/v1/ab/audio/{ch1}", params={"token": "x" * 32})
        ).status_code == 401
        other_token, _ = create_play_token("admin", aid + 999999, "CN")
        assert (
            await client.get(f"/api/v1/ab/audio/{ch1}", params={"token": other_token})
        ).status_code == 403
        assert (
            await client.get(f"/api/v1/ab/audio/{ch2}", params={"token": token})
        ).status_code == 404

        # 红线：撤销授权后，已签发且未过期的 token 取流立即 403（取流复核）
        await pg_session.execute(
            text("UPDATE ab_license_scope SET status = 'revoked' WHERE id = :sid"),
            {"sid": scope_id},
        )
        await pg_session.commit()
        revoked = await client.get(f"/api/v1/ab/audio/{ch1}", params={"token": token})
        assert revoked.status_code == 403
        assert revoked.json()["detail"]["reasons"]
        # 重新签发也拒绝
        assert (await client.post(token_base, json={}, headers=auth_headers)).status_code == 403

    async def test_stream_requires_token_and_chapter(self, client, ab_data):
        # 缺 token 参数 422（Query 必填）；章节不存在 404（带合法 token）
        assert (await client.get(f"/api/v1/ab/audio/{ab_data['ch1']}")).status_code == 422
        token, _ = create_play_token("admin", ab_data["aid"], "CN")
        assert (
            await client.get("/api/v1/ab/audio/99999999", params={"token": token})
        ).status_code == 404
