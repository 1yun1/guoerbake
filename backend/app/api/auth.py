"""认证路由：买家登录 / 商家登录（强制白名单）/ 管理员账号密码登录 / 登出 / 当前用户。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.deps import CurrentUser, get_current_user, get_raw_token
from app.core.response import BaseResponse, ok
from app.db.session import AsyncSession, get_db
from app.schemas.auth import AdminPasswordLoginIn, CurrentUserOut, LoginOut, WxLoginIn
from app.services.auth import AuthService
from app.services.user import UserService

router = APIRouter(tags=["认证 Auth"])


# ---------- 买家登录 ----------

@router.post(
    "/auth/wx-login",
    response_model=BaseResponse[LoginOut],
    summary="买家 / 小程序登录（wx.login code）",
)
async def buyer_login(body: WxLoginIn, db: AsyncSession = Depends(get_db)):
    """
    微信 code2session → 自动建/查 user → 发 JWT。
    新用户 role=buyer，is_merchant_whitelisted=false。
    """
    return ok(await AuthService.login(db, body=body, role="buyer", enforce_whitelist=False))


# ---------- 商家登录（强制白名单） ----------

@router.post(
    "/auth/merchant-login",
    response_model=BaseResponse[LoginOut],
    summary="商家（店主）登录 —— 强制 is_merchant_whitelisted",
)
async def merchant_login(body: WxLoginIn, db: AsyncSession = Depends(get_db)):
    """商家白名单校验失败直接 403。"""
    return ok(await AuthService.login(db, body=body, role="merchant", enforce_whitelist=True))


# ---------- 管理员登录（临时走同一路径，后续独立 password 登录） ----------

@router.post(
    "/auth/admin-login",
    response_model=BaseResponse[LoginOut],
    summary="管理员登录（临时：wx.login code → role=admin）",
)
async def admin_login(body: WxLoginIn, db: AsyncSession = Depends(get_db)):
    return ok(await AuthService.login(db, body=body, role="admin", enforce_whitelist=False))


# ---------- PC 后台管理员账号密码登录 ----------

@router.post(
    "/auth/admin-password-login",
    response_model=BaseResponse[LoginOut],
    summary="PC 后台管理员账号密码登录",
)
async def admin_password_login(body: AdminPasswordLoginIn, db: AsyncSession = Depends(get_db)):
    return ok(await AuthService.admin_password_login(db, body=body))


# ---------- 当前用户（DB 查回完整信息） ----------

@router.get(
    "/auth/me",
    response_model=BaseResponse[CurrentUserOut],
    summary="当前登录用户详情（含 DB 查回的 role、商家白名单等）",
)
async def me(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    obj = await UserService.get(db, user.payload.get("uid"))
    return ok(CurrentUserOut.model_validate(obj))


# ---------- 登出 ----------

@router.post(
    "/auth/logout",
    response_model=BaseResponse[None],
    summary="登出 —— 删除 Redis 会话",
)
async def logout(token: str = Depends(get_raw_token)):
    await AuthService.logout(token)
    return ok(None)
