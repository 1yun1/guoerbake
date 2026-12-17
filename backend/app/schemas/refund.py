"""退款模块 Pydantic Schema。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class CreateRefundIn(BaseModel):
    """商家对已支付订单发起退款（全额 / 部分）。"""
    model_config = ConfigDict(extra="forbid")

    order_no: str = Field(..., description="订单号（O 开头）")
    refund_type: str = Field(default="full", description="full 全额 / partial 部分")
    refund_amount: Decimal | None = Field(default=None, description="部分退款时必填，全额可省略（自动=订单实付）")
    reason: str = Field(default="", description="退款原因，最多 200 字")


class RefundOut(BaseModel):
    """退款记录对外返回。"""
    model_config = ConfigDict(from_attributes=True)

    refund_no: str
    order_no: str | None = None
    refund_type: str
    refund_amount: Decimal
    status: str
    reason: str | None = None
    created_at: datetime
    transaction_refund_id: str | None = None


class WechatRefundNotifyAcknowledgement(BaseModel):
    """退款回调 ACK。"""
    code: str
    message: str = "成功"
