"""auth 相关请求 / 响应 schema。"""
from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


# ---------- 微信 code2session 登录 ----------

class WxLoginIn(BaseModel):
    """
    买家 / 商家登录入参。前端调 wx.login 拿到 code 后直接传。
    后端走 code2session 换 openid → 查 user 表 → 发 JWT。
    """
    code: str = Field(..., min_length=1, description="wx.login 返回的 code")
    # 可选：首次登录时前端带昵称头像，后端自动创建 user 时用
    nickname: str | None = None
    avatar_url: str | None = None


# ---------- PC 后台管理员账号密码登录 ----------

class AdminPasswordLoginIn(BaseModel):
    """PC 管理后台管理员账号密码登录入参。"""
    username: str = Field(..., min_length=1, max_length=32, description="管理员用户名")
    password: str = Field(..., min_length=1, max_length=64, description="密码")


class LoginOut(BaseModel):
    """登录成功返回。"""
    token: str
    token_type: str = "Bearer"
    expires_in: int
    # 内联 UserBriefOut 字段，避免循环引用 + model_rebuild 静默失败
    id: int
    openid: str
    role: str
    nickname: str | None = None
    avatar_url: str | None = None


# ---------- 当前用户详情 ----------

class CurrentUserOut(BaseModel):
    """Authorization 注入的当前用户完整信息（含 DB 查回的 role、商家白名单等）。"""
    model_config = ConfigDict(from_attributes=True)
    id: int
    openid: str
    unionid: str | None = None
    role: str
    nickname: str | None = None
    avatar_url: str | None = None
    phone: str | None = None
    is_merchant_whitelisted: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None
