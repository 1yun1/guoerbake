"""店铺配置 schemas。单行表 upsert 语义。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict


class ShopConfigUpsert(BaseModel):
    model_config = ConfigDict(extra="ignore")

    shop_name: str | None = None
    business_hours: dict[str, Any] | None = None
    order_cutoff_time: str | None = None
    delivery_rules: dict[str, Any] | None = None
    pickup_points: list[Any] | None = None
    order_timeout_seconds: int | None = None
    announcement_rich_text: str | None = None
    deposit_enabled: bool | None = None
    deposit_ratio: Decimal | None = None


class ShopConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    shop_name: str
    business_hours: dict[str, Any]
    order_cutoff_time: str
    delivery_rules: dict[str, Any]
    pickup_points: list[Any]
    order_timeout_seconds: int
    announcement_rich_text: str | None = None
    deposit_enabled: bool
    deposit_ratio: Decimal
    created_at: datetime | None = None
    updated_at: datetime | None = None
