"""内部服务 API（Java SaaS server 专用，X-Service-Token 鉴权）。

- POST /api/v1/internal/campaigns/{id}/match：校验活动存在后入队 match 任务
  （已有 pending/retry/running 任务时幂等返回，不重复入队）；
- POST /api/v1/internal/nlq/parse：自然语言 -> 结构化获客活动草稿（规则版，
  LLM 启用后自动切换）。

Token 经 settings.intel_service_token（env INTEL_SERVICE_TOKEN）注入，
常量时间比较防时序侧信道；与 admin JWT 体系完全隔离。
"""

import hmac
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import text

from crawler.api.deps import DbSession
from crawler.api.schemas import MatchEnqueueResponse, NlqParseRequest
from crawler.core.config import settings
from crawler.intel import nlq

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/internal", tags=["internal"])


async def verify_service_token(
    x_service_token: Annotated[str | None, Header()] = None,
) -> None:
    """X-Service-Token 校验：缺失/不匹配一律 401。"""
    if not x_service_token or not hmac.compare_digest(
        x_service_token, settings.intel_service_token
    ):
        raise HTTPException(status_code=401, detail="invalid service token")


@router.post(
    "/campaigns/{campaign_id}/match",
    response_model=MatchEnqueueResponse,
    status_code=202,
    dependencies=[Depends(verify_service_token)],
)
async def enqueue_match(campaign_id: int, session: DbSession) -> MatchEnqueueResponse:
    """入队活动匹配任务（行锁防并发重复入队；在队任务幂等返回）。"""
    campaign = (
        await session.execute(
            text("SELECT id, tenant_id FROM lead_campaign WHERE id = :cid FOR UPDATE"),
            {"cid": campaign_id},
        )
    ).fetchone()
    if campaign is None:
        raise HTTPException(status_code=404, detail="campaign not found")

    existing = (
        await session.execute(
            text(
                """
                SELECT id FROM intel_process_task
                WHERE job_type = 'match' AND campaign_id = :cid
                  AND status IN ('pending', 'retry', 'running')
                ORDER BY id DESC LIMIT 1
                """
            ),
            {"cid": campaign_id},
        )
    ).scalar_one_or_none()
    if existing is not None:
        return MatchEnqueueResponse(
            task_id=existing,
            campaign_id=campaign_id,
            status="already_queued",
            message="match task already in queue",
        )

    task_id = (
        await session.execute(
            text(
                """
                INSERT INTO intel_process_task (job_type, campaign_id, tenant_id)
                VALUES ('match', :cid, :tid)
                RETURNING id
                """
            ),
            {"cid": campaign_id, "tid": campaign.tenant_id},
        )
    ).scalar_one()
    await session.execute(
        text(
            "UPDATE lead_campaign SET match_status = 'queued', match_error = NULL, "
            "updated_at = NOW() WHERE id = :cid"
        ),
        {"cid": campaign_id},
    )
    await session.commit()
    logger.info("match task %s enqueued for campaign %s", task_id, campaign_id)
    return MatchEnqueueResponse(
        task_id=task_id,
        campaign_id=campaign_id,
        status="queued",
        message="match task enqueued",
    )


@router.post("/nlq/parse", dependencies=[Depends(verify_service_token)])
async def parse_nlq(body: NlqParseRequest) -> dict:
    """自然语言找客户 -> 结构化筛选草稿（规则版，LLM 接口预留）。"""
    return nlq.parse_nlq(body.text)
