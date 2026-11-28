"""管理员鉴权：JWT 签发/校验与登录接口。

- 单管理员模型：账密由环境变量初始化（`ADMIN_USERNAME` / `ADMIN_PASSWORD`）；
- 密码使用 passlib `pbkdf2_sha256` 哈希后比对（不落明文）；
- Token 使用 PyJWT HS256 签名，过期时间可配置。
"""

import datetime as dt
import logging

import jwt
from fastapi import APIRouter, HTTPException
from passlib.context import CryptContext

from crawler.api.schemas import LoginRequest, TokenResponse
from crawler.core.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# pbkdf2_sha256 基于标准库 hashlib，无外部 C 扩展依赖（避免 bcrypt 版本兼容问题）
_pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

# 进程启动时计算一次管理员密码哈希，登录时仅做 verify
_ADMIN_PASSWORD_HASH = _pwd_context.hash(settings.admin_password)


def create_access_token(username: str) -> str:
    """签发 JWT Access Token（HS256）。"""
    now = dt.datetime.now(dt.UTC)
    payload = {
        "sub": username,
        "iat": now,
        "exp": now + dt.timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> str | None:
    """校验 Token 并返回用户名；无效/过期返回 None。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    username = payload.get("sub")
    return username if isinstance(username, str) else None


@router.post("/login", response_model=TokenResponse, responses={401: {"description": "账密错误"}})
async def login(body: LoginRequest) -> TokenResponse:
    """管理员登录：校验账密，签发 JWT。"""
    if not (
        body.username == settings.admin_username
        and _pwd_context.verify(body.password, _ADMIN_PASSWORD_HASH)
    ):
        # 不区分"用户不存在"与"密码错误"，防账号枚举
        raise HTTPException(status_code=401, detail="invalid username or password")
    token = create_access_token(body.username)
    expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=settings.jwt_expire_minutes)
    logger.info("admin logged in: %s", body.username)
    return TokenResponse(access_token=token, expires_at=expires_at)
