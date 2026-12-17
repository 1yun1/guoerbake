"""支付仓储层（纯 DB 操作，无业务规则）。"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Payment


class PaymentRepository:
    """Payment 表 CRUD + 幂等查询。"""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        order_id: int,
        payment_no: str,
        mch_order_no: str,
        amount: Decimal,
        pay_type: str = "wechat",
    ) -> Payment:
        p = Payment(
            order_id=order_id,
            payment_no=payment_no,
            mch_order_no=mch_order_no,
            amount=amount,
            pay_type=pay_type,
            status="pending",
        )
        self.db.add(p)
        await self.db.flush()
        return p

    async def get_by_mch_order_no(self, mch_order_no: str) -> Payment | None:
        stmt = select(Payment).where(Payment.mch_order_no == mch_order_no)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_by_payment_no(self, payment_no: str) -> Payment | None:
        stmt = select(Payment).where(Payment.payment_no == payment_no)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_by_transaction_id(self, transaction_id: str) -> Payment | None:
        stmt = select(Payment).where(Payment.transaction_id == transaction_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def mark_success(
        self,
        payment: Payment,
        transaction_id: str,
        paid_at: datetime | None = None,
        raw_callback: dict | None = None,
    ) -> Payment:
        payment.transaction_id = transaction_id
        payment.status = "success"
        payment.paid_at = paid_at or datetime.now()
        if raw_callback is not None:
            payment.raw_callback = raw_callback
        await self.db.flush()
        return payment

    async def mark_failed(
        self,
        payment: Payment,
        raw_callback: dict | None = None,
    ) -> Payment:
        payment.status = "failed"
        if raw_callback is not None:
            payment.raw_callback = raw_callback
        await self.db.flush()
        return payment
