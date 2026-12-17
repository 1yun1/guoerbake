"""套餐仓储。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.combo import Combo, ComboItem


class ComboRepository:
    @staticmethod
    def _with_items(stmt):
        return stmt.options(selectinload(Combo.items))

    @staticmethod
    async def get(db: AsyncSession, combo_id: int) -> Optional[Combo]:
        stmt = select(Combo).where(Combo.id == combo_id, Combo.is_deleted == False)  # noqa: E712
        stmt = ComboRepository._with_items(stmt)
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        keyword: str | None = None,
    ) -> tuple[list[Combo], int]:
        where = [Combo.is_deleted == False]  # noqa: E712
        if status:
            where.append(Combo.status == status)
        if keyword:
            where.append(Combo.title.ilike(f"%{keyword}%"))

        from sqlalchemy import func
        count = (await db.execute(select(func.count()).select_from(Combo).where(*where))).scalar_one()

        stmt = select(Combo).where(*where).order_by(Combo.id.desc())
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        stmt = ComboRepository._with_items(stmt)
        items = (await db.execute(stmt)).scalars().unique().all()
        return items, count

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> Combo:
        obj = Combo(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, combo_id: int, **kwargs) -> Optional[Combo]:
        obj = await ComboRepository.get(db, combo_id)
        if not obj:
            return None
        for k, v in kwargs.items():
            if v is not None:
                setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, combo_id: int) -> bool:
        obj = await ComboRepository.get(db, combo_id)
        if not obj:
            return False
        obj.is_deleted = True
        await db.flush()
        return True


class ComboItemRepository:
    @staticmethod
    async def delete_by_combo(db: AsyncSession, combo_id: int) -> int:
        from sqlalchemy import update
        result = await db.execute(
            update(ComboItem).where(ComboItem.combo_id == combo_id).values(is_deleted=True)
        )
        return result.rowcount or 0

    @staticmethod
    async def create_batch(db: AsyncSession, combo_id: int, items: list[dict]) -> list[ComboItem]:
        objs = [ComboItem(combo_id=combo_id, **it) for it in items]
        db.add_all(objs)
        await db.flush()
        return objs
