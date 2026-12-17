"""套餐 schemas。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class ComboItemIn(BaseModel):
    goods_id: int
    sku_id: int | None = None
    quantity: int = 1


class ComboCreate(BaseModel):
    title: str
    main_image_url: str
    sale_price: Decimal
    lead_hours: int = 24
    daily_limit_total: int = 0
    allergen_tags: str | None = None
    detail_rich_text: str | None = None
    status: str = "off_shelf"
    items: list[ComboItemIn] = Field(default_factory=list)


class ComboUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str | None = None
    main_image_url: str | None = None
    sale_price: Decimal | None = None
    lead_hours: int | None = None
    daily_limit_total: int | None = None
    allergen_tags: str | None = None
    detail_rich_text: str | None = None
    status: str | None = None


class ComboOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    main_image_url: str
    sale_price: Decimal
    lead_hours: int
    daily_limit_total: int
    allergen_tags: str | None = None
    detail_rich_text: str | None = None
    status: str
    items: list[ComboItemOut] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ComboItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    combo_id: int
    goods_id: int
    sku_id: int | None = None
    quantity: int


class ComboBriefOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    main_image_url: str
    sale_price: Decimal
    status: str
    created_at: datetime | None = None
