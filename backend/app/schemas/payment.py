"""支付模块 Pydantic Schema。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CreatePaymentIn(BaseModel):
    """买家对 pending_pay 订单发起支付。"""
    model_config = ConfigDict(extra="forbid")

    order_no: str = Field(..., description="订单号（O 开头）")


class WechatPrepayOut(BaseModel):
    """下单成功 → 返回给前端的微信参数 + 支付单信息。"""
    model_config = ConfigDict(from_attributes=True)

    order_no: str
    payment_no: str
    amount: Decimal                 # 元
    expire_seconds: int = 1800      # 30 分钟过期

    # 小程序调起支付 5 参数
    timeStamp: str
    nonceStr: str
    package: str
    signType: str
    paySign: str


class PaymentStatusOut(BaseModel):
    """支付状态查询。"""
    model_config = ConfigDict(from_attributes=True)

    order_no: str
    order_status: str
    payment_status: str             # pending / success / failed / refunded
    paid_at: datetime | None = None
    transaction_id: str | None = None
    payment_amount: Decimal = Field(description="支付金额（元）")


class WechatNotifyAcknowledgement(BaseModel):
    """回调处理完返回给微信的 ACK。"""
    code: Literal["SUCCESS", "FAIL"]
    message: str = "成功"
