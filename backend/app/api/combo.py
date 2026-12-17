"""套餐路由。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from app.core.deps import require_roles
from app.db.session import AsyncSession, get_db
from app.core.response import BaseResponse, ok
from app.schemas.common import PageResp
from app.schemas.combo import ComboBriefOut, ComboCreate, ComboItemIn, ComboOut, ComboUpdate
from app.services.combo import ComboService

router = APIRouter(tags=["套餐 Combo"])


@router.get(
    "/combos",
    response_model=BaseResponse[PageResp[ComboBriefOut]],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：套餐分页",
)
async def page(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    status: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    items, total = await ComboService.page(db, page=page, page_size=page_size, status=status, keyword=keyword)
    brief = [
        ComboBriefOut.model_validate(
            {k: getattr(c, k) for k in ComboBriefOut.model_fields.keys()}
        )
        for c in items
    ]
    return ok(PageResp(items=brief, total=total, page=page, page_size=page_size))


@router.post(
    "/combos",
    response_model=BaseResponse[ComboOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：新增套餐（含 items 明细）",
)
async def create(body: ComboCreate, db: AsyncSession = Depends(get_db)):
    return ok(await ComboService.create(db, body))


@router.get(
    "/combos/{combo_id}",
    response_model=BaseResponse[ComboOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：套餐详情",
)
async def get(combo_id: int, db: AsyncSession = Depends(get_db)):
    return ok(await ComboService.get(db, combo_id))


@router.put(
    "/combos/{combo_id}",
    response_model=BaseResponse[ComboOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：更新套餐基本字段",
)
async def update(combo_id: int, body: ComboUpdate, db: AsyncSession = Depends(get_db)):
    return ok(await ComboService.update(db, combo_id, body))


@router.put(
    "/combos/{combo_id}/items",
    response_model=BaseResponse[ComboOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：全量替换套餐明细",
)
async def replace_items(
    combo_id: int,
    body: list[ComboItemIn],
    db: AsyncSession = Depends(get_db),
):
    return ok(await ComboService.replace_items(db, combo_id, body))


@router.delete(
    "/combos/{combo_id}",
    response_model=BaseResponse[None],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：软删除套餐",
)
async def delete(combo_id: int, db: AsyncSession = Depends(get_db)):
    await ComboService.delete(db, combo_id)
    return ok(None)
