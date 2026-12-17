"""订单导出相关 schema。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class OrderExportQuery(BaseModel):
    """订单导出筛选条件。"""
    start_date: date | None = Field(default=None, description="下单日期起始")
    end_date: date | None = Field(default=None, description="下单日期截止")
    status: str | None = Field(default=None, description="订单状态过滤")
    delivery_type: str | None = Field(default=None, description="delivery / pickup")
    buyer_keyword: str | None = Field(default=None, description="买家昵称 / 手机号模糊搜索")


class OrderExportRow(BaseModel):
    """导出 Excel 的行（扁平结构，避免嵌套）。"""
    order_no: str
    created_at: str
    buyer_nickname: str | None = None
    buyer_phone: str | None = None
    delivery_type: str
    status: str
    reserve_date: str | None = None
    reserve_time: str | None = None
    goods_summary: str
    goods_amount: Decimal = Field(decimal_places=2)
    freight_amount: Decimal = Field(decimal_places=2)
    discount_amount: Decimal = Field(decimal_places=2)
    final_amount: Decimal = Field(decimal_places=2)
    remark: str | None = None
    cancel_reason: str | None = None
    completed_at: str | None = None
