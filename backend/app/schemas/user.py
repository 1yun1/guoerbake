"""user 相关 schema（对外响应）。登录请求体放 auth.py。"""
from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict


class UserBriefOut(BaseModel):
    """用户精简信息（用于登录返回、列表等，不暴露 role 之外的敏感字段）。"""
    model_config = ConfigDict(from_attributes=True)
    id: int
    openid: str
    role: str
    nickname: str | None = None
    avatar_url: str | None = None


class UserOut(BaseModel):
    """用户完整信息（后台管理页面用）。"""
    model_config = ConfigDict(from_attributes=True)
    id: int
    openid: str
    unionid: str | None = None
    session_key: str | None = None
    role: str
    nickname: str | None = None
    avatar_url: str | None = None
    phone: str | None = None
    is_merchant_whitelisted: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MerchantWhitelistUpdate(BaseModel):
    """后台给某用户开关 merchant 白名单。"""
    is_merchant_whitelisted: bool
    # 同步改角色（白名单开 → role 变 merchant；关闭 → 回 buyer）
    role_override: str | None = None
