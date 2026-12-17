"""统计看板相关请求 / 响应 schema。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


# --------------------- 公共入参 ---------------------

class DateRangeQuery(BaseModel):
    """统计通用时间范围（闭区间）。"""
    start_date: date = Field(..., description="开始日期")
    end_date: date = Field(..., description="结束日期")

    def date_range_str(self) -> str:
        """用于文件命名 / 日志。"""
        return f"{self.start_date}_{self.end_date}"


class HotGoodsQuery(DateRangeQuery):
    """热销商品查询。"""
    top_n: int = Field(default=10, ge=1, le=50, description="返回前 N 名")
    order_by: str = Field(default="quantity", pattern="^(quantity|amount)$", description="按销量 / 销售额排序")


# --------------------- Dashboard 核心指标 ---------------------

class DashboardCardOut(BaseModel):
    """看板顶部指标卡片。"""
    total_sales_amount: Decimal = Field(decimal_places=2, description="总销售额（已完成订单 final_amount 合计）")
    total_cost_amount: Decimal = Field(decimal_places=2, default=0, description="原料总成本")
    gross_profit: Decimal = Field(decimal_places=2, default=0, description="毛利 = 销售额 - 成本")
    gross_profit_rate: float = Field(default=0, description="毛利率 %")
    total_order_count: int = Field(description="订单总数（已支付以上，排除 cancelled）")
    completed_order_count: int = Field(description="已完成订单数")
    cancelled_order_count: int = Field(description="已取消订单数")
    avg_order_amount: Decimal = Field(decimal_places=2, description="客单价 = 销售额 / 完成订单数")
    cancel_rate: float = Field(description="取消率 = 取消 / (完成 + 取消) * 100%")


class DashboardOverviewOut(BaseModel):
    """概览卡片（今日 vs 昨日，本周 vs 上周）。"""
    today: DashboardCardOut
    yesterday: DashboardCardOut
    this_week: DashboardCardOut
    last_week: DashboardCardOut


# --------------------- 趋势图 ---------------------

class TrendPoint(BaseModel):
    """单天数据点。"""
    date: str  # YYYY-MM-DD
    sales_amount: Decimal = Field(decimal_places=2)
    order_count: int
    completed_count: int


class TrendOut(BaseModel):
    """时间趋势序列。"""
    points: list[TrendPoint]


# --------------------- 热销商品 ---------------------

class HotGoodsItem(BaseModel):
    goods_id: int
    goods_title: str
    total_quantity: int
    total_amount: Decimal = Field(decimal_places=2)


class HotGoodsOut(BaseModel):
    items: list[HotGoodsItem]


# --------------------- 配送方式分布 ---------------------

class DeliveryTypeItem(BaseModel):
    delivery_type: str  # delivery / pickup
    order_count: int
    sales_amount: Decimal = Field(decimal_places=2)


class DeliveryTypeOut(BaseModel):
    items: list[DeliveryTypeItem]


# --------------------- 状态分布 ---------------------

class StatusCountItem(BaseModel):
    status: str
    count: int


class StatusCountOut(BaseModel):
    items: list[StatusCountItem]
