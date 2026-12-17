"""原料管理 + 采购 + 配方 API。"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.core.deps import require_roles
from app.core.response import BaseResponse, ok
from app.db.session import AsyncSession, get_db
from app.schemas.raw_material import (
    PurchaseCreate,
    PurchaseOut,
    PurchaseUpdate,
    RawMaterialBrief,
    RawMaterialCreate,
    RawMaterialOut,
    RawMaterialUpdate,
    RecipeRowOut,
    RecipeUpsert,
)
from app.services.raw_material import (
    CostService,
    PurchaseService,
    RawMaterialService,
    RecipeService,
)

router = APIRouter(prefix="/raw-materials", tags=["原料管理"])

# 后台商家/管理员权限统一
_MERCHANT_DEP = Depends(require_roles("merchant", "admin"))


# ======================================================================
# 原料主数据
# ======================================================================

@router.get(
    "/materials",
    response_model=BaseResponse[list[RawMaterialBrief]],
    dependencies=[_MERCHANT_DEP],
    summary="原料列表（支持关键字搜索）",
)
async def list_materials(
    keyword: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    items = await RawMaterialService.list(db, keyword=keyword)
    brief = [
        RawMaterialBrief.model_validate({
            "id": m.id, "name": m.name, "unit": m.unit,
        })
        for m in items
    ]
    return ok(brief)


@router.post(
    "/materials",
    response_model=BaseResponse[RawMaterialOut],
    dependencies=[_MERCHANT_DEP],
    summary="新增原料",
)
async def create_material(
    body: RawMaterialCreate,
    db: AsyncSession = Depends(get_db),
):
    return ok(await RawMaterialService.create(db, body))


@router.get(
    "/materials/{material_id}",
    response_model=BaseResponse[RawMaterialOut],
    dependencies=[_MERCHANT_DEP],
    summary="原料详情",
)
async def get_material(
    material_id: int,
    db: AsyncSession = Depends(get_db),
):
    return ok(await RawMaterialService.get(db, material_id))


@router.put(
    "/materials/{material_id}",
    response_model=BaseResponse[RawMaterialOut],
    dependencies=[_MERCHANT_DEP],
    summary="更新原料",
)
async def update_material(
    material_id: int,
    body: RawMaterialUpdate,
    db: AsyncSession = Depends(get_db),
):
    return ok(await RawMaterialService.update(db, material_id, body))


@router.delete(
    "/materials/{material_id}",
    response_model=BaseResponse[None],
    dependencies=[_MERCHANT_DEP],
    summary="软删除原料",
)
async def delete_material(
    material_id: int,
    db: AsyncSession = Depends(get_db),
):
    await RawMaterialService.delete(db, material_id)
    return ok(None)


# ======================================================================
# 采购记录
# ======================================================================

def _to_purchase_out(row, material_name: str | None, unit: str | None) -> PurchaseOut:
    return PurchaseOut(
        id=row.id,
        material_id=row.material_id,
        material_name=material_name,
        unit=unit,
        purchase_date=row.purchase_date,
        quantity=row.quantity,
        unit_price=Decimal(str(row.unit_price)),
        total_amount=Decimal(str(row.total_amount)),
        supplier=row.supplier,
        remark=row.remark,
        created_at=row.created_at,
    )


@router.get(
    "/purchases",
    response_model=BaseResponse[list[PurchaseOut]],
    dependencies=[_MERCHANT_DEP],
    summary="采购记录列表（支持原料 + 日期范围过滤）",
)
async def list_purchases(
    material_id: Optional[int] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    rows = await PurchaseService.list(
        db, material_id=material_id, start_date=start_date, end_date=end_date,
    )
    # 批量查原料名
    from app.repositories.raw_material import RawMaterialRepository
    material_ids = list({r.material_id for r in rows})
    mats = await RawMaterialRepository.list_all(db)
    mat_map = {m.id: m for m in mats}
    out = [
        _to_purchase_out(
            r,
            getattr(mat_map.get(r.material_id), "name", None),
            getattr(mat_map.get(r.material_id), "unit", None),
        )
        for r in rows
    ]
    return ok(out)


@router.post(
    "/purchases",
    response_model=BaseResponse[PurchaseOut],
    dependencies=[_MERCHANT_DEP],
    summary="新增采购记录（自动算 total_amount）",
)
async def create_purchase(
    body: PurchaseCreate,
    db: AsyncSession = Depends(get_db),
):
    row = await PurchaseService.create(db, body)
    from app.repositories.raw_material import RawMaterialRepository
    mat = await RawMaterialRepository.get(db, row.material_id)
    return ok(_to_purchase_out(row, mat.name if mat else None, mat.unit if mat else None))


@router.get(
    "/purchases/{purchase_id}",
    response_model=BaseResponse[PurchaseOut],
    dependencies=[_MERCHANT_DEP],
    summary="采购记录详情",
)
async def get_purchase(
    purchase_id: int,
    db: AsyncSession = Depends(get_db),
):
    row = await PurchaseService.get(db, purchase_id)
    from app.repositories.raw_material import RawMaterialRepository
    mat = await RawMaterialRepository.get(db, row.material_id)
    return ok(_to_purchase_out(row, mat.name if mat else None, mat.unit if mat else None))


@router.put(
    "/purchases/{purchase_id}",
    response_model=BaseResponse[PurchaseOut],
    dependencies=[_MERCHANT_DEP],
    summary="更新采购记录",
)
async def update_purchase(
    purchase_id: int,
    body: PurchaseUpdate,
    db: AsyncSession = Depends(get_db),
):
    row = await PurchaseService.update(db, purchase_id, body)
    from app.repositories.raw_material import RawMaterialRepository
    mat = await RawMaterialRepository.get(db, row.material_id)
    return ok(_to_purchase_out(row, mat.name if mat else None, mat.unit if mat else None))


@router.delete(
    "/purchases/{purchase_id}",
    response_model=BaseResponse[None],
    dependencies=[_MERCHANT_DEP],
    summary="软删除采购记录",
)
async def delete_purchase(
    purchase_id: int,
    db: AsyncSession = Depends(get_db),
):
    await PurchaseService.delete(db, purchase_id)
    return ok(None)


# ======================================================================
# 配方
# ======================================================================

@router.get(
    "/recipes",
    response_model=BaseResponse[list[RecipeRowOut]],
    dependencies=[_MERCHANT_DEP],
    summary="某商品（或 SKU）的配方列表",
)
async def list_recipes(
    goods_id: int = Query(..., description="商品 ID"),
    sku_id: Optional[int] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    rows = await RecipeService.list_by_goods(db, goods_id=goods_id, sku_id=sku_id)
    # 配方里直接查原料名
    from app.repositories.raw_material import RawMaterialRepository, calc_weighted_avg_prices

    material_ids = list({r.material_id for r in rows})
    mats = await RawMaterialRepository.list_all(db)
    mat_map = {m.id: m for m in mats}
    avg_map = await calc_weighted_avg_prices(db, material_ids) if material_ids else {}

    out = []
    for r in rows:
        mat = mat_map.get(r.material_id)
        info = avg_map.get(r.material_id, {"avg_price": Decimal("0")})
        qty = Decimal(str(r.quantity))
        subtotal = info["avg_price"] * qty
        out.append(RecipeRowOut(
            id=r.id,
            goods_id=r.goods_id,
            sku_id=r.sku_id,
            material_id=r.material_id,
            material_name=mat.name if mat else None,
            unit=mat.unit if mat else None,
            quantity=r.quantity,
            avg_price=info["avg_price"],
            subtotal=subtotal,
        ))
    return ok(out)


@router.post(
    "/recipes/upsert",
    response_model=BaseResponse[list[RecipeRowOut]],
    dependencies=[_MERCHANT_DEP],
    summary="全量覆盖某商品（或 SKU）配方（空 items=清空）",
)
async def upsert_recipes(
    body: RecipeUpsert,
    db: AsyncSession = Depends(get_db),
):
    rows = await RecipeService.upsert(db, body)
    from app.repositories.raw_material import RawMaterialRepository, calc_weighted_avg_prices

    material_ids = list({r.material_id for r in rows})
    mats = await RawMaterialRepository.list_all(db)
    mat_map = {m.id: m for m in mats}
    avg_map = await calc_weighted_avg_prices(db, material_ids) if material_ids else {}

    out = []
    for r in rows:
        mat = mat_map.get(r.material_id)
        info = avg_map.get(r.material_id, {"avg_price": Decimal("0")})
        qty = Decimal(str(r.quantity))
        subtotal = info["avg_price"] * qty
        out.append(RecipeRowOut(
            id=r.id,
            goods_id=r.goods_id,
            sku_id=r.sku_id,
            material_id=r.material_id,
            material_name=mat.name if mat else None,
            unit=mat.unit if mat else None,
            quantity=r.quantity,
            avg_price=info["avg_price"],
            subtotal=subtotal,
        ))
    return ok(out)


# ======================================================================
# 成本核算（辅助接口，前端采购页顶部加权 / 配方页合计）
# ======================================================================

@router.get(
    "/costs/material-avg",
    response_model=BaseResponse[list[dict]],
    dependencies=[_MERCHANT_DEP],
    summary="所有有采购记录的原料加权平均单价（前端顶部展示）",
)
async def material_avg_prices(db: AsyncSession = Depends(get_db)):
    return ok(await CostService.all_material_avg_prices(db))


@router.get(
    "/costs/goods-recipe-cost",
    response_model=BaseResponse[dict],
    dependencies=[_MERCHANT_DEP],
    summary="单份商品（或 SKU）的配方成本明细 + 合计",
)
async def goods_recipe_cost(
    goods_id: int = Query(...),
    sku_id: Optional[int] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    return ok(await CostService.goods_recipe_cost(db, goods_id, sku_id))
