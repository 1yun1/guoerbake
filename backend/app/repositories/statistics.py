"""统计看板纯数据查询层（repository）。
只做 SELECT + 聚合，不含业务规则 / 权限判断 / 状态流转。
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, func, select, case
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, OrderItem
from app.models.user import User


# --------------------- 公共查询工具 ---------------------

# 计入统计的订单状态（已支付以上，排除 cancelled / aftersale）
_PAID_STATUSES = (
    "pending_confirm",
    "making",
    "ready_for_pickup",
    "delivering",
    "delivered",
    "completed",
)
_COMPLETED_STATUS = "completed"
_CANCELLED_STATUS = "cancelled"


def _base_filter(merchant_id: int | None):
    """基础过滤：非作废 + 非删除。"""
    conditions = [Order.is_void.is_(False), Order.is_deleted.is_(False)]
    if merchant_id is not None:
        conditions.append(Order.merchant_id == merchant_id)
    return conditions


# --------------------- 看板核心指标 ---------------------

async def agg_dashboard_card(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    merchant_id: int | None = None,
) -> dict:
    """
    时间范围内聚合：销售额 / 订单数 / 完成数 / 取消数 / 客单价 / 取消率 / 成本 / 毛利 / 毛利率。

    成本口径：实时配方 + 原料加权平均单价（不再用 Goods.material_cost 硬编码）。

    :param merchant_id: None 表示 admin 看全店；int 表示商家看自己的
    """
    start_dt = datetime.combine(start_date, datetime.min.time())
    # end_date 当天结束时刻，让 created_at <= end_date 完整覆盖
    end_dt = datetime.combine(end_date, datetime.max.time())

    # --- 主聚合：销售额 / 订单数 ---
    stmt = (
        select(
            # 已完成订单的 final_amount 合计 = 销售额
            func.coalesce(
                func.sum(
                    case(
                        (Order.status == _COMPLETED_STATUS, Order.final_amount),
                        else_=0,
                    )
                ),
                0,
            ).label("total_sales_amount"),
            # 已支付以上订单数
            func.coalesce(
                func.sum(case((Order.status.in_(_PAID_STATUSES), 1), else_=0)),
                0,
            ).label("total_order_count"),
            # 已完成订单数
            func.coalesce(
                func.sum(case((Order.status == _COMPLETED_STATUS, 1), else_=0)),
                0,
            ).label("completed_order_count"),
            # 已取消订单数
            func.coalesce(
                func.sum(case((Order.status == _CANCELLED_STATUS, 1), else_=0)),
                0,
            ).label("cancelled_order_count"),
        )
        .where(
            *_base_filter(merchant_id),
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
        )
    )

    result = (await db.execute(stmt)).one()
    total_sales = float(result.total_sales_amount)
    completed_count = result.completed_order_count or 0
    cancelled_count = result.cancelled_order_count or 0
    total_closed = completed_count + cancelled_count

    avg = round(total_sales / completed_count, 2) if completed_count else 0.0
    cancel_rate = round(cancelled_count / total_closed * 100, 2) if total_closed else 0.0

    # --- 成本聚合：基于实时配方 + 原料加权平均单价（替代 Goods.material_cost 硬编码） ---
    from app.repositories.raw_material import calc_period_total_cost

    total_cost_dec, not_configured_count = await calc_period_total_cost(
        db, start_dt, end_dt, merchant_id,
    )
    total_cost = float(total_cost_dec)

    gross_profit = round(total_sales - total_cost, 2)
    gross_profit_rate = round(gross_profit / total_sales * 100, 2) if total_sales else 0.0

    return {
        "total_sales_amount": total_sales,
        "total_cost_amount": total_cost,
        "gross_profit": gross_profit,
        "gross_profit_rate": gross_profit_rate,
        "total_order_count": result.total_order_count or 0,
        "completed_order_count": completed_count,
        "cancelled_order_count": cancelled_count,
        "avg_order_amount": avg,
        "cancel_rate": cancel_rate,
        "not_configured_goods_count": not_configured_count,
    }


# --------------------- 时间趋势 ---------------------

async def agg_trend_by_day(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    merchant_id: int | None = None,
) -> list[dict]:
    """按天聚合销售额 / 订单数 / 完成数。"""
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())

    day_expr = func.cast(Order.created_at, Date)

    stmt = (
        select(
            day_expr.label("day"),
            func.coalesce(
                func.sum(
                    case(
                        (Order.status == _COMPLETED_STATUS, Order.final_amount),
                        else_=0,
                    )
                ),
                0,
            ).label("sales_amount"),
            func.coalesce(
                func.sum(case((Order.status.in_(_PAID_STATUSES), 1), else_=0)),
                0,
            ).label("order_count"),
            func.coalesce(
                func.sum(case((Order.status == _COMPLETED_STATUS, 1), else_=0)),
                0,
            ).label("completed_count"),
        )
        .where(
            *_base_filter(merchant_id),
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
        )
        .group_by(day_expr)
        .order_by(day_expr)
    )

    rows = (await db.execute(stmt)).all()
    return [
        {
            "date": str(r.day),
            "sales_amount": float(r.sales_amount),
            "order_count": r.order_count or 0,
            "completed_count": r.completed_count or 0,
        }
        for r in rows
    ]


# --------------------- 热销商品 ---------------------

async def agg_hot_goods(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    top_n: int = 10,
    order_by: str = "quantity",
    merchant_id: int | None = None,
) -> list[dict]:
    """
    热销商品 TOP N。

    口径：已完成订单的 order_item 聚合（只有订单完成才算入热销）。
    """
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())

    order_expr = (
        func.sum(OrderItem.quantity).label("total_quantity")
        if order_by == "quantity"
        else func.sum(OrderItem.quantity * OrderItem.unit_price).label("total_amount")
    )

    order_col = (
        func.sum(OrderItem.quantity)
        if order_by == "quantity"
        else func.sum(OrderItem.quantity * OrderItem.unit_price)
    )

    stmt = (
        select(
            OrderItem.goods_id,
            OrderItem.goods_title,
            func.sum(OrderItem.quantity).label("total_quantity"),
            func.sum(OrderItem.quantity * OrderItem.unit_price).label("total_amount"),
        )
        .join(Order, OrderItem.order_id == Order.id)
        .where(
            *_base_filter(merchant_id),
            Order.status == _COMPLETED_STATUS,
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
            Order.is_void.is_(False),
            Order.is_deleted.is_(False),
            OrderItem.is_deleted.is_(False),
        )
        .group_by(OrderItem.goods_id, OrderItem.goods_title)
        .order_by(order_col.desc())
        .limit(top_n)
    )

    rows = (await db.execute(stmt)).all()
    return [
        {
            "goods_id": r.goods_id,
            "goods_title": r.goods_title,
            "total_quantity": r.total_quantity or 0,
            "total_amount": float(r.total_amount or 0),
        }
        for r in rows
    ]


# --------------------- 配送方式分布 ---------------------

async def agg_delivery_type(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    merchant_id: int | None = None,
) -> list[dict]:
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())

    stmt = (
        select(
            Order.delivery_type,
            func.count(Order.id).label("order_count"),
            func.coalesce(
                func.sum(
                    case(
                        (Order.status == _COMPLETED_STATUS, Order.final_amount),
                        else_=0,
                    )
                ),
                0,
            ).label("sales_amount"),
        )
        .where(
            *_base_filter(merchant_id),
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
        )
        .group_by(Order.delivery_type)
    )

    rows = (await db.execute(stmt)).all()
    return [
        {
            "delivery_type": r.delivery_type,
            "order_count": r.order_count or 0,
            "sales_amount": float(r.sales_amount),
        }
        for r in rows
    ]


# --------------------- 状态分布 ---------------------

async def agg_status_count(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    merchant_id: int | None = None,
) -> list[dict]:
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())

    stmt = (
        select(
            Order.status,
            func.count(Order.id).label("count"),
        )
        .where(
            *_base_filter(merchant_id),
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
        )
        .group_by(Order.status)
    )

    rows = (await db.execute(stmt)).all()
    return [{"status": r.status, "count": r.count or 0} for r in rows]


# --------------------- 经营汇总（商品 / 套餐 / 优惠券 / 退款） ---------------------

async def agg_operating_summary(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    merchant_id: int | None = None,
) -> dict:
    """
    全店经营汇总：
    - 商品总数 / 上架数 / SKU 总数
    - 套餐总数 / 上架数
    - 优惠券模板数 / 发放数 / 已使用数 / 优惠总金额
    - 退款笔数 / 退款金额
    - 退款中订单数
    """
    from sqlalchemy import join

    from app.models.combo import Combo, ComboItem
    from app.models.coupon import Coupon, UserCoupon
    from app.models.goods import Goods, GoodsSku
    from app.models.order import RefundRecord

    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())

    result: dict = {}

    # --- 商品 ---
    g_stmt = select(
        func.count(Goods.id).label("goods_total"),
        func.sum(case((Goods.status == "on_shelf", 1), else_=0)).label("goods_on_shelf"),
    ).where(Goods.is_deleted.is_(False))
    g_row = (await db.execute(g_stmt)).one()
    result["goods_total"] = g_row.goods_total or 0
    result["goods_on_shelf"] = g_row.goods_on_shelf or 0

    sku_stmt = select(func.count(GoodsSku.id)).where(
        GoodsSku.is_deleted.is_(False), Goods.is_deleted.is_(False)
    ).join(Goods, GoodsSku.goods_id == Goods.id)
    result["sku_total"] = (await db.execute(sku_stmt)).scalar_one() or 0

    # --- 套餐 ---
    c_stmt = select(
        func.count(Combo.id).label("combo_total"),
        func.sum(case((Combo.status == "on_shelf", 1), else_=0)).label("combo_on_shelf"),
    ).where(Combo.is_deleted.is_(False))
    c_row = (await db.execute(c_stmt)).one()
    result["combo_total"] = c_row.combo_total or 0
    result["combo_on_shelf"] = c_row.combo_on_shelf or 0

    # --- 优惠券 ---
    coupon_stmt = select(func.count(Coupon.id)).where(Coupon.is_deleted.is_(False))
    result["coupon_template_count"] = (await db.execute(coupon_stmt)).scalar_one() or 0

    uc_stmt = select(
        func.count(UserCoupon.id).label("issued_count"),
        func.sum(case((UserCoupon.status == 1, 1), else_=0)).label("used_count"),
        func.sum(case((UserCoupon.status == 0, 1), else_=0)).label("unused_count"),
        func.sum(case((UserCoupon.status == 2, 1), else_=0)).label("expired_count"),
    )
    uc_row = (await db.execute(uc_stmt)).one()
    result["coupon_issued_count"] = uc_row.issued_count or 0
    result["coupon_used_count"] = uc_row.used_count or 0
    result["coupon_unused_count"] = uc_row.unused_count or 0
    result["coupon_expired_count"] = uc_row.expired_count or 0

    # --- 退款 ---
    ref_stmt = select(
        func.count(RefundRecord.id).label("refund_count"),
        func.coalesce(func.sum(RefundRecord.refund_amount), 0).label("refund_amount"),
        func.sum(case((RefundRecord.status == "processing", 1), else_=0)).label("refund_processing"),
    ).where(
        RefundRecord.is_deleted.is_(False),
        RefundRecord.created_at >= start_dt,
        RefundRecord.created_at <= end_dt,
    )
    ref_row = (await db.execute(ref_stmt)).one()
    result["refund_count"] = ref_row.refund_count or 0
    result["refund_amount"] = float(ref_row.refund_amount or 0)
    result["refund_processing"] = ref_row.refund_processing or 0

    return result


# --------------------- 按月聚合 ---------------------

async def agg_trend_by_month(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    merchant_id: int | None = None,
) -> list[dict]:
    """按月聚合销售额 / 订单数 / 完成数。"""
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(end_date, datetime.max.time())

    # 用 DATE_FORMAT 兼容 MySQL，month_expr = "2026-12"
    month_expr = func.date_format(Order.created_at, "%Y-%m")

    stmt = (
        select(
            month_expr.label("month"),
            func.coalesce(
                func.sum(
                    case(
                        (Order.status == _COMPLETED_STATUS, Order.final_amount),
                        else_=0,
                    )
                ),
                0,
            ).label("sales_amount"),
            func.coalesce(
                func.sum(case((Order.status.in_(_PAID_STATUSES), 1), else_=0)),
                0,
            ).label("order_count"),
            func.coalesce(
                func.sum(case((Order.status == _COMPLETED_STATUS, 1), else_=0)),
                0,
            ).label("completed_count"),
        )
        .where(
            *_base_filter(merchant_id),
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
        )
        .group_by(month_expr)
        .order_by(month_expr)
    )

    rows = (await db.execute(stmt)).all()
    return [
        {
            "period": r.month,
            "sales_amount": float(r.sales_amount),
            "order_count": r.order_count or 0,
            "completed_count": r.completed_count or 0,
        }
        for r in rows
    ]
