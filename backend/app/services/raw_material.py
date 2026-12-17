"""原料管理 + 采购 + 配方 + 成本核算 Service 层。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.models.goods import Goods, GoodsSku
from app.models.order import Order, OrderItem
from app.repositories.raw_material import (
    PurchaseRepository,
    RawMaterialRepository,
    RecipeRepository,
    calc_single_goods_recipe_cost,
    calc_weighted_avg_prices,
)
from app.schemas.raw_material import (
    PurchaseCreate,
    PurchaseUpdate,
    RawMaterialCreate,
    RawMaterialUpdate,
    RecipeItem,
    RecipeUpsert,
)


# ======================================================================
# 原料主数据
# ======================================================================

class RawMaterialService:
    @staticmethod
    async def list(db: AsyncSession, keyword: str | None = None):
        return await RawMaterialRepository.list_all(db, keyword=keyword)

    @staticmethod
    async def get(db: AsyncSession, material_id: int):
        obj = await RawMaterialRepository.get(db, material_id)
        if not obj or obj.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, f"原料 {material_id} 不存在")
        return obj

    @staticmethod
    async def create(db: AsyncSession, body: RawMaterialCreate):
        return await RawMaterialRepository.create(db, **body.model_dump())

    @staticmethod
    async def update(db: AsyncSession, material_id: int, body: RawMaterialUpdate):
        await RawMaterialService.get(db, material_id)  # 存在性校验
        data = body.model_dump(exclude_unset=True)
        return await RawMaterialRepository.update(db, material_id, **data)

    @staticmethod
    async def delete(db: AsyncSession, material_id: int) -> None:
        if not await RawMaterialRepository.soft_delete(db, material_id):
            raise BizException(ErrCode.NOT_FOUND, f"原料 {material_id} 不存在")


# ======================================================================
# 采购记录
# ======================================================================

def _compute_total_amount(quantity: float, unit_price: Decimal) -> Decimal:
    return Decimal(str(quantity)) * unit_price


class PurchaseService:
    @staticmethod
    async def list(
        db: AsyncSession,
        material_id: int | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ):
        return await PurchaseRepository.list_all(
            db,
            material_id=material_id,
            start_date=start_date,
            end_date=end_date,
        )

    @staticmethod
    async def get(db: AsyncSession, purchase_id: int):
        obj = await PurchaseRepository.get(db, purchase_id)
        if not obj or obj.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, f"采购记录 {purchase_id} 不存在")
        return obj

    @staticmethod
    async def create(db: AsyncSession, body: PurchaseCreate):
        # 校验原料存在
        mat = await RawMaterialRepository.get(db, body.material_id)
        if not mat or mat.is_deleted:
            raise BizException(ErrCode.BAD_REQUEST, f"原料 {body.material_id} 不存在")

        total_amount = _compute_total_amount(body.quantity, body.unit_price)
        # purchase_date 是 date，存 DateTime
        purchase_dt = datetime.combine(body.purchase_date, datetime.min.time())

        return await PurchaseRepository.create(
            db,
            material_id=body.material_id,
            purchase_date=purchase_dt,
            quantity=body.quantity,
            unit_price=body.unit_price,
            total_amount=total_amount,
            supplier=body.supplier,
            remark=body.remark,
        )

    @staticmethod
    async def update(db: AsyncSession, purchase_id: int, body: PurchaseUpdate):
        obj = await PurchaseRepository.get(db, purchase_id)
        if not obj or obj.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, f"采购记录 {purchase_id} 不存在")

        data = body.model_dump(exclude_unset=True)
        # purchase_date 转换
        if "purchase_date" in data and data["purchase_date"] is not None:
            data["purchase_date"] = datetime.combine(
                data["purchase_date"], datetime.min.time(),
            )
        # 如果 quantity / unit_price 任一变更 → 重算 total_amount
        new_qty = data.get("quantity", obj.quantity)
        new_price = data.get("unit_price", obj.unit_price)
        data["total_amount"] = _compute_total_amount(
            float(new_qty), Decimal(str(new_price)),
        )

        return await PurchaseRepository.update(db, purchase_id, **data)

    @staticmethod
    async def delete(db: AsyncSession, purchase_id: int) -> None:
        if not await PurchaseRepository.soft_delete(db, purchase_id):
            raise BizException(ErrCode.NOT_FOUND, f"采购记录 {purchase_id} 不存在")


# ======================================================================
# 商品配方
# ======================================================================

class RecipeService:
    @staticmethod
    async def list_by_goods(
        db: AsyncSession,
        goods_id: int,
        sku_id: int | None = None,
    ):
        # 校验商品存在
        g = await db.get(Goods, goods_id)
        if not g or g.is_deleted:
            raise BizException(ErrCode.BAD_REQUEST, f"商品 {goods_id} 不存在")

        return await RecipeRepository.list_by_goods(db, goods_id, sku_id)

    @staticmethod
    async def upsert(db: AsyncSession, body: RecipeUpsert):
        """全量覆盖某商品（或 SKU）的配方。空 items → 清空该范围所有配方。"""
        g = await db.get(Goods, body.goods_id)
        if not g or g.is_deleted:
            raise BizException(ErrCode.BAD_REQUEST, f"商品 {body.goods_id} 不存在")

        # sku_id 传了就校验
        if body.sku_id is not None:
            sku = await db.get(GoodsSku, body.sku_id)
            if not sku or sku.goods_id != body.goods_id or sku.is_deleted:
                raise BizException(ErrCode.BAD_REQUEST, f"SKU {body.sku_id} 不属于该商品")

        # 旧配方软删
        await RecipeRepository.soft_delete_by_goods(db, body.goods_id, body.sku_id)

        # 校验所有原料存在
        material_ids = list({it.material_id for it in body.items})
        for mid in material_ids:
            mat = await RawMaterialRepository.get(db, mid)
            if not mat or mat.is_deleted:
                raise BizException(ErrCode.BAD_REQUEST, f"原料 {mid} 不存在")

        # 新建
        for it in body.items:
            await RecipeRepository.create(
                db,
                goods_id=body.goods_id,
                sku_id=body.sku_id,
                material_id=it.material_id,
                quantity=it.quantity,
            )

        return await RecipeRepository.list_by_goods(db, body.goods_id, body.sku_id)


# ======================================================================
# 成本核算（Dashboard + 单商品配方成本 + 加权单价）
# ======================================================================

class CostService:
    """
    成本核算核心服务：
    1. 原料加权平均单价
    2. 单份商品配方成本明细
    3. Dashboard 时间段内原料总成本（替代 Goods.material_cost 的硬编码方案）
    """

    @staticmethod
    async def all_material_avg_prices(db: AsyncSession) -> list[dict]:
        """返回所有有采购的原料加权均价列表（前端采购页顶部展示用）。"""
        from app.repositories.raw_material import RawMaterialRepository

        avg_map = await calc_weighted_avg_prices(db)
        if not avg_map:
            return []
        mats = await RawMaterialRepository.list_all(db)
        out = []
        for m in mats:
            info = avg_map.get(m.id)
            if info:
                out.append({
                    "material_id": m.id,
                    "material_name": m.name,
                    "unit": m.unit,
                    **info,
                })
        return out

    @staticmethod
    async def goods_recipe_cost(
        db: AsyncSession,
        goods_id: int,
        sku_id: int | None = None,
    ) -> dict:
        """单份商品配方成本明细。"""
        g = await db.get(Goods, goods_id)
        if not g or g.is_deleted:
            raise BizException(ErrCode.BAD_REQUEST, f"商品 {goods_id} 不存在")

        total_cost, rows = await calc_single_goods_recipe_cost(db, goods_id, sku_id)

        sku_name = None
        if sku_id is not None:
            sku = await db.get(GoodsSku, sku_id)
            if sku:
                sku_name = sku.spec_name

        return {
            "goods_id": goods_id,
            "goods_title": g.title,
            "sku_id": sku_id,
            "sku_name": sku_name,
            "recipe_cost": total_cost,
            "rows": rows,
        }

    @staticmethod
    async def calc_period_total_cost(
        db: AsyncSession,
        start_dt: datetime,
        end_dt: datetime,
        merchant_id: int | None = None,
    ) -> tuple[Decimal, int]:
        """
        时间范围内已完成订单的原料总成本。

        算法：
          1. 对商品（+SKU）计算当前加权成本配方 → recipe_cost（实时计算，反映最新采购价）
          2. 已完成订单的 OrderItem × recipe_cost 累加

        返回 (total_cost, not_configured_goods_count)
        not_configured_goods_count = 时间段内已完成订单中，至少有一条 OrderItem 没有任何有效配方的商品数
        """
        from sqlalchemy import func, select

        # 1. 时间段内已完成订单的所有 OrderItem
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

        # 2. 收集所有涉及的 (goods_id, sku_id) 组合，去重
        goods_sku_pairs: dict[int, set[int | None]] = {}
        for it in items:
            goods_sku_pairs.setdefault(it.goods_id, set()).add(it.sku_id)

        # 3. 预计算每个 goods 的加权均价（所有历史）
        all_material_ids = set()
        goods_recipe_rows: dict[int, list[GoodsRecipe]] = {}
        for gid in goods_sku_pairs:
            rows = await RecipeRepository.list_by_goods(db, gid)
            goods_recipe_rows[gid] = rows
            for r in rows:
                all_material_ids.add(r.material_id)

        avg_map = await calc_weighted_avg_prices(db, list(all_material_ids)) if all_material_ids else {}

        # 4. 每个 goods 的配方成本（SKU 优先 → 通用兜底）
        goods_cost_cache: dict[tuple[int, int | None], Decimal] = {}
        goods_has_no_recipe: set[int] = set()

        for gid, sku_set in goods_sku_pairs.items():
            rows = goods_recipe_rows.get(gid, [])
            if not rows:
                # 整个商品没有任何配方
                goods_has_no_recipe.add(gid)
                for sku in sku_set:
                    goods_cost_cache[(gid, sku)] = Decimal("0")
                continue

            for sku in sku_set:
                # 找匹配行
                match = [r for r in rows if r.sku_id == sku]
                if not match:
                    # 兜底通用（sku_id IS NULL）
                    match = [r for r in rows if r.sku_id is None]
                if not match:
                    goods_cost_cache[(gid, sku)] = Decimal("0")
                    goods_has_no_recipe.add(gid)
                    continue

                cost = Decimal("0")
                for r in match:
                    info = avg_map.get(r.material_id, {"avg_price": Decimal("0")})
                    cost += info["avg_price"] * Decimal(str(r.quantity))
                goods_cost_cache[(gid, sku)] = cost

        # 5. 累加到订单行
        total_cost = Decimal("0")
        for it in items:
            key = (it.goods_id, it.sku_id)
            unit_cost = goods_cost_cache.get(key, Decimal("0"))
            total_cost += unit_cost * Decimal(str(it.quantity))

        return total_cost, len(goods_has_no_recipe)
