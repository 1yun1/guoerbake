"""退款仓储层（纯 DB 操作，无业务规则）。"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, RefundRecord


class RefundRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_refund_no(self, refund_no: str) -> RefundRecord | None:
        stmt = select(RefundRecord).where(RefundRecord.refund_no == refund_no)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_by_order_id(self, order_id: int) -> list[RefundRecord]:
        stmt = select(RefundRecord).where(RefundRecord.order_id == order_id).order_by(RefundRecord.created_at.desc())
        return list((await self.db.execute(stmt)).scalars().all())

    async def page(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        status: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> tuple[list[RefundRecord], int]:
        """退款流水台账分页列表。

        keyword: 退款号 / 订单号模糊搜索
        """
        where = []
        if status:
            where.append(RefundRecord.status == status)
        if start_date is not None:
            where.append(RefundRecord.created_at >= datetime.combine(start_date, datetime.min.time()))
        if end_date is not None:
            where.append(RefundRecord.created_at <= datetime.combine(end_date, datetime.max.time()))

        if keyword:
            kw = f"%{keyword}%"
            where.append(
                or_(
                    RefundRecord.refund_no.like(kw),
                    Order.order_no.like(kw),
                )
            )
            count = (
                await self.db.execute(
                    select(func.count())
                    .select_from(RefundRecord)
                    .join(Order, RefundRecord.order_id == Order.id)
                    .where(*where)
                )
            ).scalar_one()
            stmt = (
                select(RefundRecord)
                .join(Order, RefundRecord.order_id == Order.id)
                .where(*where)
                .order_by(RefundRecord.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            items = list((await self.db.execute(stmt)).scalars().unique().all())
        else:
            count = (await self.db.execute(select(func.count()).select_from(RefundRecord).where(*where))).scalar_one()
            stmt = (
                select(RefundRecord)
                .where(*where)
                .order_by(RefundRecord.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            items = (await self.db.execute(stmt)).scalars().all()

        return items, count

    async def batch_get_orders(self, order_ids: list[int]) -> dict[int, Order]:
        """批量查订单，返回 {order_id: Order}。"""
        if not order_ids:
            return {}
        stmt = select(Order).where(Order.id.in_(order_ids))
        result = await self.db.execute(stmt)
        return {o.id: o for o in result.scalars().all()}

    async def create_pending(
        self,
        order_id: int,
        payment_id: int,
        refund_no: str,
        refund_type: str,
        refund_amount: Decimal,
        reason: str,
        operator_id: int | None,
        deposit_action: str | None = None,
        deposit_amount: Decimal | None = None,
    ) -> RefundRecord:
        r = RefundRecord(
            order_id=order_id,
            payment_id=payment_id,
            refund_type=refund_type,
            refund_no=refund_no,
            refund_amount=refund_amount,
            deposit_action=deposit_action,
            deposit_amount=deposit_amount or Decimal("0.00"),
            status="pending",
            reason=reason,
            operator_id=operator_id,
            processed_at=datetime.now(),
        )
        self.db.add(r)
        await self.db.flush()
        return r

    async def mark_success(
        self,
        refund: RefundRecord,
        transaction_refund_id: str | None = None,
        raw_callback: dict | None = None,
    ) -> RefundRecord:
        refund.status = "success"
        if transaction_refund_id:
            refund.transaction_refund_id = transaction_refund_id
        if raw_callback is not None:
            refund.raw_callback = raw_callback
        await self.db.flush()
        return refund

    async def mark_failed(
        self,
        refund: RefundRecord,
        raw_callback: dict | None = None,
    ) -> RefundRecord:
        refund.status = "failed"
        if raw_callback is not None:
            refund.raw_callback = raw_callback
        await self.db.flush()
        return refund
