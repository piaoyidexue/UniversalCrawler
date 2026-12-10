"""版权授权核心：LicenseService（默认拒绝）+ ReviewService（审核状态机）+ 到期下架。

播放授权校验链（商业计划第五节，任一不满足即拒绝）：
有声书已发布 AND 授权等级 L3/L4 AND 合同有效且在期限窗口 AND
scope 有效且在期限窗口 AND 地域覆盖 AND 权利含在线传播且允许 stream AND 会员权益放行。

审核状态机：UNKNOWN/L1 -> PENDING_REVIEW -> approve(L1-L4) / reject(UNKNOWN)；
approve 到 L3/L4 必须挂有效合同与覆盖该书的商业在线传播 scope；
publish 仅 L3/L4 且存在当前有效播放授权才允许。
"""

import datetime as dt
import json
import logging
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from crawler.audiobook.constants import (
    ACTION_STREAM,
    CONTRACT_ACTIVE,
    COPYRIGHT_PENDING_REVIEW,
    COPYRIGHT_UNKNOWN,
    REVIEW_APPROVE,
    REVIEW_AUTO_TAKEDOWN,
    REVIEW_PUBLISH,
    REVIEW_REJECT,
    REVIEW_SUBMIT,
    REVIEW_TARGET_LEVELS,
    REVIEW_UNPUBLISH,
    RIGHT_STREAMING,
    SCOPE_ACTIVE,
    STREAMABLE_LEVELS,
    SUBMITTABLE_STATUSES,
    TERRITORY_WORLDWIDE,
)

logger = logging.getLogger(__name__)


class AudiobookNotFoundError(Exception):
    """有声书不存在（API 层映射 404）。"""


class LicenseFlowError(Exception):
    """审核/发布流转不合法或授权要件缺失（API 层映射 422）。"""


@dataclass
class LicenseDecision:
    """播放授权判定结果：allowed + 结构化拒绝原因（审计与诊断用）。"""

    allowed: bool
    reasons: list[str] = field(default_factory=list)


def _today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def scope_problems(
    scope: dict,
    today: dt.date,
    region: str | None = None,
    require_commercial: bool = True,
) -> list[str]:
    """单条 scope（含合同字段）的播放授权要件检查，返回全部不满足项。

    scope 键：contract_status / contract_start / contract_end / scope_status /
    right_type / allowed_actions / territory / commercial_allowed /
    effective_from / effective_until。region=None 表示不做地域过滤（发布校验用）。
    """
    problems: list[str] = []
    if scope.get("contract_status") != CONTRACT_ACTIVE:
        problems.append(f"contract not active ({scope.get('contract_status')})")
    start = scope.get("contract_start")
    if start is not None and today < start:
        problems.append("contract not yet effective")
    end = scope.get("contract_end")
    if end is not None and today > end:
        problems.append("contract expired")
    if scope.get("scope_status") != SCOPE_ACTIVE:
        problems.append(f"scope not active ({scope.get('scope_status')})")
    eff_from = scope.get("effective_from")
    if eff_from is None or today < eff_from:
        problems.append("scope not yet effective")
    eff_until = scope.get("effective_until")
    if eff_until is not None and today > eff_until:
        problems.append("scope expired")
    territory = scope.get("territory") or []
    if not territory:
        problems.append("territory undefined")
    elif region is not None:
        upper = {str(t).upper() for t in territory}
        if region.upper() not in upper and TERRITORY_WORLDWIDE not in upper:
            problems.append(f"territory does not cover region {region}")
    if scope.get("right_type") != RIGHT_STREAMING:
        problems.append(f"right_type {scope.get('right_type')} is not online streaming")
    if ACTION_STREAM not in (scope.get("allowed_actions") or []):
        problems.append("allowed_actions missing stream")
    if require_commercial and not scope.get("commercial_allowed"):
        problems.append("commercial use not allowed")
    return problems


def evaluate_stream_license(
    *,
    published: bool,
    copyright_status: str,
    scopes: list[dict],
    region: str,
    today: dt.date,
    member_allowed: bool,
) -> LicenseDecision:
    """纯函数决策矩阵：默认拒绝，逐项检查并收集全部拒绝原因。"""
    reasons: list[str] = []
    if not published:
        reasons.append("audiobook not published")
    if copyright_status not in STREAMABLE_LEVELS:
        reasons.append(f"copyright status {copyright_status} not streamable (requires L3/L4)")
    if not member_allowed:
        reasons.append("membership entitlement not granted")
    if not scopes:
        reasons.append("no license scope on record")
    else:
        valid = [s for s in scopes if not scope_problems(s, today, region)]
        if not valid:
            for s in scopes:
                reasons.extend(scope_problems(s, today, region))
    return LicenseDecision(allowed=not reasons, reasons=reasons)


_SCOPE_SELECT = """
SELECT s.id, s.right_type, s.allowed_actions, s.territory, s.commercial_allowed,
       s.effective_from, s.effective_until, s.status AS scope_status,
       c.status AS contract_status, c.start_date AS contract_start, c.end_date AS contract_end
FROM ab_license_scope s
JOIN ab_license_contract c ON c.id = s.contract_id
WHERE s.audiobook_id = :aid
"""


