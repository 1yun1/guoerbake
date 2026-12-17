"""优惠券路由。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.deps import require_roles
from app.core.response import BaseResponse, ok
from app.db.session import AsyncSession, get_db
from app.schemas.common import PageResp
from app.schemas.coupon import CouponBriefOut, CouponCreate, CouponOut, CouponUpdate
from app.services.coupon import CouponService

router = APIRouter(tags=["优惠券 Coupon"])


@router.get(
    "/coupons",
    response_model=BaseResponse[PageResp[CouponBriefOut]],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：优惠券分页",
)
async def page(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    status: Optional[int] = Query(default=None, description="0 停用 / 1 启用"),
    keyword: Optional[str] = Query(default=None, description="按 name 模糊搜索"),
    db: AsyncSession = Depends(get_db),
):
    items, total = await CouponService.page(
        db, page=page, page_size=page_size, status=status, keyword=keyword
    )
    brief = [
        CouponBriefOut.model_validate(
            {k: getattr(c, k) for k in CouponBriefOut.model_fields.keys()}
        )
        for c in items
    ]
    return ok(PageResp(items=brief, total=total, page=page, page_size=page_size))


@router.post(
    "/coupons",
    response_model=BaseResponse[CouponOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：新增优惠券",
)
async def create(body: CouponCreate, db: AsyncSession = Depends(get_db)):
    return ok(await CouponService.create(db, body))


@router.get(
    "/coupons/{coupon_id}",
    response_model=BaseResponse[CouponOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：优惠券详情",
)
async def get(coupon_id: int, db: AsyncSession = Depends(get_db)):
    return ok(await CouponService.get(db, coupon_id))


@router.put(
    "/coupons/{coupon_id}",
    response_model=BaseResponse[CouponOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：更新优惠券",
)
async def update(coupon_id: int, body: CouponUpdate, db: AsyncSession = Depends(get_db)):
    return ok(await CouponService.update(db, coupon_id, body))


@router.delete(
    "/coupons/{coupon_id}",
    response_model=BaseResponse[None],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：软删除优惠券",
)
async def delete(coupon_id: int, db: AsyncSession = Depends(get_db)):
    await CouponService.delete(db, coupon_id)
    return ok(None)
