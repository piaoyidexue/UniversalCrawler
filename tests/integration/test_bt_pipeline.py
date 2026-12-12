"""BT 采集->元数据->入库全管道集成测试（MockTransport + 假 fetcher，不出网）。

覆盖：RSS 采集去重、元数据任务入队、Worker 消费落库（文件清单/观测）、
失败重试与终态、合规封锁拦截、连续失败熔断、.torrent 直解免入队。
"""

import httpx
import pytest
from crawler.bt.bencode import bencode
from crawler.bt.collect_service import BtCollectService, register_magnet
from crawler.bt.magnet import TorrentFile, TorrentMeta, parse_magnet, parse_torrent
from crawler.bt.metadata_service import MetadataTimeoutError
from crawler.workers.bt_worker import BtWorker
from sqlalchemy import text

PREFIX = "it_bt"
HASH_B = "b" * 40


def _torrent_bytes() -> bytes:
    info = {
        b"name": b"it_bt album",
        b"piece length": 262144,
        b"pieces": b"\x01" * 20,
        b"files": [
            {b"path": [b"01.mp4"], b"length": 100},
            {b"path": [b"02.mp4"], b"length": 200},
        ],
    }
    return bencode({b"announce": b"udp://t:1/announce", b"info": info})


TORRENT = _torrent_bytes()
HASH_A = parse_torrent(TORRENT).info_hash_v1
MAGNET_A = f"magnet:?xt=urn:btih:{HASH_A}"
MAGNET_B = f"magnet:?xt=urn:btih:{HASH_B}"

