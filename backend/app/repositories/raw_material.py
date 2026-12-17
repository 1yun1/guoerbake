"""原料管理 Repository：纯 CRUD + 查询，不含业务规则。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, OrderItem
from app.models.raw_material import GoodsRecipe, RawMaterial, RawMaterialPurchase


class RawMaterialRepository:
    """原料主数据。"""

    @staticmethod
    async def get(db: AsyncSession, material_id: int) -> Optional[RawMaterial]:
        return await db.get(RawMaterial, material_id)

    @staticmethod
    async def list_all(db: AsyncSession, keyword: str | None = None) -> list[RawMaterial]:
        stmt = select(RawMaterial).where(RawMaterial.is_deleted == False)  # noqa: E712
        if keyword:
            stmt = stmt.where(RawMaterial.name.ilike(f"%{keyword}%"))
        stmt = stmt.order_by(RawMaterial.id.desc())
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> RawMaterial:
        obj = RawMaterial(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, material_id: int, **kwargs) -> Optional[RawMaterial]:
        obj = await RawMaterialRepository.get(db, material_id)
        if not obj or obj.is_deleted:
            return None
        for k, v in kwargs.items():
            if v is not None:
                setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, material_id: int) -> bool:
        obj = await RawMaterialRepository.get(db, material_id)
        if not obj or obj.is_deleted:
            return False
        obj.is_deleted = True
        await db.flush()
        return True


class PurchaseRepository:
    """采购记录。"""

    @staticmethod
    async def get(db: AsyncSession, purchase_id: int) -> Optional[RawMaterialPurchase]:
        return await db.get(RawMaterialPurchase, purchase_id)

    @staticmethod
    async def list_all(
        db: AsyncSession,
        material_id: int | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[RawMaterialPurchase]:
        stmt = select(RawMaterialPurchase).where(
            RawMaterialPurchase.is_deleted == False,  # noqa: E712
        )
        if material_id is not None:
            stmt = stmt.where(RawMaterialPurchase.material_id == material_id)
        if start_date is not None:
            start_dt = datetime.combine(start_date, datetime.min.time())
            stmt = stmt.where(RawMaterialPurchase.purchase_date >= start_dt)
        if end_date is not None:
            end_dt = datetime.combine(end_date, datetime.max.time())
            stmt = stmt.where(RawMaterialPurchase.purchase_date <= end_dt)
        stmt = stmt.order_by(RawMaterialPurchase.purchase_date.desc())
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> RawMaterialPurchase:
        obj = RawMaterialPurchase(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, purchase_id: int, **kwargs) -> Optional[RawMaterialPurchase]:
        obj = await PurchaseRepository.get(db, purchase_id)
        if not obj or obj.is_deleted:
            return None
        for k, v in kwargs.items():
            if v is not None:
                setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, purchase_id: int) -> bool:
        obj = await PurchaseRepository.get(db, purchase_id)
        if not obj or obj.is_deleted:
            return False
        obj.is_deleted = True
        await db.flush()
        return True


class RecipeRepository:
    """商品配方。"""

    @staticmethod
    async def list_by_goods(
        db: AsyncSession,
        goods_id: int,
        sku_id: int | None = None,
    ) -> list[GoodsRecipe]:
        """按 goods_id（可选 sku_id）取配方。

        sku_id=None 时返回该商品所有配方行（含通用 sku_id IS NULL 和各 SKU 私有）。
        """
        stmt = select(GoodsRecipe).where(
            GoodsRecipe.is_deleted == False,  # noqa: E712
            GoodsRecipe.goods_id == goods_id,
        )
        if sku_id is not None:
            stmt = stmt.where(GoodsRecipe.sku_id == sku_id)
        stmt = stmt.order_by(GoodsRecipe.material_id.asc())
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def soft_delete_by_goods(
        db: AsyncSession,
        goods_id: int,
        sku_id: int | None = None,
    ) -> None:
        """软删某商品（或 SKU）下所有旧配方。"""
        rows = await RecipeRepository.list_by_goods(db, goods_id, sku_id)
        for r in rows:
            r.is_deleted = True
        if rows:
            await db.flush()

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> GoodsRecipe:
        obj = GoodsRecipe(**kwargs)
        db.add(obj)
        await db.flush()
        return obj


# ======================================================================
# 成本核算 SQL（直接 SQLAlchemy 聚合）
# ======================================================================

async def calc_weighted_avg_prices(
    db: AsyncSession,
    material_ids: list[int] | None = None,
) -> dict[int, dict]:
    """计算原料加权平均单价（全历史或指定原料）。

    返回 {material_id: {"avg_price": Decimal, "total_qty": float, "total_amount": Decimal}}
    只返回有过采购的原料；无采购记录的原料不在 dict 里。
    """
    stmt = (
        select(
            RawMaterialPurchase.material_id,
            func.coalesce(func.sum(RawMaterialPurchase.quantity), 0).label("total_qty"),
            func.coalesce(func.sum(RawMaterialPurchase.total_amount), Decimal("0")).label("total_amount"),
            func.coalesce(
                func.sum(RawMaterialPurchase.total_amount) / func.sum(RawMaterialPurchase.quantity),
                Decimal("0"),
            ).label("avg_price"),
        )
        .where(RawMaterialPurchase.is_deleted == False)  # noqa: E712
    )
    if material_ids:
        stmt = stmt.where(RawMaterialPurchase.material_id.in_(material_ids))
    stmt = stmt.group_by(RawMaterialPurchase.material_id)

    rows = (await db.execute(stmt)).all()
    result: dict[int, dict] = {}
    for r in rows:
        if r.total_qty and r.total_qty > 0:
            result[r.material_id] = {
                "total_qty": float(r.total_qty),
                "total_amount": Decimal(str(r.total_amount or 0)),
                "avg_price": Decimal(str(r.avg_price or 0)),
            }
    return result


async def calc_single_goods_recipe_cost(
    db: AsyncSession,
    goods_id: int,
    sku_id: int | None = None,
) -> tuple[Decimal, list[dict]]:
    """计算单个商品（或 SKU）的单份配方成本。

    - 优先取 sku_id 精确匹配的配方；若 sku_id 有值且没匹配到，则取该商品通用配方（sku_id IS NULL）
    - 每行配方向左 JOIN 加权单价；没采购过的原料 avg_price=0 → 该行小计=0 但仍展示

    返回 (total_recipe_cost, rows)
    rows: [{material_id, quantity, avg_price, subtotal, material_name, unit}]
    """
    from sqlalchemy import and_, outerjoin

    # 1. 加权平均子查询
    avg_sub = (
        select(
            RawMaterialPurchase.material_id.label("am_mid"),
            func.coalesce(
                func.sum(RawMaterialPurchase.total_amount) / func.sum(RawMaterialPurchase.quantity),
                Decimal("0"),
            ).label("avg_price"),
        )
        .where(RawMaterialPurchase.is_deleted == False)  # noqa: E712
        .group_by(RawMaterialPurchase.material_id)
        .subquery()
    )

    # 2. 配方行 LEFT JOIN 加权 + 原料主数据
    # 如果 sku_id 有值，先找 sku 精确行；若没有，再兜底通用行
    recipe_stmt = select(GoodsRecipe).where(
        GoodsRecipe.is_deleted == False,  # noqa: E712
        GoodsRecipe.goods_id == goods_id,
    )
    if sku_id is not None:
        # 先查 sku 精确匹配
        recipe_stmt = recipe_stmt.where(GoodsRecipe.sku_id == sku_id)
        rows_exact = (await db.execute(recipe_stmt)).scalars().all()
        if rows_exact:
            recipe_rows = rows_exact
        else:
            # 兜底通用配方
            recipe_stmt = select(GoodsRecipe).where(
                GoodsRecipe.is_deleted == False,  # noqa: E712
                GoodsRecipe.goods_id == goods_id,
                GoodsRecipe.sku_id.is_(None),
            )
            recipe_rows = (await db.execute(recipe_stmt)).scalars().all()
    else:
        recipe_stmt = recipe_stmt.where(GoodsRecipe.sku_id.is_(None))
        recipe_rows = (await db.execute(recipe_stmt)).scalars().all()

    if not recipe_rows:
        return Decimal("0"), []

    # 3. 收集所有原料 id，批量查加权价 + 原料名
    material_ids = list({r.material_id for r in recipe_rows})
    avg_map = await calc_weighted_avg_prices(db, material_ids)

    mat_stmt = select(RawMaterial).where(
        RawMaterial.id.in_(material_ids),
        RawMaterial.is_deleted == False,  # noqa: E712
    )
    mats = (await db.execute(mat_stmt)).scalars().all()
    mat_map: dict[int, RawMaterial] = {m.id: m for m in mats}

    row_out: list[dict] = []
    total = Decimal("0")
    for r in recipe_rows:
        info = avg_map.get(r.material_id, {"avg_price": Decimal("0")})
        avg_price: Decimal = info["avg_price"]
        qty = Decimal(str(r.quantity))
        subtotal = avg_price * qty
        mat = mat_map.get(r.material_id)
        row_out.append({
            "material_id": r.material_id,
            "quantity": float(r.quantity),
            "avg_price": avg_price,
            "subtotal": subtotal,
            "material_name": mat.name if mat else None,
            "unit": mat.unit if mat else None,
        })
        total += subtotal

    return total, row_out


async def calc_period_total_cost(
    db: AsyncSession,
    start_dt: datetime,
    end_dt: datetime,
    merchant_id: int | None = None,
) -> tuple[Decimal, int]:
    """
    时间范围内已完成订单的原料总成本（基于实时配方 + 加权平均单价）。

    算法：
      1. 取时间范围内已完成的所有 OrderItem
      2. 对涉及的 goods/sku 预计算单份配方成本
      3. OrderItem.quantity × unit_recipe_cost 累加

    返回 (total_cost, not_configured_goods_count)
    """
    # 1. 时间段内已完成订单的 OrderItem
    item_stmt = (
        select(
            OrderItem.id,
            OrderItem.goods_id,
            OrderItem.sku_id,
            OrderItem.quantity,
        )
        .join(Order, OrderItem.order_id == Order.id)
        .where(
            Order.status == "completed",
            Order.is_void.is_(False),
            Order.is_deleted.is_(False),
            OrderItem.is_deleted.is_(False),
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
        )
    )
    if merchant_id is not None:
        item_stmt = item_stmt.where(Order.merchant_id == merchant_id)

    items = (await db.execute(item_stmt)).all()
    if not items:
        return Decimal("0"), 0

    # 2. 收集所有 goods_id
    goods_set: dict[int, set[int | None]] = {}
    for it in items:
        goods_set.setdefault(it.goods_id, set()).add(it.sku_id)

    # 3. 预取所有 goods 的配方 + 相关原料
    goods_recipe_rows: dict[int, list[GoodsRecipe]] = {}
    all_material_ids: set[int] = set()
    for gid in goods_set:
        rows = await RecipeRepository.list_by_goods(db, gid)
        goods_recipe_rows[gid] = rows
        for r in rows:
            all_material_ids.add(r.material_id)

    # 4. 预取加权均价
    avg_map = await calc_weighted_avg_prices(db, list(all_material_ids)) if all_material_ids else {}

    # 5. 计算每个 (goods_id, sku_id) 的单份成本
    goods_cost_cache: dict[tuple[int, int | None], Decimal] = {}
    goods_no_recipe: set[int] = set()

    for gid, sku_set in goods_set.items():
        rows = goods_recipe_rows.get(gid, [])
        if not rows:
            goods_no_recipe.add(gid)
            for sku in sku_set:
                goods_cost_cache[(gid, sku)] = Decimal("0")
            continue

        for sku in sku_set:
            match = [r for r in rows if r.sku_id == sku]
            if not match:
                match = [r for r in rows if r.sku_id is None]
            if not match:
                goods_cost_cache[(gid, sku)] = Decimal("0")
                goods_no_recipe.add(gid)
                continue

            cost = Decimal("0")
            for r in match:
                info = avg_map.get(r.material_id, {"avg_price": Decimal("0")})
                cost += info["avg_price"] * Decimal(str(r.quantity))
            goods_cost_cache[(gid, sku)] = cost

    # 6. 累加
    total_cost = Decimal("0")
    for it in items:
        key = (it.goods_id, it.sku_id)
        unit_cost = goods_cost_cache.get(key, Decimal("0"))
        total_cost += unit_cost * Decimal(str(it.quantity))

    return total_cost, len(goods_no_recipe)
