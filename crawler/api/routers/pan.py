"""公开网盘搜索 API（无鉴权）：搜索/资源详情/每日更新/统计/下架提交。

- 限流：进程内 per-IP 令牌桶（RES_PUBLIC_RATE_PER_MINUTE）+ 每日搜索配额
  （res_config.public_daily_quota），超限 429；
- 公开响应只含链接/提取码/探活状态/来源类型，不含文件内容与内部溯源细节；
- 下架提交进入 pending 队列，由管理台审核（避风港通知通道）。
"""

import datetime as dt
import time

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from crawler.api.deps import DbSession
from crawler.core.config import settings
from crawler.resfinder import linkparse
from crawler.resfinder.search_service import service

router = APIRouter(prefix="/api/v1/pan", tags=["pan-public"])

# 公开可见字段白名单（fingerprint/quality_score/extra 等内部字段不外泄）
_PUBLIC_FIELDS = (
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
)


def _public_item(item: dict) -> dict:
    return {key: item.get(key) for key in _PUBLIC_FIELDS}


class _RateLimiter:
    """进程内 per-IP 令牌桶 + 每日计数（单进程部署够用，不引入 Redis）。"""

    def __init__(self, per_minute: int) -> None:
        self._capacity = float(max(1, per_minute))
        self._refill_per_second = self._capacity / 60.0
        self._buckets: dict[str, tuple[float, float]] = {}
        self._daily: dict[tuple[str, str], int] = {}

    def allow(self, ip: str) -> bool:
        now = time.monotonic()
        if len(self._buckets) > 10000:  # 防无界增长：清理 1 小时未活跃桶
            self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < 3600}
        tokens, last = self._buckets.get(ip, (self._capacity, now))
        tokens = min(self._capacity, tokens + (now - last) * self._refill_per_second)
        if tokens < 1.0:
            self._buckets[ip] = (tokens, now)
            return False
        self._buckets[ip] = (tokens - 1.0, now)
        return True

    def consume_daily(self, ip: str, quota: int) -> bool:
        day = dt.date.today().isoformat()
        if len(self._daily) > 10000:
            self._daily = {k: v for k, v in self._daily.items() if k[1] == day}
        key = (ip, day)
        count = self._daily.get(key, 0)
        if quota > 0 and count >= quota:
            return False
        self._daily[key] = count + 1
        return True


_limiter = _RateLimiter(settings.res_public_rate_per_minute)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _check_bucket(request: Request) -> str:
    ip = _client_ip(request)
    if not _limiter.allow(ip):
        raise HTTPException(status_code=429, detail="rate limit exceeded, slow down")
    return ip


async def _daily_quota(session: DbSession) -> int:
    row = (
        await session.execute(text("SELECT public_daily_quota FROM res_config WHERE id = 1"))
    ).fetchone()
    return row[0] if row is not None else settings.res_public_daily_quota


@router.get("/search")
async def public_search(
    request: Request,
    session: DbSession,
    q: str = Query(min_length=1, max_length=100),
    platform: str | None = Query(default=None, max_length=16),
    category: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=30, ge=1, le=50),
) -> dict:
    ip = _check_bucket(request)
    quota = await _daily_quota(session)
    if not _limiter.consume_daily(ip, quota):
        raise HTTPException(status_code=429, detail="daily search quota exhausted")
    result = await service.search(q, platform=platform, category=category, limit=limit)
    return {
        "items": [_public_item(item) for item in result["items"]],
        "total": result["total"],
        "cached": result["cached"],
        "realtime_used": result["realtime_used"],
    }


@router.get("/resource/{resource_id}")
async def public_resource(request: Request, session: DbSession, resource_id: int) -> dict:
    _check_bucket(request)
    row = (
        await session.execute(
            text(
                "SELECT id, title, platform, share_url, access_code, category, "
                "alive_status, publish_time, source_count FROM res_resource "
                "WHERE id = :rid AND blocked = FALSE"
            ),
            {"rid": resource_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="resource not found")
    item = dict(row._mapping)
    if item.get("publish_time"):
        item["publish_time"] = item["publish_time"].isoformat()
    sources = (
        await session.execute(
            text(
                "SELECT DISTINCT s.channel_type, s.source_name FROM res_resource_source rs "
                "JOIN res_source s ON s.id = rs.source_id WHERE rs.resource_id = :rid"
            ),
            {"rid": resource_id},
        )
    ).fetchall()
    return {**item, "sources": [dict(s._mapping) for s in sources]}


@router.get("/daily")
async def public_daily(request: Request, limit: int = Query(default=30, ge=1, le=100)) -> dict:
    _check_bucket(request)
    items = await service.daily(limit)
    return {"items": [_public_item(item) for item in items]}


@router.get("/stats")
async def public_stats(request: Request) -> dict:
    _check_bucket(request)
    return await service.stats()


class PanTakedownRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    reason: str = Field(min_length=1, max_length=2000)
    contact: str | None = Field(default=None, max_length=255)


@router.post("/takedown", status_code=201)
async def submit_takedown(request: Request, session: DbSession, body: PanTakedownRequest) -> dict:
    """通知-下架通道：提交即入 pending 队列，管理员审核后封锁。"""
    _check_bucket(request)
    url = body.url.strip()
    fp = linkparse.fingerprint_for_url(url)
    resource = (
        await session.execute(
            text("SELECT id FROM res_resource WHERE fingerprint = :fp"), {"fp": fp}
        )
    ).fetchone()
    row = (
        await session.execute(
            text(
                "INSERT INTO res_takedown (url, resource_id, reason, contact) "
                "VALUES (:url, :rid, :reason, :contact) RETURNING id"
            ),
            {
                "url": url,
                "rid": resource[0] if resource is not None else None,
                "reason": body.reason.strip(),
                "contact": body.contact,
            },
        )
    ).fetchone()
    await session.commit()
    return {"id": row[0], "status": "pending", "message": "takedown request received"}
