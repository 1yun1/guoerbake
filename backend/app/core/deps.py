"""FastAPI Depends：当前用户 / 当前角色 / 原始 token。业务接口按需声明 Depends(get_current_user)。"""
from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header, HTTPException, status

from app.core.security import decode_access_token


class CurrentUser:
    """Depends 结果对象，把 token payload 打包成实例属性。"""

    def __init__(self, payload: dict) -> None:
        self.sub: str = payload["sub"]           # openid / 用户名
        self.role: str = payload.get("role", "")  # buyer / merchant / admin
        self.payload: dict = payload

    def is_role(self, *roles: str) -> bool:
        return self.role in roles


def _extract_token(authorization: Optional[str] = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少 Authorization: Bearer <token>",
        )
    return authorization[len("Bearer "):].strip()


async def get_raw_token(token: str = Depends(_extract_token)) -> str:
    """返回原始 token 字符串，用于登出 / 黑名单等需要 token 本身的场景。"""
    return token


async def get_current_user(
    token: str = Depends(_extract_token),
) -> CurrentUser:
    try:
        payload = decode_access_token(token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"token 无效: {exc}",
        )

    # Redis 会话校验：登出后 token 立即失效；Redis 不可用时降级放行
    from app.services.auth import AuthService

    try:
        active = await AuthService.is_token_active(token)
    except Exception:
        active = True
    if not active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已失效，请重新登录",
        )

    return CurrentUser(payload)


async def get_optional_user(
    authorization: Optional[str] = Header(default=None),
) -> Optional[CurrentUser]:
    """允许匿名访问的接口用这个依赖（不存在 token 时返回 None）。"""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization[len("Bearer "):].strip()
    try:
        payload = decode_access_token(token)
    except Exception:
        return None
    return CurrentUser(payload)


def require_roles(*roles: str):
    """返回一个 Depends，调用方必须满足角色列表之一。

    用法：@router.get("/admin-only", dependencies=[Depends(require_roles("admin"))])
    或在参数里 user: CurrentUser = Depends(get_current_user) 后手工断言。
    """

    async def _check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.is_role(*roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"角色 {user.role} 无权访问",
            )
        return user

    return _check
