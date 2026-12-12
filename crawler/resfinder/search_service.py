"""资源发现搜索引擎：离线 trgm 检索 + 实时插件并发聚合 → 合并去重排序缓存。

- 离线：title_norm ILIKE + pg_trgm similarity，platform/category/alive 过滤，blocked 排除；
- 实时：enabled netdisk_search 插件并发（per-plugin 超时 + fail_streak 熔断，
  realtime_enabled 总开关），失败计入熔断（与采集共用 mark_source_result）；
- 合并：fingerprint 去重（离线行优先保留 id），排序 alive > quality_score > 新鲜度 > source_count；
- 缓存：res_search_cache TTL 5 分钟（query_hash 含过滤条件）。
"""

import asyncio
import datetime as dt
import hashlib
import json
import logging

import httpx
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from crawler.resfinder import linkparse
from crawler.resfinder.adapters.netdisk_search import NetdiskSearchAdapter
from crawler.resfinder.collect_service import mark_source_result
from crawler.resfinder.constants import (
    ADAPTER_NETDISK_SEARCH,
    ALIVE_ALIVE,
    ALIVE_DEAD,
    SEARCH_CACHE_TTL_SECONDS,
)
from crawler.resfinder.models import ResSearchCache
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

_ALIVE_ORDER = {ALIVE_ALIVE: 0, "unknown": 1, ALIVE_DEAD: 2}

_OFFLINE_COLUMNS = (
    "id, fingerprint, title, platform, share_url, access_code, category, "
    "quality_score, alive_status, publish_time, last_seen_at, source_count"
)


def _row_to_item(row: dict, origin: str = "offline") -> dict:
    return {
        "id": row.get("id"),
        "fingerprint": row["fingerprint"],
        "title": row["title"],
        "platform": row["platform"],
        "share_url": row["share_url"],
        "access_code": row.get("access_code"),
        "category": row["category"],
        "quality_score": row.get("quality_score", 0),
        "alive_status": row.get("alive_status", "unknown"),
        "publish_time": row["publish_time"].isoformat() if row.get("publish_time") else None,
        "last_seen_at": row["last_seen_at"].isoformat() if row.get("last_seen_at") else None,
        "source_count": row.get("source_count", 1),
        "origin": origin,
    }


def _sort_items(items: list[dict]) -> list[dict]:
    """alive 优先 > quality_score 高 > 新鲜度新 > source_count 多。"""
    return sorted(
        items,
        key=lambda it: (
            _ALIVE_ORDER.get(it["alive_status"], 1),
            -it["quality_score"],
            _neg_iso(it.get("publish_time") or it.get("last_seen_at")),
            -it["source_count"],
        ),
    )


