"""订单 Excel 导出业务逻辑。
- 支持按日期范围 / 状态 / 配送方式 / 买家关键词筛选
- 权限：merchant 只导出自己的订单，admin 可导出全店
- 生成 .xlsx 文件（openpyxl），返回 FastAPI StreamingResponse
"""
from __future__ import annotations

import io
from datetime import datetime
from typing import Dict

from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.models.order import Order, OrderItem
from app.models.user import User
from app.schemas.export import OrderExportQuery


class ExportService:
    """订单 Excel 导出。"""

    EXCEL_HEADERS = [
        "订单号",
        "下单时间",
        "买家昵称",
        "买家手机号",
        "配送方式",
        "订单状态",
        "预定日期",
        "预定时间",
        "商品明细",
        "商品小计",
        "运费",
        "优惠",
        "应付金额",
        "买家备注",
        "取消原因",
        "完成时间",
    ]

    STATUS_CN_MAP = {
        "pending_pay": "待付款",
        "pending_confirm": "待确认",
        "making": "制作中",
        "ready_for_pickup": "已出餐",
        "delivering": "配送中",
        "delivered": "已送达",
        "completed": "已完成",
        "cancelled": "已取消",
        "aftersale": "售后中",
    }

    DELIVERY_CN_MAP = {
        "delivery": "配送",
        "pickup": "自提",
    }

    def __init__(self, db: AsyncSession, current_user: CurrentUser | None = None):
        self.db = db
        self.current_user = current_user

    @property
    def merchant_id_scope(self) -> int | None:
        if self.current_user is None:
            return None
        if self.current_user.role == "merchant":
            return self.current_user.payload.get("uid")
        return None

    # --------------------- 主流程 ---------------------

    async def export_orders(self, q: OrderExportQuery) -> StreamingResponse:
        """按筛选条件查询订单 → 批量查买家/明细 → 写 Excel → 返回 StreamingResponse。

        空数据集时返回仅有表头的 .xlsx（HTTP 200 + application/vnd.openxmlformats-officedocument.spreadsheetml.sheet）。
        """
        orders = await self._fetch_orders(q)
        buyer_map = await self._batch_fetch_buyers([o.buyer_id for o in orders])
        items_map = await self._batch_fetch_items([o.id for o in orders])
        xlsx_bytes = self._build_xlsx(orders, buyer_map, items_map)

        filename = self._build_filename(q)
        return StreamingResponse(
            content=iter([xlsx_bytes]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    # --------------------- DB 查询 ---------------------

    async def _fetch_orders(self, q: OrderExportQuery) -> list[Order]:
        conditions = [
            Order.is_void.is_(False),
            Order.is_deleted.is_(False),
            OrderItem.is_deleted.is_(False),
        ]

        if self.merchant_id_scope is not None:
            conditions.append(Order.merchant_id == self.merchant_id_scope)
        if q.start_date is not None:
            conditions.append(Order.created_at >= datetime.combine(q.start_date, datetime.min.time()))
        if q.end_date is not None:
            conditions.append(Order.created_at <= datetime.combine(q.end_date, datetime.max.time()))
        if q.status is not None:
            conditions.append(Order.status == q.status)
        if q.delivery_type is not None:
            conditions.append(Order.delivery_type == q.delivery_type)
        if q.buyer_keyword:
            keyword = f"%{q.buyer_keyword}%"
            conditions.append(
                (User.nickname.ilike(keyword)) | (User.phone.ilike(keyword))
            )

        stmt = (
            select(Order)
            .join(User, Order.buyer_id == User.id)
            .where(*conditions)
            .order_by(Order.created_at.desc())
            .limit(5000)
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().unique().all())

    async def _batch_fetch_buyers(self, buyer_ids: list[int]) -> Dict[int, User]:
        """批量查买家基本信息（昵称、手机号），返回 {user_id: User} 字典。"""
        if not buyer_ids:
            return {}
        stmt = select(User).where(User.id.in_(buyer_ids))
        result = await self.db.execute(stmt)
        return {u.id: u for u in result.scalars().all()}

    async def _batch_fetch_items(self, order_ids: list[int]) -> Dict[int, list[OrderItem]]:
        """批量查订单明细，返回 {order_id: [OrderItem, ...]}。

        Order 模型未定义 items relationship（避免双向维护），这里独立 JOIN。
        """
        if not order_ids:
            return {}
        stmt = select(OrderItem).where(
            OrderItem.order_id.in_(order_ids),
            OrderItem.is_deleted.is_(False),
        )
        result = await self.db.execute(stmt)
        items_by_order: Dict[int, list[OrderItem]] = {}
        for it in result.scalars().all():
            items_by_order.setdefault(it.order_id, []).append(it)
        return items_by_order

    # --------------------- Excel 构建 ---------------------

    def _build_xlsx(
        self,
        orders: list[Order],
        buyer_map: Dict[int, User],
        items_map: Dict[int, list[OrderItem]],
    ) -> bytes:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "订单列表"

        ws.append(self.EXCEL_HEADERS)

        for order in orders:
            items = items_map.get(order.id, [])
            goods_summary = "; ".join(
                f"{it.goods_title}×{it.quantity}" for it in items
            ) if items else ""

            buyer = buyer_map.get(order.buyer_id)
            buyer_nickname = buyer.nickname if buyer else ""
            buyer_phone = buyer.phone if buyer else ""

            ws.append([
                order.order_no,
                order.created_at.strftime("%Y-%m-%d %H:%M:%S") if order.created_at else "",
                buyer_nickname or "",
                buyer_phone or "",
                self.DELIVERY_CN_MAP.get(order.delivery_type, order.delivery_type),
                self.STATUS_CN_MAP.get(order.status, order.status),
                str(order.reserve_date) if order.reserve_date else "",
                order.reserve_time or "",
                goods_summary,
                float(order.goods_amount),
                float(order.freight_amount),
                float(order.discount_amount),
                float(order.final_amount),
                order.remark or "",
                order.cancel_reason or "",
                order.completed_at.strftime("%Y-%m-%d %H:%M:%S") if order.completed_at else "",
            ])

        # 自适应列宽
        for col_cells in ws.columns:
            col_letter = col_cells[0].column_letter
            max_len = max((len(str(c.value or "")) for c in col_cells), default=8)
            ws.column_dimensions[col_letter].width = min(max_len + 4, 50)

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def _build_filename(self, q: OrderExportQuery) -> str:
        from datetime import date

        today = date.today().strftime("%Y%m%d")
        range_str = ""
        if q.start_date and q.end_date:
            range_str = f"_{q.start_date}_{q.end_date}"
        elif q.start_date:
            range_str = f"_{q.start_date}_"
        elif q.end_date:
            range_str = f"__{q.end_date}"

        return f"orders_{today}{range_str}.xlsx"

    # --------------------- 统计汇总导出 ---------------------

    VALID_SHEETS = {"summary", "metrics", "hotgoods", "trend"}

    async def export_statistics(self, q, stat_svc, sheets_list=None) -> StreamingResponse:
        """经营统计汇总导出 — 多 sheet。

        Args:
            q: DateRangeQuery
            stat_svc: StatisticsService 实例
            sheets_list: 可选的 sheet key 列表（summary/metrics/hotgoods/trend），None 时导出全部
        """
        # 解析 sheets
        if sheets_list is None:
            selected = self.VALID_SHEETS
        else:
            selected = set(sheets_list) & self.VALID_SHEETS
            if not selected:
                selected = self.VALID_SHEETS

        summary = await stat_svc.operating_summary(q)
        dashboard = (await stat_svc.dashboard_card(q)).model_dump()
        hot_goods = (await stat_svc.hot_goods(type("Q", (), {"start_date": q.start_date, "end_date": q.end_date, "top_n": 20, "order_by": "quantity"})())).model_dump()
        trend = (await stat_svc.trend(q)).model_dump()
        xlsx_bytes = self._build_statistics_xlsx(summary, dashboard, hot_goods, trend, selected)

        today = q.start_date.strftime("%Y%m%d") if q.start_date else ""
        filename = f"statistics_{today}.xlsx"
        return StreamingResponse(
            content=iter([xlsx_bytes]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    def _build_statistics_xlsx(self, summary: dict, dashboard: dict, hot_goods: dict, trend: dict, selected_sheets=None) -> bytes:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment

        if selected_sheets is None:
            selected_sheets = self.VALID_SHEETS

        wb = Workbook()
        bold = Font(bold=True)

        first_sheet = True

        # --- Sheet 1: 经营汇总 ---
        if "summary" in selected_sheets:
            ws = wb.active if first_sheet else wb.create_sheet()
            ws.title = "经营汇总"
            first_sheet = False
            ws.append(["模块", "指标", "数值"])
            for col in range(1, 4):
                ws.cell(row=1, column=col).font = bold

            rows = [
                ("商品", "商品总数", summary.get("goods_total", 0)),
                ("商品", "上架中", summary.get("goods_on_shelf", 0)),
                ("商品", "SKU 总数", summary.get("sku_total", 0)),
                ("套餐", "套餐总数", summary.get("combo_total", 0)),
                ("套餐", "上架中", summary.get("combo_on_shelf", 0)),
                ("优惠券", "模板数", summary.get("coupon_template_count", 0)),
                ("优惠券", "发放数", summary.get("coupon_issued_count", 0)),
                ("优惠券", "已使用", summary.get("coupon_used_count", 0)),
                ("优惠券", "未使用", summary.get("coupon_unused_count", 0)),
                ("优惠券", "已过期", summary.get("coupon_expired_count", 0)),
                ("退款", "退款笔数", summary.get("refund_count", 0)),
                ("退款", "退款金额(元)", round(summary.get("refund_amount", 0), 2)),
            ]
            for r in rows:
                ws.append(list(r))
            ws.column_dimensions["A"].width = 14
            ws.column_dimensions["B"].width = 18
            ws.column_dimensions["C"].width = 14

        # --- Sheet 2: 核心指标 ---
        if "metrics" in selected_sheets:
            ws2 = wb.active if first_sheet else wb.create_sheet("核心指标")
            first_sheet = False
            if "summary" not in selected_sheets:
                ws2.title = "核心指标"
            ws2.append(["指标", "数值"])
            for col in range(1, 3):
                ws2.cell(row=1, column=col).font = bold
            rows2 = [
                ("销售金额(元)", round(dashboard.get("total_sales_amount", 0), 2)),
                ("订单数", dashboard.get("total_order_count", 0)),
                ("已完成订单", dashboard.get("completed_order_count", 0)),
                ("已取消订单", dashboard.get("cancelled_order_count", 0)),
                ("原料成本(元)", round(dashboard.get("total_cost_amount", 0), 2)),
                ("毛利(元)", round(dashboard.get("gross_profit", 0), 2)),
                ("毛利率(%)", round(dashboard.get("gross_profit_rate", 0), 2)),
                ("客单价(元)", round(dashboard.get("avg_order_amount", 0), 2)),
                ("取消率(%)", dashboard.get("cancel_rate", 0)),
            ]
            for r in rows2:
                ws2.append(list(r))
            ws2.column_dimensions["A"].width = 18
            ws2.column_dimensions["B"].width = 14

        # --- Sheet 3: 热销商品 ---
        if "hotgoods" in selected_sheets:
            ws3 = wb.create_sheet("热销商品")
            ws3.append(["排名", "商品ID", "商品名称", "销售数量", "销售金额(元)"])
            for col in range(1, 6):
                ws3.cell(row=1, column=col).font = bold
            items = hot_goods.get("items", [])
            for i, it in enumerate(items, 1):
                ws3.append([i, it.get("goods_id"), it.get("goods_title"), it.get("total_quantity", 0), round(it.get("total_amount", 0), 2)])
            ws3.column_dimensions["C"].width = 30

        # --- Sheet 4: 销售趋势 ---
        if "trend" in selected_sheets:
            ws4 = wb.create_sheet("销售趋势")
            ws4.append(["日期", "销售金额(元)", "订单数", "完成数"])
            for col in range(1, 5):
                ws4.cell(row=1, column=col).font = bold
            for p in trend.get("points", []):
                ws4.append([p.get("date"), round(p.get("sales_amount", 0), 2), p.get("order_count", 0), p.get("completed_count", 0)])

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
