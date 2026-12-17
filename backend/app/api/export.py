"""订单导出接口。"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, get_current_user, require_roles
from app.db.session import get_db
from app.schemas.export import OrderExportQuery
from app.schemas.statistics import DateRangeQuery
from app.services.export import ExportService
from app.services.statistics import StatisticsService

router = APIRouter(tags=["导出 Export"])


@router.get(
    "/orders/export",
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="订单列表导出为 Excel (.xlsx)",
    response_class=StreamingResponse,
)
async def export_orders(
    q: OrderExportQuery = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    svc = ExportService(db, current_user)
    return await svc.export_orders(q)


@router.get(
    "/statistics/export",
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="经营统计汇总导出为 Excel (.xlsx) — 多 sheet",
    response_class=StreamingResponse,
)
async def export_statistics(
    q: DateRangeQuery = Depends(),
    sheets: Optional[str] = Query(default=None, description="导出的 sheet 列表，逗号分隔。可选: summary,metrics,hotgoods,trend。默认全部"),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    stat_svc = StatisticsService(db, current_user)
    exp_svc = ExportService(db, current_user)
    sheets_list = [s.strip() for s in sheets.split(',') if s.strip()] if sheets else None
    return await exp_svc.export_statistics(q, stat_svc, sheets_list)