class LicenseService:
    """播放授权校验：每次播放前调用，授权信息不完整一律拒绝。"""

    async def can_stream(
        self,
        session: AsyncSession,
        audiobook_id: int,
        region: str = "CN",
        member_allowed: bool = False,
    ) -> LicenseDecision:
        row = (
            await session.execute(
                text("SELECT publish_status, copyright_status FROM ab_audiobook WHERE id = :aid"),
                {"aid": audiobook_id},
            )
        ).fetchone()
        if row is None:
            return LicenseDecision(allowed=False, reasons=["audiobook not found"])
        data = dict(row._mapping)
        scopes = [
            dict(r._mapping)
            for r in (await session.execute(text(_SCOPE_SELECT), {"aid": audiobook_id})).fetchall()
        ]
        return evaluate_stream_license(
            published=data["publish_status"] == 1,
            copyright_status=data["copyright_status"],
            scopes=scopes,
            region=region,
            today=_today(),
            member_allowed=member_allowed,
        )


async def _lock_audiobook(session: AsyncSession, audiobook_id: int) -> dict:
    row = (
        await session.execute(
            text(
                "SELECT id, copyright_status, publish_status FROM ab_audiobook "
                "WHERE id = :aid FOR UPDATE"
            ),
            {"aid": audiobook_id},
        )
    ).fetchone()
    if row is None:
        raise AudiobookNotFoundError(f"audiobook {audiobook_id} not found")
    return dict(row._mapping)


async def _write_log(
    session: AsyncSession,
    audiobook_id: int,
    action: str,
    operator: str,
    from_status: str | None = None,
    to_status: str | None = None,
    reason: str | None = None,
    context: dict | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO ab_review_log "
            "(audiobook_id, action, from_status, to_status, operator, reason, context) "
            "VALUES (:aid, :action, :from_status, :to_status, :operator, :reason, "
            "CAST(:context AS jsonb))"
        ),
        {
            "aid": audiobook_id,
            "action": action,
            "from_status": from_status,
            "to_status": to_status,
            "operator": operator,
            "reason": reason,
            "context": json.dumps(context or {}, ensure_ascii=False),
        },
    )


async def _valid_streaming_scopes(
    session: AsyncSession, audiobook_id: int, contract_id: int | None = None
) -> list[dict]:
    """当前有效的商业在线传播 scope（region 无关，发布/定级校验用）。"""
    sql = _SCOPE_SELECT
    params: dict = {"aid": audiobook_id}
    if contract_id is not None:
        sql += " AND s.contract_id = :cid"
        params["cid"] = contract_id
    rows = [dict(r._mapping) for r in (await session.execute(text(sql), params)).fetchall()]
    today = _today()
    return [s for s in rows if not scope_problems(s, today, region=None)]


