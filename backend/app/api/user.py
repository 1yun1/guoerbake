"""用户管理路由：merchant 白名单管理（admin 权限）。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.deps import require_roles
from app.db.session import AsyncSession, get_db
from app.core.response import BaseResponse, ok
from app.schemas.common import PageResp
from app.schemas.user import MerchantWhitelistUpdate, UserBriefOut, UserOut
from app.services.user import UserService

router = APIRouter(tags=["用户 User"])


@router.get(
    "/users",
    response_model=BaseResponse[PageResp[UserBriefOut]],
    dependencies=[Depends(require_roles("admin"))],
    summary="admin：用户分页（可按 role 过滤）",
)
async def page(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    role: Optional[str] = Query(default=None, description="buyer / merchant / admin"),
    db: AsyncSession = Depends(get_db),
):
    items, total = await UserService.page(db, page=page, page_size=page_size, role=role)
    brief = [UserBriefOut.model_validate(u) for u in items]
    return ok(PageResp(items=brief, total=total, page=page, page_size=page_size))


@router.get(
    "/users/{user_id}",
    response_model=BaseResponse[UserOut],
    dependencies=[Depends(require_roles("admin"))],
    summary="admin：用户详情",
)
async def get(user_id: int, db: AsyncSession = Depends(get_db)):
    return ok(await UserService.get(db, user_id))


@router.put(
    "/users/{user_id}/merchant-whitelist",
    response_model=BaseResponse[UserOut],
    dependencies=[Depends(require_roles("admin"))],
    summary="admin：给某用户开/关商家白名单（自动同步 role：开→merchant，关→buyer）",
)
async def set_merchant_whitelist(
    user_id: int,
    body: MerchantWhitelistUpdate,
    db: AsyncSession = Depends(get_db),
):
    updated = await UserService.set_merchant_whitelist(db, user_id, body)
    return ok(UserOut.model_validate(updated))
