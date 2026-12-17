"""优惠券仓储。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.coupon import Coupon


class CouponRepository:
    @staticmethod
    async def get(db: AsyncSession, coupon_id: int) -> Optional[Coupon]:
        stmt = select(Coupon).where(
            Coupon.id == coupon_id,
            Coupon.is_deleted == False,  # noqa: E712
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        status: int | None = None,
        keyword: str | None = None,
    ) -> tuple[list[Coupon], int]:
        where = [Coupon.is_deleted == False]  # noqa: E712
        if status is not None:
            where.append(Coupon.status == status)
        if keyword:
            where.append(Coupon.name.ilike(f"%{keyword}%"))

        from sqlalchemy import func
        count = (await db.execute(
            select(func.count()).select_from(Coupon).where(*where)
        )).scalar_one()

        stmt = select(Coupon).where(*where).order_by(Coupon.id.desc())
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        items = (await db.execute(stmt)).scalars().all()
        return items, count

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> Coupon:
        obj = Coupon(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, coupon_id: int, **kwargs) -> Optional[Coupon]:
        obj = await CouponRepository.get(db, coupon_id)
        if not obj:
            return None
        for k, v in kwargs.items():
            if v is not None:
                setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, coupon_id: int) -> bool:
        obj = await CouponRepository.get(db, coupon_id)
        if not obj:
            return False
        obj.is_deleted = True
        await db.flush()
        return True
