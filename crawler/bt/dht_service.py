"""DHT 网络观测服务（BEP 5 节点发现 + BEP 51 InfoHash 采样）。

链路：libtorrent 常驻 DHT 会话 bootstrap -> dht_live_nodes 观测路由表邻居
    -> 对到期节点 dht_sample_infohashes 采样 -> 节点/样本/留痕三表落库
    -> 尊重节点 interval、超时指数退避、留痕定期清理、节点预算裁剪。

合规边界：不伪造 Node ID、不批量虚构身份；请求间隔受 dht_request_delay_ms
约束；不支持 BEP 51 的节点仅标记统计性 no 并退避，不视为"没有资源"。

运行：常驻 `python -m crawler.workers.dht_worker`；API 手动触发 run_cycle(force=True)。
探测核心 _probe_round 为同步 libtorrent 调用，经 asyncio.to_thread 与 DB 异步落库分离。
"""

import asyncio
import datetime as dt
import logging
import time
import warnings

import libtorrent as lt
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from crawler.bt import dht
from crawler.bt.constants import (
    COLLECT_USER_AGENT,
    DHT_BOOTSTRAP_WAIT_SECONDS,
    DHT_LIVE_NODES_ROUNDS,
    DHT_OBSERVATION_RETENTION_DAYS,
    DHT_REQUEST_TIMEOUT_SECONDS,
    DHT_SUPPORT_NO,
    DHT_SUPPORT_YES,
    DHT_TIMEOUT_MARK_NO,
)
from crawler.bt.models import BtDhtInfohash, BtDhtNode, BtDhtObservation
from crawler.core.config import settings
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)


class DhtBusyError(RuntimeError):
    """观测循环已在途（手动触发重叠）。"""


