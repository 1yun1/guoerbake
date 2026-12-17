"""原料管理 + 采购 + 配方 + 成本核算 Schema。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


# ======================================================================
# 原料主数据
# ======================================================================

class RawMaterialCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64, description="原料名称")
    unit: str = Field(default="g", max_length=16, description="计量单位：g/kg/个/份")
    remark: str | None = None


class RawMaterialUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = None
    unit: str | None = None
    remark: str | None = None


class RawMaterialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    unit: str
    remark: str | None
    created_at: datetime | None = None


class RawMaterialBrief(BaseModel):
    """下拉选择等精简版。"""
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    unit: str


# ======================================================================
# 采购记录
# ======================================================================

class PurchaseCreate(BaseModel):
    material_id: int
    purchase_date: date
    quantity: float = Field(gt=0, description="采购数量")
    unit_price: Decimal = Field(gt=0, description="采购单价")
    supplier: str | None = None
    remark: str | None = None


class PurchaseUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    purchase_date: date | None = None
    quantity: float | None = Field(default=None, gt=0)
    unit_price: Decimal | None = Field(default=None, gt=0)
    supplier: str | None = None
    remark: str | None = None


class PurchaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    material_id: int
    material_name: str | None = None
    unit: str | None = None
    purchase_date: datetime
    quantity: float
    unit_price: Decimal
    total_amount: Decimal
    supplier: str | None = None
    remark: str | None = None
    created_at: datetime | None = None


# ======================================================================
# 配方
# ======================================================================

class RecipeItem(BaseModel):
    material_id: int
    quantity: float = Field(gt=0, description="一份商品消耗数量")


class RecipeUpsert(BaseModel):
    """批量覆盖一份商品的配方（不传的原料会被清空）。"""
    model_config = ConfigDict(extra="ignore")
    goods_id: int
    sku_id: int | None = None
    items: list[RecipeItem] = Field(default_factory=list)


class RecipeRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    goods_id: int
    sku_id: int | None = None
    material_id: int
    material_name: str | None = None
    unit: str | None = None
    quantity: float
    # 运行时计算字段（不在 ORM 上）
    avg_price: Decimal | None = None
    subtotal: Decimal | None = None


# ======================================================================
# 成本核算（Dashboard / 配方成本明细）
# ======================================================================

class MaterialAvgPrice(BaseModel):
    """单个原料的加权平均单价。"""
    material_id: int
    material_name: str
    unit: str
    total_qty: float
    total_amount: Decimal
    avg_price: Decimal


class GoodsCostOut(BaseModel):
    """单份商品配方成本明细。"""
    goods_id: int
    goods_title: str
    sku_id: int | None = None
    sku_name: str | None = None
    recipe_cost: Decimal
    rows: list[RecipeRowOut]


class CostDashboardOut(BaseModel):
    """Dashboard 成本聚合（与 statistics 接口集成）。"""
    period_total_cost: Decimal
    not_configured_goods_count: int
    message: str | None = None
