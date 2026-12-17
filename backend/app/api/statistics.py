"""统计看板接口。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, get_current_user, require_roles
from app.core.response import BaseResponse, ok
from app.db.session import get_db
from app.schemas.statistics import (
    DashboardOverviewOut,
    DateRangeQuery,
    DeliveryTypeOut,
    HotGoodsOut,
    HotGoodsQuery,
    StatusCountOut,
    TrendOut,
)
from app.services.statistics import StatisticsService

router = APIRouter(tags=["统计 Statistics"])


# --------------------- Dashboard 核心指标 ---------------------

@router.get(
    "/statistics/dashboard",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="看板核心指标（时间范围）",
)
async def dashboard_card(
    q: DateRangeQuery = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.dashboard_card(q)
    return ok(data)


@router.get(
    "/statistics/overview",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="概览：今日 vs 昨日 / 本周 vs 上周",
)
async def dashboard_overview(
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.dashboard_overview()
    return ok(data)


# --------------------- 趋势 ---------------------

@router.get(
    "/statistics/trend",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="时间趋势（按天销售额 + 订单量）",
)
async def trend(
    q: DateRangeQuery = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.trend(q)
    return ok(data)


# --------------------- 热销商品 ---------------------

@router.get(
    "/statistics/hot-goods",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="热销商品 TOP N",
)
async def hot_goods(
    q: HotGoodsQuery = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.hot_goods(q)
    return ok(data)


# --------------------- 配送方式分布 ---------------------

@router.get(
    "/statistics/delivery-type",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="配送方式分布（配送 vs 自提）",
)
async def delivery_type_distribution(
    q: DateRangeQuery = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.delivery_type_distribution(q)
    return ok(data)


# --------------------- 状态分布 ---------------------

@router.get(
    "/statistics/status-count",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="订单状态分布",
)
async def status_distribution(
    q: DateRangeQuery = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.status_distribution(q)
    return ok(data)


# --------------------- 经营汇总（统计页） ---------------------

@router.get(
    "/statistics/operating-summary",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="经营汇总：商品/套餐/优惠券/退款",
)
async def operating_summary(
    q: DateRangeQuery = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.operating_summary(q)
    return ok(data)


# --------------------- 月/年趋势 ---------------------

@router.get(
    "/statistics/trend-periodic",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="趋势（按月 / 按年）",
)
async def trend_periodic(
    q: DateRangeQuery = Depends(),
    granularity: str = Query(default="month", description="month / year"),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> BaseResponse:
    svc = StatisticsService(db, current_user)
    data = await svc.trend_periodic(q, granularity)
    return ok(data)