class ReviewService:
    """审核状态机与上下架（每次流转写 ab_review_log 审计）。"""

    async def submit_review(
        self, session: AsyncSession, audiobook_id: int, operator: str = "admin"
    ) -> dict:
        ab = await _lock_audiobook(session, audiobook_id)
        current = ab["copyright_status"]
        if current not in SUBMITTABLE_STATUSES:
            raise LicenseFlowError(
                f"cannot submit review from status {current} (requires UNKNOWN/L1)"
            )
        await session.execute(
            text(
                "UPDATE ab_audiobook SET copyright_status = :to, updated_at = NOW() WHERE id = :aid"
            ),
            {"to": COPYRIGHT_PENDING_REVIEW, "aid": audiobook_id},
        )
        await _write_log(
            session,
            audiobook_id,
            REVIEW_SUBMIT,
            operator,
            from_status=current,
            to_status=COPYRIGHT_PENDING_REVIEW,
        )
        return {"id": audiobook_id, "copyright_status": COPYRIGHT_PENDING_REVIEW}

    async def review(
        self,
        session: AsyncSession,
        audiobook_id: int,
        decision: str,
        level: str | None = None,
        contract_id: int | None = None,
        reason: str | None = None,
        operator: str = "admin",
    ) -> dict:
        ab = await _lock_audiobook(session, audiobook_id)
        current = ab["copyright_status"]
        if current != COPYRIGHT_PENDING_REVIEW:
            raise LicenseFlowError(f"audiobook not under review (status {current})")
        if decision == REVIEW_APPROVE:
            if level not in REVIEW_TARGET_LEVELS:
                raise LicenseFlowError(f"invalid target level: {level}")
            if level in STREAMABLE_LEVELS:
                if contract_id is None:
                    raise LicenseFlowError("L3/L4 approval requires contract_id")
                valid = await _valid_streaming_scopes(session, audiobook_id, contract_id)
                if not valid:
                    raise LicenseFlowError(
                        "no valid commercial streaming scope under contract "
                        f"{contract_id} for audiobook {audiobook_id}"
                    )
            to_status = level
        elif decision == REVIEW_REJECT:
            to_status = COPYRIGHT_UNKNOWN
        else:
            raise LicenseFlowError(f"invalid decision: {decision}")
        await session.execute(
            text(
                "UPDATE ab_audiobook SET copyright_status = :to, updated_at = NOW() WHERE id = :aid"
            ),
            {"to": to_status, "aid": audiobook_id},
        )
        await _write_log(
            session,
            audiobook_id,
            decision,
            operator,
            from_status=current,
            to_status=to_status,
            reason=reason,
            context={"level": level, "contract_id": contract_id},
        )
        return {"id": audiobook_id, "copyright_status": to_status}

    async def publish(
        self, session: AsyncSession, audiobook_id: int, operator: str = "admin"
    ) -> dict:
        ab = await _lock_audiobook(session, audiobook_id)
        if ab["copyright_status"] not in STREAMABLE_LEVELS:
            raise LicenseFlowError(f"publish requires L3/L4, current {ab['copyright_status']}")
        if not await _valid_streaming_scopes(session, audiobook_id):
            raise LicenseFlowError("no valid commercial streaming scope, cannot publish")
        await session.execute(
            text("UPDATE ab_audiobook SET publish_status = 1, updated_at = NOW() WHERE id = :aid"),
            {"aid": audiobook_id},
        )
        await _write_log(
            session,
            audiobook_id,
            REVIEW_PUBLISH,
            operator,
            from_status=ab["copyright_status"],
            to_status=ab["copyright_status"],
            context={"publish_status": 1},
        )
        return {"id": audiobook_id, "publish_status": 1}

    async def unpublish(
        self,
        session: AsyncSession,
        audiobook_id: int,
        operator: str = "admin",
        reason: str | None = None,
    ) -> dict:
        await _lock_audiobook(session, audiobook_id)
        await session.execute(
            text("UPDATE ab_audiobook SET publish_status = 0, updated_at = NOW() WHERE id = :aid"),
            {"aid": audiobook_id},
        )
        await _write_log(
            session,
            audiobook_id,
            REVIEW_UNPUBLISH,
            operator,
            reason=reason,
            context={"publish_status": 0},
        )
        return {"id": audiobook_id, "publish_status": 0}

    async def expire_check(self, session: AsyncSession) -> dict:
        """到期巡检：scope/合同过期置 expired，失去有效播放授权的已发布书自动下架。"""
        today = _today()
        expired_scopes = (
            await session.execute(
                text(
                    "UPDATE ab_license_scope SET status = 'expired' "
                    "WHERE status = 'active' AND effective_until IS NOT NULL "
                    "AND effective_until < :today"
                ),
                {"today": today},
            )
        ).rowcount
        expired_contracts = (
            await session.execute(
                text(
                    "UPDATE ab_license_contract SET status = 'expired' "
                    "WHERE status = 'active' AND end_date IS NOT NULL AND end_date < :today"
                ),
                {"today": today},
            )
        ).rowcount
        # 已发布但无有效商业在线传播授权（或等级不足）的书：自动下架
        rows = (
            await session.execute(
                text(
                    "SELECT a.id, a.copyright_status FROM ab_audiobook a "
                    "WHERE a.publish_status = 1 AND ("
                    "  a.copyright_status NOT IN ('L3', 'L4') OR NOT EXISTS ("
                    "    SELECT 1 FROM ab_license_scope s "
                    "    JOIN ab_license_contract c ON c.id = s.contract_id "
                    "    WHERE s.audiobook_id = a.id AND s.status = 'active' "
                    "      AND c.status = 'active' "
                    "      AND s.right_type = 'information_network_streaming' "
                    "      AND s.allowed_actions @> '[\"stream\"]'::jsonb "
                    "      AND s.commercial_allowed "
                    "      AND jsonb_array_length(s.territory) > 0 "
                    "      AND s.effective_from <= :today "
                    "      AND (s.effective_until IS NULL OR s.effective_until >= :today) "
                    "      AND c.start_date <= :today "
                    "      AND (c.end_date IS NULL OR c.end_date >= :today) "
                    "  )"
                    ")"
                ),
                {"today": today},
            )
        ).fetchall()
        for row in rows:
            data = dict(row._mapping)
            await session.execute(
                text(
                    "UPDATE ab_audiobook SET publish_status = 0, updated_at = NOW() WHERE id = :aid"
                ),
                {"aid": data["id"]},
            )
            await _write_log(
                session,
                data["id"],
                REVIEW_AUTO_TAKEDOWN,
                "system",
                from_status=data["copyright_status"],
                to_status=data["copyright_status"],
                reason="license expired or invalid",
                context={"publish_status": 0},
            )
        if rows:
            logger.info("audiobook auto takedown: %s books", len(rows))
        return {
            "expired_scopes": expired_scopes,
            "expired_contracts": expired_contracts,
            "taken_down": len(rows),
        }


# 模块级单例（与 gaokao service 风格一致）
license_service = LicenseService()
review_service = ReviewService()
