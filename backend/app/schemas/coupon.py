"""优惠券 schemas。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class CouponCreate(BaseModel):
    name: str
    discount_type: str = Field(..., description="fixed 固定金额 / percent 百分比")
    discount_value: Decimal
    min_amount: Decimal = Decimal("0.00")
    scope: int = 0
    scope_ids: list[int] | None = None
    total_count: int = 0
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    status: int = 1
    remark: str | None = None


class CouponUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None
    discount_type: str | None = None
    discount_value: Decimal | None = None
    min_amount: Decimal | None = None
    scope: int | None = None
    scope_ids: list[int] | None = None
    total_count: int | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    status: int | None = None
    remark: str | None = None


class CouponOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    discount_type: str
    discount_value: Decimal
    min_amount: Decimal
    scope: int
    scope_ids: list[int] | None = None
    total_count: int
    remain_count: int
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    status: int
    remark: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CouponBriefOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    discount_type: str
    discount_value: Decimal
    min_amount: Decimal
    scope: int
    scope_ids: list[int] | None = None
    total_count: int
    remain_count: int
    status: int
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    created_at: datetime | None = None