def _neg_iso(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return -dt.datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


class ResSearchService:
    """session_factory / transport 可注入（测试 NullPool + MockTransport）。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._session_factory = session_factory or default_session_factory
        self._transport = transport

    async def search(
        self,
        query: str,
        platform: str | None = None,
        category: str | None = None,
        alive: str | None = None,
        limit: int = 50,
        realtime: bool | None = None,
        use_cache: bool = True,
    ) -> dict:
        query = query.strip()
        if not query:
            return {"items": [], "total": 0, "cached": False, "realtime_used": False}
        key = json.dumps(
            [query.lower(), platform, category, alive, realtime, limit], ensure_ascii=False
        )
        query_hash = hashlib.sha256(key.encode()).hexdigest()
        if use_cache:
            cached = await self._cache_get(query_hash)
            if cached is not None:
                return {**cached, "cached": True}

        offline = await self._search_offline(query, platform, category, alive, limit=100)
        merged: dict[str, dict] = {row["fingerprint"]: _row_to_item(row) for row in offline}

        realtime_used = False
        plugins_ok = plugins_failed = 0
        config = await self._config()
        do_realtime = config["realtime_enabled"] if realtime is None else realtime
        if do_realtime:
            realtime_used = True
            results, plugins_ok, plugins_failed = await self._search_realtime(
                query, config["plugin_timeout_ms"]
            )
            for res in results:
                if platform and res.platform != platform:
                    continue
                if category and res.category != category:
                    continue
                if alive and alive != "unknown":
                    continue  # 实时结果未探活，alive 过滤时不混入
                fp = res.fingerprint
                if fp in merged:
                    merged[fp]["origin"] = "both"
                    continue
                merged[fp] = _row_to_item(
                    {
                        "id": None,
                        "fingerprint": fp,
                        "title": res.title,
                        "platform": res.platform,
                        "share_url": res.share_url,
                        "access_code": res.access_code,
                        "category": res.category,
                        "quality_score": linkparse.quality_score(
                            res.title, res.access_code, res.platform, 1, res.publish_time
                        ),
                        "alive_status": "unknown",
                        "publish_time": res.publish_time,
                        "last_seen_at": None,
                        "source_count": 1,
                    },
                    origin="realtime",
                )
        items = _sort_items(list(merged.values()))[:limit]
        result = {
            "items": items,
            "total": len(items),
            "cached": False,
            "realtime_used": realtime_used,
            "plugins_ok": plugins_ok,
            "plugins_failed": plugins_failed,
        }
        if use_cache:
            await self._cache_put(query_hash, result)
        return result

    async def daily(self, limit: int = 50) -> list[dict]:
        """每日更新：最新入库资源（排除 blocked 与 dead）。"""
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        f"SELECT {_OFFLINE_COLUMNS} FROM res_resource "
                        "WHERE blocked = FALSE AND alive_status != 'dead' "
                        "ORDER BY first_seen_at DESC, id DESC LIMIT :limit"
                    ),
                    {"limit": limit},
                )
            ).fetchall()
        return [_row_to_item(dict(r._mapping)) for r in rows]

    async def stats(self) -> dict:
        """公开统计：总量/存活/今日新增/平台分布。"""
        async with self._session_factory() as session:
            total, alive, today = (
                await session.execute(
                    text(
                        "SELECT COUNT(*), COUNT(*) FILTER (WHERE alive_status = 'alive'), "
                        "COUNT(*) FILTER (WHERE first_seen_at >= date_trunc('day', now())) "
                        "FROM res_resource WHERE blocked = FALSE"
                    )
                )
            ).fetchone()
            platforms = (
                await session.execute(
                    text(
                        "SELECT platform, COUNT(*) AS cnt FROM res_resource "
                        "WHERE blocked = FALSE GROUP BY platform ORDER BY cnt DESC"
                    )
                )
            ).fetchall()
        return {
            "total": total,
            "alive": alive,
            "today_new": today,
            "platforms": [dict(r._mapping) for r in platforms],
        }

    # ---- 内部 ----

    async def _config(self) -> dict:
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT realtime_enabled, plugin_timeout_ms, public_daily_quota "
                        "FROM res_config WHERE id = 1"
                    )
                )
            ).fetchone()
        if row is None:
            return {"realtime_enabled": True, "plugin_timeout_ms": 4000, "public_daily_quota": 200}
        return dict(row._mapping)

    async def _search_offline(
        self,
        query: str,
        platform: str | None,
        category: str | None,
        alive: str | None,
        limit: int,
    ) -> list[dict]:
        where = ["blocked = FALSE", "(title_norm ILIKE :like OR similarity(title_norm, :q) > 0.15)"]
        params: dict = {
            "like": f"%{linkparse.title_norm(query)}%",
            "q": query.lower(),
            "limit": limit,
        }
        if platform:
            where.append("platform = :platform")
            params["platform"] = platform
        if category:
            where.append("category = :category")
            params["category"] = category
        if alive:
            where.append("alive_status = :alive")
            params["alive"] = alive
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        f"SELECT {_OFFLINE_COLUMNS} FROM res_resource "
                        f"WHERE {' AND '.join(where)} "
                        "ORDER BY similarity(title_norm, :q) DESC, quality_score DESC "
                        "LIMIT :limit"
                    ),
                    params,
                )
            ).fetchall()
        return [dict(r._mapping) for r in rows]

    async def _search_realtime(self, query: str, timeout_ms: int) -> tuple[list, int, int]:
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, config FROM res_source "
                        "WHERE enabled = TRUE AND adapter_type = :adapter "
                        "AND (circuit_open_until IS NULL OR circuit_open_until <= now()) "
                        "AND config->>'search_url_template' IS NOT NULL "
                        "AND config->>'search_url_template' != ''"
                    ),
                    {"adapter": ADAPTER_NETDISK_SEARCH},
                )
            ).fetchall()
        plugins = [(r[0], dict(r[1] or {})) for r in rows]
        if not plugins:
            return [], 0, 0

        async def _run(source_id: int, config: dict):
            config = {**config, "timeout_ms": timeout_ms}
            # 逐插件建客户端：config.direct=True（国内站）直连，其余沿用环境代理
            async with httpx.AsyncClient(
                timeout=15, transport=self._transport, trust_env=not config.get("direct", False)
            ) as client:
                adapter = NetdiskSearchAdapter(client, config)
                try:
                    results = await adapter.search(query)
                    return source_id, results, None
                except Exception as exc:
                    return source_id, [], exc

        outcomes = await asyncio.gather(*(_run(sid, cfg) for sid, cfg in plugins))
        out: list = []
        ok = failed = 0
        for source_id, results, exc in outcomes:
            if exc is None:
                ok += 1
                out.extend(results)
                await mark_source_result(self._session_factory, source_id, True, len(results))
            else:
                failed += 1
                logger.warning("realtime plugin %s failed: %s", source_id, exc)
                await mark_source_result(self._session_factory, source_id, False)
        return out, ok, failed

    async def _cache_get(self, query_hash: str) -> dict | None:
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT results FROM res_search_cache "
                        "WHERE query_hash = :qh AND expires_at > now()"
                    ),
                    {"qh": query_hash},
                )
            ).fetchone()
        return dict(row[0]) if row is not None else None

    async def _cache_put(self, query_hash: str, result: dict) -> None:
        expires = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=SEARCH_CACHE_TTL_SECONDS)
        stmt = pg_insert(ResSearchCache).values(
            query_hash=query_hash, results=result, expires_at=expires
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["query_hash"],
            set_={"results": stmt.excluded.results, "expires_at": stmt.excluded.expires_at},
        )
        async with self._session_factory() as session:
            await session.execute(stmt)
            await session.commit()


# 模块级单例（公开/管理路由共用）
service = ResSearchService()
