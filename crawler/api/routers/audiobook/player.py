"""有声书音频资产与播放链路：MinIO 上传管理 + 短时效播放 Token + Range 流式取流。

版权红线：
- 取流前服务端强制 LicenseService.can_stream 全量校验（签发 Token 时一次、取流时复核一次），
  撤销授权/下架/到期在 Token 有效期内也立即生效；
- 管理台内部预览显式 member_allowed=True（会员模块上线后替换此钩子为真实权益校验）；
- <audio> 标签无法携带 Authorization 头，播放凭证走 query 参数（typ=ab_play 的短时效 JWT）。
"""

import asyncio
import contextlib
import datetime as dt
import hashlib
import io
import logging
import uuid

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import text

from crawler.api.deps import CurrentUser, DbSession, get_current_user
from crawler.api.routers.audiobook.schemas import (
    AbAssetItem,
    AbPlayTokenRequest,
    AbPlayTokenResponse,
)
from crawler.api.schemas import ErrorResponse, MessageResponse
from crawler.audiobook.license_service import license_service
from crawler.core.config import settings
from crawler.storage.minio_client import build_minio_client

logger = logging.getLogger(__name__)

PLAY_TOKEN_TTL_MINUTES = 10
MAX_AUDIO_BYTES = 200 * 1024 * 1024
AUDIO_FORMATS = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "flac": "audio/flac",
}
_CHUNK_SIZE = 64 * 1024

# 资产管理与 play-token 签发：admin JWT
router = APIRouter(
    prefix="/api/v1/ab",
    tags=["audiobook-player"],
    dependencies=[Depends(get_current_user)],
)
# 取流端点：<audio> 无法带 Bearer 头，凭短时效播放 Token 鉴权
stream_router = APIRouter(prefix="/api/v1/ab", tags=["audiobook-player"])


def parse_range(header: str | None, file_size: int) -> tuple[int, int] | None:
    """解析单段 Range 头，返回闭区间 (start, end)；无/非法/不可满足返回 None（回退全量 200）。

    支持 bytes=a-b / bytes=a- / bytes=-N（后缀区间）；多段区间不支持。
    """
    if not header or not header.startswith("bytes=") or file_size <= 0:
        return None
    spec = header[len("bytes=") :].strip()
    if "," in spec:
        return None
    try:
        if spec.startswith("-"):
            suffix = int(spec[1:])
            if suffix <= 0:
                return None
            start = max(file_size - suffix, 0)
            end = file_size - 1
        else:
            head, _, tail = spec.partition("-")
            start = int(head)
            end = int(tail) if tail else file_size - 1
        if start < 0 or start >= file_size or end < start:
            return None
        return start, min(end, file_size - 1)
    except ValueError:
        return None


