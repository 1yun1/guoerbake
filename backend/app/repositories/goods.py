"""
商品仓储：goods 主表 + spec_dim + spec_option + goods_sku 原子 CRUD。
仅做 DB 操作；笛卡尔积重算等业务规则在 Service 层。
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.goods import (
    Goods,
    GoodsSku,
    GoodsSpecDim,
    GoodsSpecOption,
)


class GoodsRepository:
    @staticmethod
    def _with_spec(stmt):
        """追加规格维度 / 选项 / SKU 预加载。纯同步，不要 async（调用处不 await）。"""
        return stmt.options(
            selectinload(Goods.dimensions).selectinload(GoodsSpecDim.options),
            selectinload(Goods.skus),
        )

    @staticmethod
    async def get(db: AsyncSession, goods_id: int, with_spec: bool = True) -> Optional[Goods]:
        stmt = select(Goods).where(Goods.id == goods_id, Goods.is_deleted == False)  # noqa: E712
        if with_spec:
            stmt = GoodsRepository._with_spec(stmt)
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        category_id: int | None = None,
        keyword: str | None = None,
    ) -> tuple[list[Goods], int]:
        where = [Goods.is_deleted == False]  # noqa: E712
        if status:
            where.append(Goods.status == status)
        if category_id is not None:
            where.append(Goods.category_id == category_id)
        if keyword:
            where.append(Goods.title.ilike(f"%{keyword}%"))

        from sqlalchemy import func
        count = (await db.execute(select(func.count()).select_from(Goods).where(*where))).scalar_one()

        stmt = select(Goods).where(*where).order_by(Goods.sort_order.asc(), Goods.id.asc())
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        stmt = GoodsRepository._with_spec(stmt)
        items = (await db.execute(stmt)).scalars().unique().all()
        return items, count

    @staticmethod
    async def list_public(db: AsyncSession) -> list[Goods]:
        """公开接口用：仅上架商品，带完整规格。"""
        stmt = (
            select(Goods)
            .where(Goods.status == "on_shelf", Goods.is_deleted == False)  # noqa: E712
            .order_by(Goods.sort_order.asc(), Goods.id.asc())
        )
        stmt = GoodsRepository._with_spec(stmt)
        return (await db.execute(stmt)).scalars().unique().all()

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> Goods:
        obj = Goods(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, goods_id: int, **kwargs) -> Optional[Goods]:
        obj = await GoodsRepository.get(db, goods_id, with_spec=False)
        if not obj:
            return None
        for k, v in kwargs.items():
            if v is not None:
                setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, goods_id: int) -> bool:
        obj = await GoodsRepository.get(db, goods_id, with_spec=False)
        if not obj:
            return False
        obj.is_deleted = True
        await db.flush()
        return True


# ---------- 规格维度 ----------

class SpecDimRepository:
    @staticmethod
    async def list_by_goods(db: AsyncSession, goods_id: int) -> list[GoodsSpecDim]:
        stmt = (
            select(GoodsSpecDim)
            .where(GoodsSpecDim.goods_id == goods_id, GoodsSpecDim.is_deleted == False)  # noqa: E712
            .order_by(GoodsSpecDim.sort_order.asc(), GoodsSpecDim.id.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def get(db: AsyncSession, dim_id: int) -> Optional[GoodsSpecDim]:
        return await db.get(GoodsSpecDim, dim_id)

    @staticmethod
    async def create(db: AsyncSession, goods_id: int, dim_name: str, sort_order: int = 0) -> GoodsSpecDim:
        obj = GoodsSpecDim(goods_id=goods_id, dim_name=dim_name, sort_order=sort_order)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, dim_id: int, **kwargs) -> Optional[GoodsSpecDim]:
        obj = await SpecDimRepository.get(db, dim_id)
        if not obj:
            return None
        for k, v in kwargs.items():
            setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, dim_id: int) -> bool:
        obj = await SpecDimRepository.get(db, dim_id)
        if not obj:
            return False
        obj.is_deleted = True
        await db.flush()
        return True


# ---------- 规格选项 ----------

class SpecOptionRepository:
    @staticmethod
    async def list_by_dim(db: AsyncSession, dim_id: int) -> list[GoodsSpecOption]:
        stmt = (
            select(GoodsSpecOption)
            .where(GoodsSpecOption.dim_id == dim_id, GoodsSpecOption.is_deleted == False)  # noqa: E712
            .order_by(GoodsSpecOption.sort_order.asc(), GoodsSpecOption.id.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def get(db: AsyncSession, opt_id: int) -> Optional[GoodsSpecOption]:
        return await db.get(GoodsSpecOption, opt_id)

    @staticmethod
    async def create(
        db: AsyncSession,
        dim_id: int,
        option_name: str,
        sort_order: int = 0,
        price_delta: float = 0.0,
    ) -> GoodsSpecOption:
        obj = GoodsSpecOption(dim_id=dim_id, option_name=option_name, sort_order=sort_order, price_delta=price_delta)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, opt_id: int, **kwargs) -> Optional[GoodsSpecOption]:
        obj = await SpecOptionRepository.get(db, opt_id)
        if not obj:
            return None
        for k, v in kwargs.items():
            setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, opt_id: int) -> bool:
        obj = await SpecOptionRepository.get(db, opt_id)
        if not obj:
            return False
        obj.is_deleted = True
        await db.flush()
        return True


# ---------- SKU ----------

class GoodsSkuRepository:
    @staticmethod
    async def list_by_goods(db: AsyncSession, goods_id: int) -> list[GoodsSku]:
        stmt = (
            select(GoodsSku)
            .where(GoodsSku.goods_id == goods_id, GoodsSku.is_deleted == False)  # noqa: E712
            .order_by(GoodsSku.id.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def delete_by_goods(db: AsyncSession, goods_id: int) -> int:
        """软删某商品全部 SKU（笛卡尔积重算前调用）。"""
        from sqlalchemy import update
        result = await db.execute(
            update(GoodsSku).where(GoodsSku.goods_id == goods_id).values(is_deleted=True)
        )
        return result.rowcount or 0

    @staticmethod
    async def create_batch(db: AsyncSession, skus: list[dict]) -> list[GoodsSku]:
        objs = [GoodsSku(**s) for s in skus]
        db.add_all(objs)
        await db.flush()
        return objs
