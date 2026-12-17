"""分类仓储：纯 CRUD，无业务规则。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category


class CategoryRepository:
    @staticmethod
    async def get(db: AsyncSession, cat_id: int) -> Optional[Category]:
        return await db.get(Category, cat_id)

    @staticmethod
    async def get_all(db: AsyncSession, only_visible: bool = False) -> list[Category]:
        stmt = select(Category).where(Category.is_deleted == False)  # noqa: E712
        if only_visible:
            stmt = stmt.where(Category.status == 1)
        stmt = stmt.order_by(Category.sort_order.asc(), Category.id.asc())
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> Category:
        obj = Category(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, cat_id: int, **kwargs) -> Optional[Category]:
        obj = await CategoryRepository.get(db, cat_id)
        if not obj:
            return None
        for k, v in kwargs.items():
            if v is not None:
                setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, cat_id: int) -> bool:
        obj = await CategoryRepository.get(db, cat_id)
        if not obj:
            return False
        obj.is_deleted = True
        await db.flush()
        return True