def create_play_token(username: str, audiobook_id: int, region: str) -> tuple[str, dt.datetime]:
    """签发短时效播放 Token（typ=ab_play，与登录 Token 用途隔离）。"""
    now = dt.datetime.now(dt.UTC)
    expires_at = now + dt.timedelta(minutes=PLAY_TOKEN_TTL_MINUTES)
    payload = {
        "sub": username,
        "aid": audiobook_id,
        "region": region,
        "typ": "ab_play",
        "iat": now,
        "exp": expires_at,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, expires_at


def decode_play_token(token: str) -> dict | None:
    """校验播放 Token：签名/过期/typ/aid 任一不符返回 None。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != "ab_play" or not isinstance(payload.get("aid"), int):
        return None
    return payload


def _license_denied(reasons: list[str]) -> JSONResponse:
    """403 + 结构化拒绝原因（沿用统一错误体，detail 携带 reasons）。"""
    return JSONResponse(
        status_code=403,
        content=ErrorResponse(
            code="LICENSE_DENIED", message="playback not authorized", detail={"reasons": reasons}
        ).model_dump(),
    )


# ---- 音频资产管理 ----


@router.post(
    "/audiobooks/{audiobook_id}/chapters/{chapter_id}/asset",
    response_model=AbAssetItem,
    status_code=201,
)
async def upload_chapter_asset(
    session: DbSession,
    audiobook_id: int,
    chapter_id: int,
    file: UploadFile = File(...),
    duration_seconds: int | None = Form(default=None),
) -> AbAssetItem:
    """上传章节音频（multipart）：MinIO 存储 + 资产登记 + 章节绑定。

    上传属管理操作（admin JWT），不要求播放授权；旧资产行与对象保留可追溯。
    """
    chapter = (
        await session.execute(
            text("SELECT id FROM ab_audio_chapter WHERE id = :cid AND audiobook_id = :aid"),
            {"cid": chapter_id, "aid": audiobook_id},
        )
    ).fetchone()
    if chapter is None:
        raise HTTPException(status_code=404, detail="chapter not found in this audiobook")
    file_name = file.filename or "audio"
    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    if ext not in AUDIO_FORMATS:
        raise HTTPException(status_code=422, detail=f"unsupported audio format: {ext or '(none)'}")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="empty audio file")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="audio file exceeds 200MB limit")
    checksum = hashlib.sha256(data).hexdigest()
    storage_key = f"ab/audio/{audiobook_id}/{chapter_id}/{uuid.uuid4().hex}.{ext}"
    client = build_minio_client()
    await asyncio.to_thread(
        client.put_object,
        settings.minio_bucket,
        storage_key,
        io.BytesIO(data),
        len(data),
        AUDIO_FORMATS[ext],
    )
    row = (
        await session.execute(
            text(
                "INSERT INTO ab_audio_asset "
                "(file_name, storage_provider, storage_key, format, duration_seconds, "
                " file_size, checksum, processing_status) "
                "VALUES (:file_name, 'minio', :key, :format, :duration, :size, :checksum, 1) "
                "RETURNING id, created_at"
            ),
            {
                "file_name": file_name[:255],
                "key": storage_key,
                "format": ext,
                "duration": duration_seconds,
                "size": len(data),
                "checksum": checksum,
            },
        )
    ).fetchone()
    asset_id = dict(row._mapping)["id"]
    await session.execute(
        text("UPDATE ab_audio_chapter SET asset_id = :asset_id WHERE id = :cid"),
        {"asset_id": asset_id, "cid": chapter_id},
    )
    await session.commit()
    logger.info(
        "audiobook asset uploaded: audiobook=%s chapter=%s asset=%s size=%s",
        audiobook_id,
        chapter_id,
        asset_id,
        len(data),
    )
    return AbAssetItem(
        id=asset_id,
        file_name=file_name[:255],
        storage_provider="minio",
        storage_key=storage_key,
        format=ext,
        duration_seconds=duration_seconds,
        file_size=len(data),
        checksum=checksum,
        processing_status=1,
        created_at=dict(row._mapping)["created_at"],
        chapter_id=chapter_id,
    )


@router.get("/audiobooks/{audiobook_id}/assets", response_model=list[AbAssetItem])
async def list_assets(session: DbSession, audiobook_id: int) -> list[AbAssetItem]:
    rows = (
        await session.execute(
            text(
                "SELECT a.id, a.file_name, a.storage_provider, a.storage_key, a.format, "
                "a.duration_seconds, a.file_size, a.checksum, a.processing_status, a.created_at, "
                "ch.id AS chapter_id, ch.chapter_no, ch.title AS chapter_title "
                "FROM ab_audio_asset a "
                "LEFT JOIN ab_audio_chapter ch ON ch.asset_id = a.id AND ch.audiobook_id = :aid "
                "WHERE a.storage_key LIKE :prefix OR ch.id IS NOT NULL "
                "ORDER BY a.id DESC"
            ),
            {"aid": audiobook_id, "prefix": f"ab/audio/{audiobook_id}/%"},
        )
    ).fetchall()
    return [AbAssetItem(**dict(r._mapping)) for r in rows]


@router.delete("/assets/{asset_id}", response_model=MessageResponse)
async def delete_asset(session: DbSession, asset_id: int) -> MessageResponse:
    row = (
        await session.execute(
            text("SELECT id, storage_key FROM ab_audio_asset WHERE id = :aid"), {"aid": asset_id}
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="asset not found")
    bound = (
        await session.execute(
            text("SELECT COUNT(*) FROM ab_audio_chapter WHERE asset_id = :aid"), {"aid": asset_id}
        )
    ).scalar_one()
    if bound:
        raise HTTPException(status_code=409, detail="asset bound to chapter, rebind first")
    client = build_minio_client()
    with contextlib.suppress(Exception):
        await asyncio.to_thread(client.remove_object, settings.minio_bucket, row.storage_key)
    await session.execute(text("DELETE FROM ab_audio_asset WHERE id = :aid"), {"aid": asset_id})
    await session.commit()
    return MessageResponse(message="asset deleted")


# ---- 播放授权与取流 ----


@router.post("/audiobooks/{audiobook_id}/play-token", response_model=AbPlayTokenResponse)
async def issue_play_token(
    session: DbSession, audiobook_id: int, body: AbPlayTokenRequest, user: CurrentUser
):
    """签发播放 Token：先过 LicenseService 全量校验，拒绝返回 403 + reasons。"""
    if body.chapter_id is not None:
        chapter = (
            await session.execute(
                text("SELECT id FROM ab_audio_chapter WHERE id = :cid AND audiobook_id = :aid"),
                {"cid": body.chapter_id, "aid": audiobook_id},
            )
        ).fetchone()
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found in this audiobook")
    # 管理台内部预览：member_allowed 显式 True；会员模块上线后替换为真实权益校验
    decision = await license_service.can_stream(
        session, audiobook_id, region=body.region, member_allowed=True
    )
    if not decision.allowed:
        return _license_denied(decision.reasons)
    token, expires_at = create_play_token(user, audiobook_id, body.region)
    return AbPlayTokenResponse(token=token, expires_at=expires_at)


@stream_router.get("/audio/{chapter_id}")
async def stream_audio(
    session: DbSession,
    chapter_id: int,
    request: Request,
    token: str = Query(..., min_length=16),
):
    """音频取流（播放 Token 鉴权 + 授权复核 + Range 支持）。"""
    payload = decode_play_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="invalid or expired play token")
    row = (
        await session.execute(
            text(
                "SELECT ch.audiobook_id, ch.asset_id, a.storage_key, a.file_size, a.format "
                "FROM ab_audio_chapter ch "
                "LEFT JOIN ab_audio_asset a ON a.id = ch.asset_id "
                "WHERE ch.id = :cid"
            ),
            {"cid": chapter_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="chapter not found")
    data = dict(row._mapping)
    if data["asset_id"] is None:
        raise HTTPException(status_code=404, detail="chapter has no audio asset")
    if payload["aid"] != data["audiobook_id"]:
        raise HTTPException(status_code=403, detail="token not valid for this audiobook")
    # 授权复核：Token 有效期内撤销/下架/到期也立即拒绝
    decision = await license_service.can_stream(
        session,
        data["audiobook_id"],
        region=payload.get("region") or "CN",
        member_allowed=True,
    )
    if not decision.allowed:
        return _license_denied(decision.reasons)

    client = build_minio_client()
    file_size = data["file_size"]
    if not file_size:
        stat = await asyncio.to_thread(
            client.stat_object, settings.minio_bucket, data["storage_key"]
        )
        file_size = stat.size
    rng = parse_range(request.headers.get("range"), file_size)
    offset, length = (rng[0], rng[1] - rng[0] + 1) if rng else (0, file_size)
    resp = await asyncio.to_thread(
        client.get_object, settings.minio_bucket, data["storage_key"], offset, length
    )

    async def iter_bytes():
        try:
            while True:
                chunk = await asyncio.to_thread(resp.read, _CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            resp.close()
            resp.release_conn()

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Cache-Control": "no-store",
    }
    status_code = 200
    if rng:
        status_code = 206
        headers["Content-Range"] = f"bytes {rng[0]}-{rng[1]}/{file_size}"
    return StreamingResponse(
        iter_bytes(),
        status_code=status_code,
        media_type=AUDIO_FORMATS.get(data["format"], "application/octet-stream"),
        headers=headers,
    )
