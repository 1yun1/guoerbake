"""订单 schemas。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


# =========================================================
# 下单请求
# =========================================================

class OrderItemIn(BaseModel):
    """买家 cart 里单条。price 由后端查 SKU 算，前端无权指定。"""
    goods_id: int
    sku_id: int | None = None
    quantity: int = Field(default=1, ge=1, le=99)


class CreateOrder(BaseModel):
    delivery_type: str = Field(..., description="delivery 配送 / pickup 自提")
    reserve_date: date
    reserve_time: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="HH:MM")

    items: list[OrderItemIn] = Field(..., min_length=1, description="至少 1 件商品")

    # 自提 / 配送二选一
    receiver_name: str | None = None
    receiver_phone: str | None = None
    receiver_address: str | None = None
    pickup_point: str | None = None

    remark: str | None = Field(default=None, max_length=500)
    # README 强制二次确认
    allergen_confirmed: bool = True

    # 可选的已发放优惠券实例 id（user_coupon.id），不传则不使用优惠券
    user_coupon_id: int | None = Field(default=None, description="用户优惠券实例 id")

    @field_validator("delivery_type")
    @classmethod
    def check_delivery_type(cls, v: str) -> str:
        if v not in ("delivery", "pickup"):
            raise ValueError("delivery_type 必须是 delivery 或 pickup")
        return v

    @field_validator("items")
    @classmethod
    def items_not_empty(cls, v: list) -> list:
        if not v:
            raise ValueError("items 不能为空")
        return v


# =========================================================
# 状态流转请求
# =========================================================

class OrderStatusIn(BaseModel):
    target: str = Field(..., description="目标状态：详见 Order 状态机注释")


class OrderCancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


# =========================================================
# 响应
# =========================================================

class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    goods_id: int
    sku_id: int | None = None
    goods_title: str
    spec_name: str | None = None
    quantity: int
    unit_price: Decimal
    subtotal: Decimal


class PickupCodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code_text: str
    status: str


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    order_no: str
    buyer_id: int
    merchant_id: int | None = None
    delivery_type: str
    status: str
    reserve_date: date | None = None
    reserve_time: str | None = None
    goods_amount: Decimal
    freight_amount: Decimal
    discount_amount: Decimal
    deposit_amount: Decimal
    final_amount: Decimal
    receiver_name: str | None = None
    receiver_phone: str | None = None
    receiver_address: str | None = None
    pickup_point: str | None = None
    remark: str | None = None
    allergen_confirmed: bool
    ai_tags: dict | None = None
    ai_tags_reviewed: bool
    paid_at: str | None = None
    merchant_confirmed_at: str | None = None
    completed_at: str | None = None
    cancelled_at: str | None = None
    cancel_reason: str | None = None
    is_void: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None
    items: list[OrderItemOut] = []
    pickup_code: PickupCodeOut | None = None


class OrderBriefOut(BaseModel):
    """订单列表精简版。"""
    model_config = ConfigDict(from_attributes=True)
    id: int
    order_no: str
    buyer_id: int | None = None
    buyer_nickname: str | None = None
    buyer_phone: str | None = None
    delivery_type: str
    status: str
    goods_amount: Decimal
    final_amount: Decimal
    reserve_date: date | None = None
    reserve_time: str | None = None
    remark: str | None = None
    created_at: datetime | None = None
    items: list[OrderItemOut] = []  # 列表时也需要展示商品名
