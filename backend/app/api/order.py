"""
订单路由。三端：
  买家：POST /orders · GET /orders/me · GET /orders/me/{id} · POST /orders/{id}/cancel
  商家：GET /merchant/orders · GET /merchant/orders/{id} · POST /merchant/orders/{id}/confirm · cancel · ready · delivered · complete · POST /merchant/pickup/verify
  admin：GET /admin/orders（汇总）

⚠️ 支付、退款、定时自动取消 —— 暂不动。
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query

from app.core.deps import CurrentUser, get_current_user, require_roles
from app.core.response import BaseResponse, ok
from app.db.session import AsyncSession, get_db
from app.schemas.common import PageResp
from app.schemas.order import (
    CreateOrder,
    OrderBriefOut,
    OrderCancelIn,
    OrderOut,
)
from app.services.order import OrderService

router = APIRouter(tags=["订单 Order"])


# =========================================================
# 买家端（buyer）
# =========================================================

@router.post(
    "/orders",
    response_model=BaseResponse[OrderOut],
    summary="买家：创建订单（含下单校验、金额计算、幂等）",
)
async def create(
    body: CreateOrder,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # 幂等键：前端传 UUID，后端查重复；若没传则不幂等（简单场景可接受）
    order, _items = await OrderService.create(
        db, buyer_id=int(user.payload["uid"]), body=body, idempotency_key=idempotency_key,
    )
    # 重新查完整订单（带 items / pickup_code）
    full = await OrderService.get_buyer(db, buyer_id=int(user.payload["uid"]), order_id=order.id)
    return ok(full)


@router.get(
    "/orders/me",
    response_model=BaseResponse[PageResp[OrderBriefOut]],
    summary="买家：我的订单列表",
)
async def buyer_list(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: Optional[str] = Query(default=None),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    items, total = await OrderService.page_buyer(
        db, buyer_id=int(user.payload["uid"]), page=page, page_size=page_size, status=status,
    )
    return ok(PageResp(items=[OrderBriefOut.model_validate(o) for o in items], total=total, page=page, page_size=page_size))


@router.get(
    "/orders/me/{order_id}",
    response_model=BaseResponse[OrderOut],
    summary="买家：订单详情",
)
async def buyer_detail(
    order_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return ok(await OrderService.get_buyer(db, buyer_id=int(user.payload["uid"]), order_id=order_id))


@router.post(
    "/orders/{order_id}/cancel",
    response_model=BaseResponse[OrderOut],
    summary="买家：取消订单（仅 pending_pay 状态可用）",
)
async def buyer_cancel(
    order_id: int,
    body: Optional[OrderCancelIn] = None,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await OrderService.buyer_cancel(
        db, buyer_id=int(user.payload["uid"]), order_id=order_id,
        reason=body.reason if body else None,
    )
    return ok(await OrderService.get_buyer(db, buyer_id=int(user.payload["uid"]), order_id=order_id))


# =========================================================
# 商家端（merchant）
# =========================================================

@router.get(
    "/merchant/orders",
    response_model=BaseResponse[PageResp[OrderBriefOut]],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：订单列表",
)
async def merchant_list(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None, description="订单号 / 买家昵称 / 手机号模糊搜索"),
    delivery_type: Optional[str] = Query(default=None, description="delivery / pickup"),
    start_date: Optional[date] = Query(default=None, description="下单日期起始"),
    end_date: Optional[date] = Query(default=None, description="下单日期截止"),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    items, total = await OrderService.page_merchant(
        db, merchant_id=int(user.payload["uid"]),
        page=page, page_size=page_size, status=status,
        keyword=keyword, delivery_type=delivery_type,
        start_date=start_date, end_date=end_date,
    )
    return ok(PageResp(items=[OrderBriefOut.model_validate(o) for o in items], total=total, page=page, page_size=page_size))


@router.get(
    "/merchant/orders/{order_id}",
    response_model=BaseResponse[OrderOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：订单详情",
)
async def merchant_detail(
    order_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return ok(await OrderService.get_merchant(db, merchant_id=int(user.payload["uid"]), order_id=order_id))


@router.post(
    "/merchant/orders/{order_id}/confirm",
    response_model=BaseResponse[OrderOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：接单（pending_confirm → making），自提订单同时生成取餐码",
)
async def merchant_confirm(
    order_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await OrderService.merchant_confirm(db, merchant_id=int(user.payload["uid"]), order_id=order_id)
    return ok(await OrderService.get_merchant(db, merchant_id=int(user.payload["uid"]), order_id=order_id))


@router.post(
    "/merchant/orders/{order_id}/cancel",
    response_model=BaseResponse[OrderOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：拒单 / 取消（pending_confirm / making 状态）",
)
async def merchant_cancel(
    order_id: int,
    body: Optional[OrderCancelIn] = None,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await OrderService.merchant_cancel(
        db, merchant_id=int(user.payload["uid"]), order_id=order_id,
        reason=body.reason if body else None,
    )
    return ok(await OrderService.get_merchant(db, merchant_id=int(user.payload["uid"]), order_id=order_id))


@router.post(
    "/merchant/orders/{order_id}/ready",
    response_model=BaseResponse[OrderOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：出餐 / 配送启动（自提 ready_for_pickup，配送 delivering）",
)
async def merchant_ready(
    order_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await OrderService.merchant_mark_ready(db, merchant_id=int(user.payload["uid"]), order_id=order_id)
    return ok(await OrderService.get_merchant(db, merchant_id=int(user.payload["uid"]), order_id=order_id))


@router.post(
    "/merchant/orders/{order_id}/delivered",
    response_model=BaseResponse[OrderOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：标记已送达（delivering → delivered）",
)
async def merchant_delivered(
    order_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await OrderService.merchant_mark_delivered(db, merchant_id=int(user.payload["uid"]), order_id=order_id)
    return ok(await OrderService.get_merchant(db, merchant_id=int(user.payload["uid"]), order_id=order_id))


@router.post(
    "/merchant/orders/{order_id}/complete",
    response_model=BaseResponse[OrderOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：标记完成（delivered → completed，配送订单专用）",
)
async def merchant_complete(
    order_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await OrderService.merchant_complete(db, merchant_id=int(user.payload["uid"]), order_id=order_id)
    return ok(await OrderService.get_merchant(db, merchant_id=int(user.payload["uid"]), order_id=order_id))


@router.post(
    "/merchant/pickup/verify",
    response_model=BaseResponse[OrderOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="商家：手动输入取餐码核销（自提订单专用）",
)
async def merchant_verify_pickup(
    code_text: str = Query(..., description="数字取餐码，如 1204-001"),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    order = await OrderService.merchant_verify_pickup(db, merchant_id=int(user.payload["uid"]), code_text=code_text)
    return ok(await OrderService.get_merchant(db, merchant_id=int(user.payload["uid"]), order_id=order.id))


# =========================================================
# admin 汇总
# =========================================================

@router.get(
    "/admin/orders",
    response_model=BaseResponse[PageResp[OrderBriefOut]],
    dependencies=[Depends(require_roles("admin"))],
    summary="admin：全量订单汇总",
)
async def admin_list(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    status: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None, description="订单号 / 买家昵称 / 手机号模糊搜索"),
    delivery_type: Optional[str] = Query(default=None, description="delivery / pickup"),
    start_date: Optional[date] = Query(default=None, description="下单日期起始"),
    end_date: Optional[date] = Query(default=None, description="下单日期截止"),
    db: AsyncSession = Depends(get_db),
):
    items, total = await OrderService.page_admin(
        db, page=page, page_size=page_size, status=status,
        keyword=keyword, delivery_type=delivery_type,
        start_date=start_date, end_date=end_date,
    )
    return ok(PageResp(items=[OrderBriefOut.model_validate(o) for o in items], total=total, page=page, page_size=page_size))
