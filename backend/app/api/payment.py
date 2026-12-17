"""支付 API（Tag: 支付 Payment）。

路由：
  POST /payments/create         buyer 发起支付（下单 + 返回前端参数）
  POST /payments/wechat-notify 微信异步回调（匿名，URL 配到商户后台）
  GET  /payments/{order_id}/status   buyer 查询自己订单的支付状态
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db.session import get_db
from app.schemas.common import IdResp
from app.schemas.payment import (
    CreatePaymentIn,
    PaymentStatusOut,
    WechatNotifyAcknowledgement,
    WechatPrepayOut,
)
from app.services.payment import PaymentService

router = APIRouter(tags=["支付 Payment"])


@router.post("/payments/create", response_model=WechatPrepayOut)
async def create_payment(
    body: CreatePaymentIn,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
) -> WechatPrepayOut:
    """买家对 pending_pay 订单发起支付。返回前端调起微信支付所需的 5 个参数。"""
    svc = PaymentService(db)
    return await svc.create_payment(
        order_no=body.order_no,
        current_buyer_id=int(current_user.payload["uid"]),
    )


@router.post("/payments/wechat-notify", response_model=WechatNotifyAcknowledgement)
async def wechat_notify(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WechatNotifyAcknowledgement:
    """
    微信支付异步回调（**匿名接口**，必须公网 HTTPS）。
    验签 → 解 resource → 幂等落 Payment → 推 Order.pending_pay → pending_confirm。
    重复回调（微信会重试 8 次）通过 transaction_id 幂等直接 ACK SUCCESS。
    """
    headers = dict(request.headers)
    raw_body = (await request.body()).decode()
    svc = PaymentService(db)
    return await svc.handle_wechat_notify(headers=headers, raw_body=raw_body)


@router.get("/payments/{order_id}/status", response_model=PaymentStatusOut)
async def get_payment_status(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
) -> PaymentStatusOut:
    """买家查询自己订单的支付状态（只能查自己的）。"""
    svc = PaymentService(db)
    return await svc.get_payment_status(
        order_id=order_id,
        current_buyer_id=int(current_user.payload["uid"]),
    )