class DhtObserver:
    """DHT 观测编排：session_factory / lt 会话可注入（测试不出网）。"""

    def __init__(self, session_factory=None, lt_session=None) -> None:
        self._session_factory = session_factory or default_session_factory
        self._lt = lt_session
        self._lock = asyncio.Lock()
        self._running = False
        self._bootstrapped = False

    @property
    def is_running(self) -> bool:
        return self._running

    # ---- 配置 ----

    async def read_config(self) -> dict | None:
        async with self._session_factory() as session:
            row = (await session.execute(text("SELECT * FROM bt_config WHERE id = 1"))).fetchone()
        return dict(row._mapping) if row is not None else None

    # ---- libtorrent 会话与探测（同步，跑在线程里）----

    def _ensure_lt(self, bootstrap_nodes: str) -> lt.session:
        if self._lt is None:
            self._lt = lt.session(
                {
                    "user_agent": COLLECT_USER_AGENT,
                    "alert_mask": lt.alert.category_t.error_notification
                    | lt.alert.category_t.status_notification
                    | lt.alert.category_t.dht_notification,
                    "listen_interfaces": settings.bt_listen_interfaces,
                    "enable_dht": True,
                    "dht_bootstrap_nodes": bootstrap_nodes,
                }
            )
        return self._lt

    def _drain(self, session: lt.session, seconds: float, sink: dict) -> None:
        """pop 全部 alert：live_nodes 归入节点发现，sample 归入采样结果（按 endpoint 匹配）。"""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            session.wait_for_alert(200)  # 绑定签名为 int 毫秒（非秒）
            for alert in session.pop_alerts():
                if isinstance(alert, lt.dht_bootstrap_alert):
                    self._bootstrapped = True
                elif isinstance(alert, lt.dht_live_nodes_alert):
                    sink["nodes"].extend(dht.nodes_from_alert(alert))
                elif isinstance(alert, lt.dht_sample_infohashes_alert):
                    ip, port = dht.endpoint_parts(alert.endpoint)
                    sink["samples"].append(
                        {
                            "ip": ip,
                            "port": port,
                            "interval": dht.interval_seconds(alert.interval),
                            "num": int(alert.num_infohashes),
                            "hashes": dht.samples_from_alert(alert),
                            "nodes": dht.nodes_from_alert(alert),
                        }
                    )

    def _probe_round(self, targets: list[tuple[int, str, int]], cfg: dict) -> dict:
        """同步探测一轮：路由表观测 + 逐节点 BEP 51 采样。返回原始结果（不含 DB id 关联）。"""
        session = self._ensure_lt(cfg["dht_bootstrap_nodes"])
        sink: dict = {"nodes": [], "samples": []}
        delay = max(cfg["dht_request_delay_ms"], 50) / 1000.0
        if not self._bootstrapped:
            self._drain(session, DHT_BOOTSTRAP_WAIT_SECONDS, sink)
        # 路由表观测（find_node 式节点发现，非资源发现）
        for _ in range(DHT_LIVE_NODES_ROUNDS):
            session.dht_live_nodes(lt.sha1_hash(dht.random_target()))
            time.sleep(delay)
        self._drain(session, 2.0, sink)
        # 兜底：部分构建 dht_live_nodes 恒返回 0，改读 dht_state 路由表快照
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                state = session.dht_state()
            sink["nodes"].extend(dht.nodes_from_state(state))
        except Exception:  # dht_state 已弃用，未来版本可能移除
            logger.debug("dht_state snapshot unavailable", exc_info=True)
        # 逐节点采样：尊重速率上限；超时记 timeouts（由落库阶段退避）
        timeouts: list[tuple[int, str, int]] = []
        for db_id, ip, port in targets:
            before = len(sink["samples"])
            session.dht_sample_infohashes((ip, port), lt.sha1_hash(dht.random_target()))
            deadline = time.monotonic() + DHT_REQUEST_TIMEOUT_SECONDS
            matched = False
            while time.monotonic() < deadline and not matched:
                self._drain(session, 0.3, sink)
                matched = any(s["ip"] == ip and s["port"] == port for s in sink["samples"][before:])
            if not matched:
                timeouts.append((db_id, ip, port))
            time.sleep(delay)
        self._drain(session, 0.5, sink)
        return {"nodes": sink["nodes"], "samples": sink["samples"], "timeouts": timeouts}

    # ---- 落库 ----

    async def _upsert_nodes(self, session, nodes: list[tuple[str | None, str, int]]) -> None:
        for node_id, ip, port in nodes:
            stmt = pg_insert(BtDhtNode).values(node_id=node_id, ip=ip, port=port)
            await session.execute(
                stmt.on_conflict_do_update(
                    constraint="uk_bt_dht_node_endpoint",
                    set_={
                        "last_seen_at": dt.datetime.now(dt.UTC),
                        "updated_at": dt.datetime.now(dt.UTC),
                        # Node ID 学到后回填，不覆盖已有值
                        "node_id": text("COALESCE(bt_dht_node.node_id, EXCLUDED.node_id)"),
                    },
                )
            )

    async def _node_id_by_endpoint(self, session, ip: str, port: int) -> int | None:
        row = (
            await session.execute(
                text("SELECT id FROM bt_dht_node WHERE ip = :ip AND port = :port"),
                {"ip": ip, "port": port},
            )
        ).fetchone()
        return row.id if row is not None else None

    async def _persist(self, report: dict, cfg: dict) -> dict:
        now = dt.datetime.now(dt.UTC)
        new_hashes = 0
        observations = 0
        async with self._session_factory() as session:
            # 节点发现：路由表邻居 + 采样响应方 + 响应携带的邻居
            discovered = list(report["nodes"])
            for sample in report["samples"]:
                discovered.append((None, sample["ip"], sample["port"]))
                discovered.extend(sample["nodes"])
            await self._upsert_nodes(session, discovered)

            for sample in report["samples"]:
                node_db_id = await self._node_id_by_endpoint(session, sample["ip"], sample["port"])
                if node_db_id is None:
                    continue
                interval = dht.clamp_sample_interval(sample["interval"])
                await session.execute(
                    text(
                        "UPDATE bt_dht_node SET bep51_support = :yes, timeout_streak = 0, "
                        "sample_count = sample_count + 1, hash_yield = hash_yield + :yield, "
                        "num_infohashes = :num, sample_interval_seconds = :interval, "
                        "last_sample_at = :now, next_sample_at = :next, last_seen_at = :now, "
                        "updated_at = :now WHERE id = :nid"
                    ),
                    {
                        "yes": DHT_SUPPORT_YES,
                        "yield": len(sample["hashes"]),
                        "num": sample["num"],
                        "interval": interval,
                        "now": now,
                        "next": now + dt.timedelta(seconds=interval),
                        "nid": node_db_id,
                    },
                )
                for h in sample["hashes"]:
                    inserted = (
                        await session.execute(
                            pg_insert(BtDhtInfohash)
                            .values(info_hash=h)
                            .on_conflict_do_nothing(constraint="uk_bt_dht_infohash")
                            .returning(BtDhtInfohash.id)
                        )
                    ).fetchone()
                    if inserted is not None:
                        new_hashes += 1  # 新样本默认 seen_count=1，不重复累加
                    else:
                        await session.execute(
                            text(
                                "UPDATE bt_dht_infohash SET seen_count = seen_count + 1, "
                                "last_seen_at = :now WHERE info_hash = :h"
                            ),
                            {"now": now, "h": h},
                        )
                    await session.execute(
                        pg_insert(BtDhtObservation).values(
                            info_hash=h, node_id=node_db_id, num_at_sample=sample["num"]
                        )
                    )
                    observations += 1
                # 不同节点观测数回填（覆盖率分析依据）
                await session.execute(
                    text(
                        "UPDATE bt_dht_infohash i SET node_count = "
                        "(SELECT COUNT(DISTINCT node_id) FROM bt_dht_observation o "
                        "WHERE o.info_hash = i.info_hash) "
                        "WHERE i.info_hash = ANY(:hashes)"
                    ),
                    {"hashes": sample["hashes"] or [""]},
                )

            for db_id, _ip, _port in report["timeouts"]:
                row = (
                    await session.execute(
                        text(
                            "SELECT timeout_streak, bep51_support FROM bt_dht_node WHERE id = :nid"
                        ),
                        {"nid": db_id},
                    )
                ).fetchone()
                if row is None:
                    continue
                streak = int(row.timeout_streak) + 1
                support = (
                    DHT_SUPPORT_NO
                    if (streak >= DHT_TIMEOUT_MARK_NO and row.bep51_support != DHT_SUPPORT_YES)
                    else row.bep51_support
                )
                await session.execute(
                    text(
                        "UPDATE bt_dht_node SET timeout_streak = :streak, "
                        "bep51_support = :support, "
                        "last_sample_at = :now, next_sample_at = :next, updated_at = :now "
                        "WHERE id = :nid"
                    ),
                    {
                        "streak": streak,
                        "support": support,
                        "now": now,
                        "next": now + dt.timedelta(seconds=dht.timeout_backoff_seconds(streak)),
                        "nid": db_id,
                    },
                )

            # 留痕保留期清理（interval 字面量内联：asyncpg 不支持参数化 interval）
            await session.execute(
                text(
                    "DELETE FROM bt_dht_observation "
                    f"WHERE observed_at < NOW() - INTERVAL '{DHT_OBSERVATION_RETENTION_DAYS} days'"
                )
            )
            # 节点预算裁剪：淘汰最久未见的节点（观测留痕级联清理）
            budget = int(cfg["dht_node_budget"])
            await session.execute(
                text(
                    "DELETE FROM bt_dht_node WHERE id IN (SELECT id FROM bt_dht_node "
                    "ORDER BY last_seen_at ASC LIMIT GREATEST("
                    "(SELECT COUNT(*) FROM bt_dht_node) - :budget, 0))"
                ),
                {"budget": budget},
            )
            await session.execute(
                text("UPDATE bt_config SET last_dht_run_at = :now WHERE id = 1"), {"now": now}
            )
            await session.commit()
        return {
            "nodes_discovered": len(discovered),
            "samples_ok": len(report["samples"]),
            "timeouts": len(report["timeouts"]),
            "new_hashes": new_hashes,
            "observations": observations,
        }

    # ---- 编排 ----

    async def _select_due(self, batch: int) -> list[tuple[int, str, int]]:
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, ip, port FROM bt_dht_node "
                        "WHERE bep51_support <> :no "
                        "AND (next_sample_at IS NULL OR next_sample_at <= NOW()) "
                        "ORDER BY last_sample_at ASC NULLS FIRST, id LIMIT :limit"
                    ),
                    {"no": DHT_SUPPORT_NO, "limit": batch},
                )
            ).fetchall()
        return [(r.id, r.ip, r.port) for r in rows]

    async def _seed_bootstrap(self, cfg: dict) -> None:
        """节点表为空时把 bootstrap 路由器登记为待探测节点（DNS 解析放线程）。"""
        async with self._session_factory() as session:
            count = (await session.execute(text("SELECT COUNT(*) FROM bt_dht_node"))).scalar_one()
            if count > 0:
                return
            pairs = dht.parse_bootstrap_nodes(cfg["dht_bootstrap_nodes"])
            resolved = await asyncio.to_thread(
                lambda: [p for p in (dht.resolve_bootstrap(h, pt) for h, pt in pairs) if p]
            )
            for ip, port in resolved:
                await session.execute(
                    pg_insert(BtDhtNode)
                    .values(ip=ip, port=port)
                    .on_conflict_do_nothing(constraint="uk_bt_dht_node_endpoint")
                )
            await session.commit()

    async def run_cycle(self, force: bool = False) -> dict | None:
        """执行一轮观测；未启用且非 force 时返回 None（worker 空转）。"""
        if self._running:
            raise DhtBusyError("dht observation already running")
        async with self._lock:
            self._running = True
        try:
            cfg = await self.read_config()
            if cfg is None or (not force and not cfg["dht_enabled"]):
                return None
            await self._seed_bootstrap(cfg)
            targets = await self._select_due(int(cfg["dht_sample_batch"]))
            report = await asyncio.to_thread(self._probe_round, targets, cfg)
            summary = await self._persist(report, cfg)
            logger.info("DHT cycle done: %s", summary)
            return summary
        finally:
            self._running = False

    async def sample_node(self, node_db_id: int) -> dict:
        """手动单节点立即采样（忽略 next_sample_at，仍受速率与退避约束之外的显式操作）。"""
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text("SELECT id, ip, port FROM bt_dht_node WHERE id = :nid"),
                    {"nid": node_db_id},
                )
            ).fetchone()
        if row is None:
            raise ValueError("node not found")
        cfg = await self.read_config()
        if cfg is None:
            raise ValueError("config not initialized")
        report = await asyncio.to_thread(self._probe_round, [(row.id, row.ip, row.port)], cfg)
        return await self._persist(report, cfg)

    def close(self) -> None:
        self._lt = None


observer = DhtObserver()
