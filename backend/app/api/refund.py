"""退款 API（Tag: 退款 Refund）。

路由：
  POST /refunds                      merchant/admin 发起退款
  POST /refunds/wechat-notify        微信退款异步回调（匿名）
  GET  /refunds?order_no=...         merchant/admin 查订单全部退款记录
  GET  /refunds/list                 merchant/admin 退款流水台账分页列表
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles
from app.core.response import BaseResponse, ok
from app.db.session import get_db
from app.schemas.common import PageResp
from app.schemas.refund import (
    CreateRefundIn,
    RefundOut,
    WechatRefundNotifyAcknowledgement,
)
from app.services.refund import RefundService

router = APIRouter(tags=["退款 Refund"])


@router.post("/refunds", response_model=RefundOut)
async def create_refund(
    body: CreateRefundIn,
    db: AsyncSession = Depends(get_db),
    operator=Depends(require_roles("merchant", "admin")),
) -> RefundOut:
    """商家对已支付订单发起退款（全额 / 部分）。"""
    svc = RefundService(db)
    return await svc.create_refund(body=body, operator_id=int(operator.payload["uid"]))


@router.post("/refunds/wechat-notify", response_model=WechatRefundNotifyAcknowledgement)
async def wechat_refund_notify(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> WechatRefundNotifyAcknowledgement:
    """微信退款异步回调（**匿名接口**，URL 配到商户后台）。"""
    headers = dict(request.headers)
    raw_body = (await request.body()).decode()
    svc = RefundService(db)
    return await svc.handle_wechat_notify(headers=headers, raw_body=raw_body)


@router.get("/refunds", response_model=list[RefundOut])
async def list_refunds(
    order_no: str,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_roles("merchant", "admin")),
) -> list[RefundOut]:
    """商家查询某订单的全部退款记录。"""
    svc = RefundService(db)
    return await svc.list_by_order(order_no=order_no)


@router.get(
    "/refunds/list",
    response_model=BaseResponse[PageResp[RefundOut]],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="退款流水台账分页列表",
)
async def refund_ledger(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: Optional[str] = Query(default=None, description="退款号 / 订单号模糊搜索"),
    status: Optional[str] = Query(default=None, description="pending / success / failed"),
    start_date: Optional[date] = Query(default=None, description="退款时间起始"),
    end_date: Optional[date] = Query(default=None, description="退款时间截止"),
    db: AsyncSession = Depends(get_db),
):
    svc = RefundService(db)
    items, total = await svc.page(
        page=page, page_size=page_size,
        keyword=keyword, status=status,
        start_date=start_date, end_date=end_date,
    )
    return ok(PageResp(items=items, total=total, page=page, page_size=page_size))
