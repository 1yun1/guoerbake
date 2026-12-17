"""统计看板业务逻辑层。
- 权限：merchant 只看自己（merchant_id 自动注入），admin 看全店
- 口径：销售额 = 已完成订单 final_amount 合计；订单数 = 已支付以上（排除 cancelled/aftersale）
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.repositories import statistics as stat_repo
from app.schemas.statistics import (
    DashboardCardOut,
    DashboardOverviewOut,
    DateRangeQuery,
    DeliveryTypeOut,
    HotGoodsOut,
    HotGoodsQuery,
    StatusCountOut,
    TrendOut,
    TrendPoint,
)


class StatisticsService:
    """统计看板聚合服务。"""

    def __init__(self, db: AsyncSession, current_user: CurrentUser | None = None):
        self.db = db
        self.current_user = current_user

    @property
    def merchant_id_scope(self) -> int | None:
        """
        商家只看自己的数据；admin 不限。
        None 传给 repository 表示不加 merchant_id 过滤（全店）。
        """
        if self.current_user is None:
            return None
        if self.current_user.role == "merchant":
            return self.current_user.payload.get("uid")
        return None  # admin / 其他角色 = 全店

    # --------------------- Dashboard 核心指标 ---------------------

    async def dashboard_card(self, q: DateRangeQuery) -> DashboardCardOut:
        data = await stat_repo.agg_dashboard_card(
            self.db, q.start_date, q.end_date, self.merchant_id_scope
        )
        return DashboardCardOut(**data)

    async def dashboard_overview(self) -> DashboardOverviewOut:
        """今日 vs 昨日，本周 vs 上周。"""
        today = date.today()
        yesterday = today - timedelta(days=1)

        # 本周（周一到今天）
        week_start = today - timedelta(days=today.weekday())
        week_end = today

        # 上周（上周一到上周日）
        last_week_start = week_start - timedelta(days=7)
        last_week_end = week_start - timedelta(days=1)

        today_card = await stat_repo.agg_dashboard_card(
            self.db, today, today, self.merchant_id_scope
        )
        yesterday_card = await stat_repo.agg_dashboard_card(
            self.db, yesterday, yesterday, self.merchant_id_scope
        )
        this_week_card = await stat_repo.agg_dashboard_card(
            self.db, week_start, week_end, self.merchant_id_scope
        )
        last_week_card = await stat_repo.agg_dashboard_card(
            self.db, last_week_start, last_week_end, self.merchant_id_scope
        )

        return DashboardOverviewOut(
            today=DashboardCardOut(**today_card),
            yesterday=DashboardCardOut(**yesterday_card),
            this_week=DashboardCardOut(**this_week_card),
            last_week=DashboardCardOut(**last_week_card),
        )

    # --------------------- 时间趋势 ---------------------

    async def trend(self, q: DateRangeQuery) -> TrendOut:
        if q.start_date > q.end_date:
            from app.core.exceptions import BizException, ErrorCode
            raise BizException(ErrorCode.BAD_REQUEST, "start_date 不能晚于 end_date")

        rows = await stat_repo.agg_trend_by_day(
            self.db, q.start_date, q.end_date, self.merchant_id_scope
        )
        return TrendOut(points=[TrendPoint(**r) for r in rows])

    # --------------------- 热销商品 ---------------------

    async def hot_goods(self, q: HotGoodsQuery) -> HotGoodsOut:
        rows = await stat_repo.agg_hot_goods(
            self.db,
            q.start_date,
            q.end_date,
            top_n=q.top_n,
            order_by=q.order_by,
            merchant_id=self.merchant_id_scope,
        )
        return HotGoodsOut(items=rows)

    # --------------------- 配送方式分布 ---------------------

    async def delivery_type_distribution(self, q: DateRangeQuery) -> DeliveryTypeOut:
        rows = await stat_repo.agg_delivery_type(
            self.db, q.start_date, q.end_date, self.merchant_id_scope
        )
        return DeliveryTypeOut(items=rows)

    # --------------------- 状态分布 ---------------------

    async def status_distribution(self, q: DateRangeQuery) -> StatusCountOut:
        rows = await stat_repo.agg_status_count(
            self.db, q.start_date, q.end_date, self.merchant_id_scope
        )
        return StatusCountOut(items=rows)

    # --------------------- 经营汇总 ---------------------

    async def operating_summary(self, q: DateRangeQuery) -> dict:
        return await stat_repo.agg_operating_summary(
            self.db, q.start_date, q.end_date, self.merchant_id_scope
        )

    # --------------------- 月 / 年 趋势 ---------------------

    async def trend_periodic(self, q: DateRangeQuery, granularity: str) -> TrendOut:
        if granularity not in ("month", "year"):
            granularity = "month"
        if granularity == "year":
            rows = await stat_repo.agg_trend_by_day(
                self.db, q.start_date, q.end_date, self.merchant_id_scope
            )
            year_map: dict[str, dict] = {}
            for r in rows:
                year = r["date"][:4]
                if year not in year_map:
                    year_map[year] = {
                        "date": year,  # TrendPoint.date 字段
                        "sales_amount": 0.0,
                        "order_count": 0,
                        "completed_count": 0,
                    }
                year_map[year]["sales_amount"] += r["sales_amount"]
                year_map[year]["order_count"] += r["order_count"]
                year_map[year]["completed_count"] += r["completed_count"]
            rows = sorted(year_map.values(), key=lambda x: x["date"])
            return TrendOut(points=[TrendPoint(**r) for r in rows])

        rows = await stat_repo.agg_trend_by_month(
            self.db, q.start_date, q.end_date, self.merchant_id_scope
        )
        # repo 返回 period → 转 date (YYYY-MM)
        for r in rows:
            r["date"] = r.pop("period")
        return TrendOut(points=[TrendPoint(**r) for r in rows])
