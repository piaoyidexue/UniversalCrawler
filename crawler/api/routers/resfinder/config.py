"""资源发现全局配置 API（res_config 单行表，固定 id=1）。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.routers.resfinder.schemas import ResConfigItem, ResConfigRequest
from crawler.api.schemas import MessageResponse

router = APIRouter(
    prefix="/api/v1/res/config",
    tags=["resfinder-config"],
    dependencies=[Depends(get_current_user)],
)


@router.get("", response_model=ResConfigItem)
async def get_config(session: DbSession) -> ResConfigItem:
    row = (
        await session.execute(
            text(
                "SELECT realtime_enabled, plugin_timeout_ms, alive_interval_hours, "
                "public_daily_quota, updated_at FROM res_config WHERE id = 1"
            )
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="res_config not initialized")
    return ResConfigItem(**dict(row._mapping))


@router.put("", response_model=MessageResponse)
async def update_config(session: DbSession, body: ResConfigRequest) -> MessageResponse:
    sets: list[str] = ["updated_at = NOW()"]
    params: dict = {}
    for field in (
        "realtime_enabled",
        "plugin_timeout_ms",
        "alive_interval_hours",
        "public_daily_quota",
    ):
        value = getattr(body, field)
        if value is not None:
            sets.append(f"{field} = :{field}")
            params[field] = value
    result = await session.execute(
        text(f"UPDATE res_config SET {', '.join(sets)} WHERE id = 1"), params
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="res_config not initialized")
    await session.commit()
    return MessageResponse(message="config updated")
