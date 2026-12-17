"""Order / OrderItem / PickupCode 仓储。纯 DB 操作。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, OrderItem, PickupCode
from app.models.user import User


# ---------- Order ----------

class OrderRepository:
    # 注：Order 模型目前未定义 items / pickup_code relationship（避免双向维护），
    #     这两个关联查询各自用独立 SQL：OrderItemRepository / PickupCodeRepository。
    #     不要在这里用 selectinload(Order.items) —— 会报 AttributeError。

    @staticmethod
    async def get(db: AsyncSession, order_id: int, with_items: bool = True) -> Optional[Order]:
        stmt = select(Order).where(Order.id == order_id, Order.is_deleted == False, Order.is_void == False)  # noqa: E712
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_by_no(db: AsyncSession, order_no: str) -> Optional[Order]:
        stmt = select(Order).where(Order.order_no == order_no)
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_by_idempotency(db: AsyncSession, idempotency_key: str) -> Optional[Order]:
        stmt = select(Order).where(Order.idempotency_key == idempotency_key)
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        buyer_id: int | None = None,
        merchant_id: int | None = None,
        status: str | None = None,
        keyword: str | None = None,
        delivery_type: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> tuple[list[Order], int]:
        """订单分页列表。支持多条件筛选。

        keyword: 订单号 或 买家昵称/手机号（模糊搜索）
        """
        where = [Order.is_deleted == False, Order.is_void == False]  # noqa: E712
        if buyer_id is not None:
            where.append(Order.buyer_id == buyer_id)
        if merchant_id is not None:
            where.append(Order.merchant_id == merchant_id)
        if status:
            where.append(Order.status == status)
        if delivery_type:
            where.append(Order.delivery_type == delivery_type)
        if start_date is not None:
            where.append(Order.created_at >= datetime.combine(start_date, datetime.min.time()))
        if end_date is not None:
            where.append(Order.created_at <= datetime.combine(end_date, datetime.max.time()))

        # keyword 搜索：订单号精确匹配 or 买家昵称/手机号模糊搜索（需要 JOIN User）
        if keyword:
            kw = f"%{keyword}%"
            where.append(
                or_(
                    Order.order_no.like(kw),
                    User.nickname.ilike(kw),
                    User.phone.ilike(kw),
                )
            )
            count = (
                await db.execute(
                    select(func.count())
                    .select_from(Order)
                    .join(User, Order.buyer_id == User.id)
                    .where(*where)
                )
            ).scalar_one()

            stmt = (
                select(Order)
                .join(User, Order.buyer_id == User.id)
                .where(*where)
                .order_by(Order.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            items = list((await db.execute(stmt)).scalars().unique().all())
        else:
            count = (await db.execute(select(func.count()).select_from(Order).where(*where))).scalar_one()
            stmt = (
                select(Order)
                .where(*where)
                .order_by(Order.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            items = (await db.execute(stmt)).scalars().all()

        return items, count

    @staticmethod
    async def batch_get_items(db: AsyncSession, order_ids: list[int]) -> dict[int, list[OrderItem]]:
        """批量查订单明细，返回 {order_id: [OrderItem, ...]}。"""
        if not order_ids:
            return {}
        stmt = select(OrderItem).where(
            OrderItem.order_id.in_(order_ids),
            OrderItem.is_deleted.is_(False),
        )
        result = await db.execute(stmt)
        items_by_order: dict[int, list[OrderItem]] = {}
        for it in result.scalars().all():
            items_by_order.setdefault(it.order_id, []).append(it)
        return items_by_order

    @staticmethod
    async def batch_get_buyers(db: AsyncSession, buyer_ids: list[int]) -> dict[int, User]:
        """批量查买家基本信息，返回 {user_id: User}。"""
        if not buyer_ids:
            return {}
        stmt = select(User).where(User.id.in_(buyer_ids))
        result = await db.execute(stmt)
        return {u.id: u for u in result.scalars().all()}

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> Order:
        obj = Order(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, order_id: int, **kwargs) -> Optional[Order]:
        obj = await OrderRepository.get(db, order_id, with_items=False)
        if not obj:
            return None
        for k, v in kwargs.items():
            setattr(obj, k, v)
        await db.flush()
        return obj


# ---------- OrderItem ----------

class OrderItemRepository:
    @staticmethod
    async def create_batch(db: AsyncSession, order_id: int, items: list[dict]) -> list[OrderItem]:
        objs = [OrderItem(order_id=order_id, **it) for it in items]
        db.add_all(objs)
        await db.flush()
        return objs


# ---------- PickupCode ----------

class PickupCodeRepository:
    @staticmethod
    async def get_by_order(db: AsyncSession, order_id: int) -> Optional[PickupCode]:
        stmt = select(PickupCode).where(PickupCode.order_id == order_id, PickupCode.is_deleted == False)  # noqa: E712
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_by_code(db: AsyncSession, code_text: str) -> Optional[PickupCode]:
        stmt = select(PickupCode).where(PickupCode.code_text == code_text, PickupCode.is_deleted == False)  # noqa: E712
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> PickupCode:
        obj = PickupCode(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, code_id: int, **kwargs) -> Optional[PickupCode]:
        from sqlalchemy import select
        obj = await db.get(PickupCode, code_id)
        if not obj:
            return None
        for k, v in kwargs.items():
            setattr(obj, k, v)
        await db.flush()
        return obj
