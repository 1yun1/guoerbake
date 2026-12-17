"""
商品 schemas。动态规格：dimensions 数组 × 每个维度下 options 数组，
Service 层负责根据规格笛卡尔积自动生成 SKU。
⚠️ 严禁写死 size / flavor 这类全局固定字段。
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


# =========================================================
# 动态规格子项（请求）
# =========================================================
class SpecOptionIn(BaseModel):
    option_name: str
    sort_order: int = 0
    price_delta: Decimal = Decimal("0.00")


class SpecDimIn(BaseModel):
    dim_name: str
    sort_order: int = 0
    options: list[SpecOptionIn] = Field(default_factory=list)


class GoodsCreate(BaseModel):
    category_id: int | None = None
    title: str
    main_image_url: str
    images: list[str] = Field(default_factory=list)
    status: str = "off_shelf"  # draft / on_shelf / off_shelf
    goods_price: Decimal | None = None  # 无规格时直接标价
    material_cost: Decimal = Decimal("0.00")  # 原料成本，用于毛利核算
    lead_hours: int = 24
    available_dates: dict[str, Any] = Field(
        default_factory=lambda: {"weekdays": [1, 2, 3, 4, 5, 6, 7], "exclude": []},
    )
    daily_limit_total: int = 0
    daily_limit_per_user: int = 0
    allergen_tags: str | None = None
    detail_rich_text: str | None = None
    sort_order: int = 0

    # 动态规格（子表），数组为空 → 前端不渲染任何规格 UI
    dimensions: list[SpecDimIn] = Field(default_factory=list)


class GoodsUpdate(BaseModel):
    """商品部分字段更新。规格变更走独立的 dim/option 接口，避免整包替换误删。"""
    model_config = ConfigDict(extra="ignore")

    category_id: int | None = None
    title: str | None = None
    main_image_url: str | None = None
    images: list[str] | None = None
    status: str | None = None
    goods_price: Decimal | None = None
    material_cost: Decimal | None = None
    lead_hours: int | None = None
    available_dates: dict[str, Any] | None = None
    daily_limit_total: int | None = None
    daily_limit_per_user: int | None = None
    allergen_tags: str | None = None
    detail_rich_text: str | None = None
    sort_order: int | None = None


# 规格维度 / 选项 / SKU 独立更新请求
class SpecDimUpsert(BaseModel):
    """新增 / 更新规格维度（传 id 表示更新，不传表示新增）。"""
    id: int | None = None
    dim_name: str
    sort_order: int = 0


class SpecOptionUpsert(BaseModel):
    id: int | None = None
    option_name: str
    sort_order: int = 0
    price_delta: Decimal = Decimal("0.00")


class SpecOptionReorder(BaseModel):
    option_ids: list[int]  # 数组顺序即 sort_order


# =========================================================
# 响应
# =========================================================
class GoodsSpecOptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    option_name: str
    sort_order: int
    price_delta: Decimal


class GoodsSpecDimOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    dim_name: str
    sort_order: int
    options: list[GoodsSpecOptionOut] = []


class GoodsSkuOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    spec_option_ids: list[int]
    spec_name: str
    sku_code: str | None = None
    sale_price: Decimal
    material_cost: Decimal | None = None
    stock: int
    status: int


class GoodsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    category_id: int | None = None
    title: str
    main_image_url: str
    images: list[str]
    status: str
    goods_price: Decimal | None = None
    material_cost: Decimal = Decimal("0.00")
    lead_hours: int
    available_dates: dict[str, Any]
    daily_limit_total: int
    daily_limit_per_user: int
    allergen_tags: str | None = None
    detail_rich_text: str | None = None
    sort_order: int
    sales_count: int
    created_at: datetime | None = None
    updated_at: datetime | None = None
    dimensions: list[GoodsSpecDimOut] = []
    skus: list[GoodsSkuOut] = []


class GoodsBriefOut(BaseModel):
    """列表页精简版，不返回 dimensions / skus。"""
    model_config = ConfigDict(from_attributes=True)
    id: int
    category_id: int | None = None
    title: str
    main_image_url: str
    status: str
    goods_price: Decimal | None = None
    material_cost: Decimal = Decimal("0.00")
    sort_order: int
    sales_count: int
    created_at: datetime | None = None