RSS_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>it_bt feed</title>
<item><title>it_bt alpha</title><link>{MAGNET_A}</link></item>
<item><title>it_bt alpha dup</title><description>{MAGNET_A}</description></item>
<item><title>it_bt beta</title><link>{MAGNET_B}</link></item>
</channel></rss>"""


class FakeFetcher:
    """按 magnet 声明的哈希构造一致元数据（模拟 BEP 9 成功路径）。"""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def fetch(self, magnet_uri: str, timeout: float = 90.0):
        self.calls += 1
        if self.fail:
            raise MetadataTimeoutError("fake timeout")
        info = parse_magnet(magnet_uri)
        meta = TorrentMeta(
            name="it_bt fake name",
            info_hash_v1=info.info_hash_v1,
            info_hash_v2=info.info_hash_v2,
            total_size=300,
            piece_length=262144,
            files=[TorrentFile(0, "a.mp4", 100), TorrentFile(1, "b.mp4", 200)],
            trackers=["udp://t:1/announce"],
        )
        return meta, {"seeders": 3, "leechers": 2, "peer_count": 5}

    def close(self) -> None:
        pass


def _mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=RSS_XML)

    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
async def _park_ambient_tasks(nullpool_factory):
    """暂置环境中无关的在途任务（真实采集残留），避免占用 SKIP LOCKED 批次；测后恢复。"""
    async with nullpool_factory() as session:
        rows = (
            await session.execute(
                text("SELECT id, status FROM bt_metadata_task WHERE status IN ('pending', 'retry')")
            )
        ).fetchall()
        if rows:
            await session.execute(
                text("UPDATE bt_metadata_task SET status = 'running' WHERE id = ANY(:ids)"),
                {"ids": [r.id for r in rows]},
            )
            await session.commit()
    yield
    async with nullpool_factory() as session:
        for status in ("pending", "retry"):
            ids = [r.id for r in rows if r.status == status]
            if ids:
                await session.execute(
                    text(
                        "UPDATE bt_metadata_task SET status = :s "
                        "WHERE id = ANY(:ids) AND status = 'running'"
                    ),
                    {"s": status, "ids": ids},
                )
        await session.commit()


@pytest.fixture(autouse=True)
async def _bt_cleanup(nullpool_factory):
    yield
    async with nullpool_factory() as session:
        await session.execute(
            text("DELETE FROM bt_resource WHERE name LIKE :p OR info_hash_v1 IN (:a, :b)"),
            {"p": PREFIX + "%", "a": HASH_A, "b": HASH_B},
        )
        await session.execute(
            text("DELETE FROM bt_source WHERE source_code LIKE :p"), {"p": PREFIX + "%"}
        )
        await session.execute(text("DELETE FROM bt_collect_job WHERE trigger LIKE 'it_%'"))
        await session.commit()


@pytest.fixture
async def rss_source(nullpool_factory):
    async with nullpool_factory() as session:
        sid = (
            await session.execute(
                text(
                    "INSERT INTO bt_source (source_code, source_name, adapter_type, endpoint, "
                    "config, enabled) VALUES ('it_bt_rss', 'it_bt 测试源', 'rss', "
                    "'http://mock.test/feed', CAST(:cfg AS jsonb), TRUE) RETURNING id"
                ),
                {"cfg": '{"feed_url": "http://mock.test/feed"}'},
            )
        ).scalar_one()
        await session.commit()
    return sid


async def test_collect_dedup_and_enqueue(nullpool_factory, rss_source):
    svc = BtCollectService(session_factory=nullpool_factory, transport=_mock_transport())
    job_id = await svc.run_collect("it_test")
    async with nullpool_factory() as session:
        job = (
            await session.execute(
                text(
                    "SELECT status, found_count, new_count, skipped_count FROM bt_collect_job "
                    "WHERE id = :jid"
                ),
                {"jid": job_id},
            )
        ).fetchone()
        assert job.status == "success"
        assert job.found_count == 3
        assert job.new_count == 2  # 同哈希两条目去重
        assert job.skipped_count == 1
        tasks = (
            await session.execute(
                text("SELECT COUNT(*) FROM bt_metadata_task WHERE status = 'pending'")
            )
        ).scalar_one()
        assert tasks >= 2
        # 二次采集：全部已收录，无新增
        job2 = await svc.run_collect("it_test")
        row2 = (
            await session.execute(
                text("SELECT new_count FROM bt_collect_job WHERE id = :jid"), {"jid": job2}
            )
        ).fetchone()
        assert row2.new_count == 0


async def test_worker_metadata_pipeline(nullpool_factory, rss_source):
    svc = BtCollectService(session_factory=nullpool_factory, transport=_mock_transport())
    await svc.run_collect("it_test")
    fetcher = FakeFetcher()
    worker = BtWorker(session_factory=nullpool_factory, fetcher=fetcher)
    processed = await worker.process_batch()
    assert processed >= 2
    async with nullpool_factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT name, metadata_status, file_count, total_size, category, "
                    "alive_status, last_seeders FROM bt_resource WHERE info_hash_v1 IN (:a, :b)"
                ),
                {"a": HASH_A, "b": HASH_B},
            )
        ).fetchall()
        assert len(rows) == 2
        for row in rows:
            assert row.metadata_status == "ready"
            assert row.file_count == 2
            assert row.total_size == 300
            assert row.category == "视频"
            assert row.alive_status == "active"
            assert row.last_seeders == 3
        files = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM bt_resource_file f JOIN bt_resource r "
                    "ON r.id = f.resource_id WHERE r.info_hash_v1 IN (:a, :b)"
                ),
                {"a": HASH_A, "b": HASH_B},
            )
        ).scalar_one()
        assert files == 4
        observations = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM bt_resource_observation o JOIN bt_resource r "
                    "ON r.id = o.resource_id WHERE r.info_hash_v1 IN (:a, :b)"
                ),
                {"a": HASH_A, "b": HASH_B},
            )
        ).scalar_one()
        assert observations == 2
        active = (
            await session.execute(
                text(
                    "SELECT COUNT(*) FROM bt_metadata_task t JOIN bt_resource r "
                    "ON r.id = t.resource_id WHERE r.info_hash_v1 IN (:a, :b) "
                    "AND t.status <> 'completed'"
                ),
                {"a": HASH_A, "b": HASH_B},
            )
        ).scalar_one()
        assert active == 0


async def test_worker_retry_then_failed(nullpool_factory):
    async with nullpool_factory() as session:
        rid, _ = await register_magnet(session, MAGNET_B, raw_ref="it_bt")
        await session.commit()
    worker = BtWorker(
        session_factory=nullpool_factory, fetcher=FakeFetcher(fail=True), max_retries=1
    )
    await worker.process_batch()  # 第 1 次失败 -> retry
    async with nullpool_factory() as session:
        status = (
            await session.execute(
                text(
                    "SELECT t.status FROM bt_metadata_task t WHERE t.resource_id = :rid "
                    "ORDER BY t.id DESC LIMIT 1"
                ),
                {"rid": rid},
            )
        ).scalar_one()
        assert status == "retry"
    await worker.process_batch()  # 第 2 次失败 -> failed（重试耗尽）
    async with nullpool_factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT t.status, r.metadata_status FROM bt_metadata_task t "
                    "JOIN bt_resource r ON r.id = t.resource_id WHERE t.resource_id = :rid "
                    "ORDER BY t.id DESC LIMIT 1"
                ),
                {"rid": rid},
            )
        ).fetchone()
        assert row.status == "failed"
        assert row.metadata_status == "failed"
    # 换成功 fetcher 重跑：retry 复位后资源恢复 ready
    async with nullpool_factory() as session:
        await session.execute(
            text(
                "UPDATE bt_metadata_task SET status = 'retry', retry_count = 0 "
                "WHERE resource_id = :rid"
            ),
            {"rid": rid},
        )
        await session.commit()
    ok_worker = BtWorker(session_factory=nullpool_factory, fetcher=FakeFetcher())
    await ok_worker.process_batch()
    async with nullpool_factory() as session:
        meta = (
            await session.execute(
                text("SELECT metadata_status FROM bt_resource WHERE id = :rid"), {"rid": rid}
            )
        ).scalar_one()
        assert meta == "ready"


async def test_blocked_resource_skipped(nullpool_factory):
    async with nullpool_factory() as session:
        rid, _ = await register_magnet(session, MAGNET_B, raw_ref="it_bt")
        await session.execute(
            text("UPDATE bt_resource SET blocked = TRUE WHERE id = :rid"), {"rid": rid}
        )
        await session.commit()
    worker = BtWorker(session_factory=nullpool_factory, fetcher=FakeFetcher())
    await worker.process_batch()
    async with nullpool_factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT status, last_error FROM bt_metadata_task WHERE resource_id = :rid "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"rid": rid},
            )
        ).fetchone()
        assert row.status == "failed"
        assert row.last_error == "resource blocked"


async def test_collect_failure_circuit(nullpool_factory, monkeypatch):
    monkeypatch.setattr("crawler.core.config.settings.bt_collect_delay", 0.0)
    monkeypatch.setattr("crawler.core.config.settings.bt_collect_max_retries", 0)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("mock down", request=request)

    async with nullpool_factory() as session:
        sid = (
            await session.execute(
                text(
                    "INSERT INTO bt_source (source_code, source_name, adapter_type, endpoint, "
                    "config, enabled) VALUES ('it_bt_down', 'it_bt 故障源', 'rss', "
                    "'http://mock.test/feed', CAST(:cfg AS jsonb), TRUE) RETURNING id"
                ),
                {"cfg": '{"feed_url": "http://mock.test/feed"}'},
            )
        ).scalar_one()
        await session.commit()
    svc = BtCollectService(session_factory=nullpool_factory, transport=httpx.MockTransport(handler))
    for _ in range(3):
        await svc.run_collect("it_test")
    async with nullpool_factory() as session:
        row = (
            await session.execute(
                text("SELECT fail_streak, circuit_open_until FROM bt_source WHERE id = :sid"),
                {"sid": sid},
            )
        ).fetchone()
        assert row.fail_streak == 3
        assert row.circuit_open_until is not None


# ---- .torrent 直解链路（官方发行版 RSS 形态：免 DHT 直接 ready）----

RSS_TORRENT_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>it_bt torrent feed</title>
<item><title>it_bt torrent src</title><link>http://mock.test/f/it_bt.torrent</link></item>
</channel></rss>"""


