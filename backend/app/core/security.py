"""
JWT 签发 / 验签 + bcrypt 密码哈希。

token payload 约定：
{
    "sub":       user.openid,
    "role":      "buyer" | "merchant" | "admin",
    "iat":       unix_ts,
    "exp":       unix_ts,
}
"""
from __future__ import annotations

import time
from typing import Optional

import jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(sub: str, role: str, extra: Optional[dict] = None) -> str:
    now = int(time.time())
    payload: dict = {
        "sub": sub,
        "role": role,
        "iat": now,
        "exp": now + settings.ACCESS_TOKEN_EXPIRE_SECONDS,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """验签 + 过期校验。抛 jwt.InvalidTokenError 或 jwt.ExpiredSignatureError。"""
    return jwt.decode(
        token,
        settings.JWT_SECRET,
        algorithms=[settings.JWT_ALGORITHM],
    )