def _torrent_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".torrent"):
            return httpx.Response(200, content=TORRENT)
        return httpx.Response(200, text=RSS_TORRENT_XML)

    return httpx.MockTransport(handler)


async def test_collect_torrent_url_direct_ready(nullpool_factory):
    async with nullpool_factory() as session:
        sid = (
            await session.execute(
                text(
                    "INSERT INTO bt_source (source_code, source_name, adapter_type, endpoint, "
                    "config, enabled) VALUES ('it_bt_tsrc', 'it_bt 直解源', 'rss', "
                    "'http://mock.test/feed', CAST(:cfg AS jsonb), TRUE) RETURNING id"
                ),
                {"cfg": '{"feed_url": "http://mock.test/feed"}'},
            )
        ).scalar_one()
        await session.commit()
    svc = BtCollectService(session_factory=nullpool_factory, transport=_torrent_transport())
    job_id = await svc.run_collect("it_test")
    async with nullpool_factory() as session:
        job = (
            await session.execute(
                text("SELECT status, found_count, new_count FROM bt_collect_job WHERE id = :jid"),
                {"jid": job_id},
            )
        ).fetchone()
        assert job.status == "success"
        assert job.found_count == 1
        assert job.new_count == 1
        row = (
            await session.execute(
                text(
                    "SELECT id, name, metadata_status, file_count, total_size, category, "
                    "alive_status, last_observed_at FROM bt_resource WHERE info_hash_v1 = :h"
                ),
                {"h": HASH_A},
            )
        ).fetchone()
        # .torrent 直解：直接 ready，无 Peer 观测（alive 保持 unknown）
        assert row.metadata_status == "ready"
        assert row.file_count == 2
        assert row.total_size == 300
        assert row.category == "视频"
        assert row.alive_status == "unknown"
        assert row.last_observed_at is None
        files = (
            await session.execute(
                text("SELECT COUNT(*) FROM bt_resource_file WHERE resource_id = :rid"),
                {"rid": row.id},
            )
        ).scalar_one()
        assert files == 2
        tasks = (
            await session.execute(
                text("SELECT COUNT(*) FROM bt_metadata_task WHERE resource_id = :rid"),
                {"rid": row.id},
            )
        ).scalar_one()
        assert tasks == 0  # 免入队
        observations = (
            await session.execute(
                text("SELECT COUNT(*) FROM bt_resource_observation WHERE resource_id = :rid"),
                {"rid": row.id},
            )
        ).scalar_one()
        assert observations == 0
        # 来源溯源指向直解源
        src = (
            await session.execute(
                text("SELECT source_id FROM bt_resource_source WHERE resource_id = :rid"),
                {"rid": row.id},
            )
        ).scalar_one()
        assert src == sid
    # 二次采集：同哈希去重，无新增
    job2 = await svc.run_collect("it_test")
    async with nullpool_factory() as session:
        row2 = (
            await session.execute(
                text("SELECT new_count, skipped_count FROM bt_collect_job WHERE id = :jid"),
                {"jid": job2},
            )
        ).fetchone()
        assert row2.new_count == 0
        assert row2.skipped_count == 1
