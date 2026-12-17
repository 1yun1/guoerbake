"""售后纠纷审核流程 API（Tag: 售后 AfterSale）。

⚠️ 本模块**不**调用退款接口。商家同意售后（approve）后，需手动调用 POST /refunds 发起退款。
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ForeignKey, select, Text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_roles
from app.core.exceptions import BizException, ErrCode
from app.db.session import AuditMixin, Base, get_db, money_column
from app.models.order import AfterSale, Order
from app.repositories.order import OrderRepository

router = APIRouter(tags=["售后 AfterSale"])


# ---------- Repository ----------

class AfterSaleRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, aftersale_id: int) -> AfterSale | None:
        return await self.db.get(AfterSale, aftersale_id)

    async def get_by_order(self, order_id: int) -> AfterSale | None:
        stmt = select(AfterSale).where(AfterSale.order_id == order_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_pending_for_merchant(self, merchant_id: int) -> list[AfterSale]:
        stmt = (
            select(AfterSale)
            .join(Order, Order.id == AfterSale.order_id)
            .where(
                Order.merchant_id == merchant_id,
                AfterSale.status == "pending",
            )
            .order_by(AfterSale.created_at.desc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def list_all_pending(self) -> list[AfterSale]:
        stmt = (
            select(AfterSale)
            .where(AfterSale.status == "pending")
            .order_by(AfterSale.created_at.desc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def create_pending(
        self,
        order_id: int,
        buyer_id: int,
        reason_type: str,
        reason_detail: str,
        refund_amount_request: Decimal,
        attachments: str | None,
        order_status_before: str,
    ) -> AfterSale:
        a = AfterSale(
            order_id=order_id,
            buyer_id=buyer_id,
            reason_type=reason_type,
            reason_detail=reason_detail[:500],
            refund_amount_request=refund_amount_request,
            attachments=attachments,
            order_status_before=order_status_before,
            status="pending",
        )
        self.db.add(a)
        await self.db.flush()
        return a

    async def mark_approved(self, a: AfterSale, reviewer_id: int, comment: str) -> AfterSale:
        a.status = "approved"
        a.reviewed_at = datetime.now()
        a.reviewed_by = reviewer_id
        a.review_comment = comment[:500]
        await self.db.flush()
        return a

    async def mark_rejected(self, a: AfterSale, reviewer_id: int, comment: str) -> AfterSale:
        if not comment or not comment.strip():
            raise BizException(ErrCode.BAD_REQUEST, "驳回时必须填写原因")
        a.status = "rejected"
        a.reviewed_at = datetime.now()
        a.reviewed_by = reviewer_id
        a.review_comment = comment[:500]
        await self.db.flush()
        return a

    async def mark_cancelled(self, a: AfterSale) -> AfterSale:
        a.status = "cancelled"
        await self.db.flush()
        return a

    async def mark_closed(self, a: AfterSale) -> AfterSale:
        a.status = "closed"
        await self.db.flush()
        return a


# ---------- Service ----------

class AfterSaleService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.order_repo = OrderRepository(db)
        self.as_repo = AfterSaleRepository(db)

    async def apply(
        self,
        order_no: str,
        buyer_id: int,
        reason_type: str,
        reason_detail: str,
        refund_amount_request: Decimal,
        attachments: str | None = None,
    ) -> AfterSale:
        order = await self.order_repo.get_by_order_no(order_no)
        if order is None or order.is_void:
            raise BizException(ErrCode.NOT_FOUND, "订单不存在")
        if order.buyer_id != buyer_id:
            raise BizException(ErrCode.FORBIDDEN, "无权操作")
        if order.status in ("pending_pay", "cancelled"):
            raise BizException(ErrCode.BAD_REQUEST, f"订单状态 {order.status} 不可申请售后")
        if order.status == "aftersale":
            raise BizException(ErrCode.BAD_REQUEST, "订单已有售后处理中，请勿重复提交")

        existing = await self.as_repo.get_by_order(order.id)
        if existing is not None and existing.status in ("pending", "approved"):
            raise BizException(ErrCode.BAD_REQUEST, "订单已有售后处理中")

        aftersale = await self.as_repo.create_pending(
            order_id=order.id,
            buyer_id=buyer_id,
            reason_type=reason_type,
            reason_detail=reason_detail,
            refund_amount_request=refund_amount_request,
            attachments=attachments,
            order_status_before=order.status,
        )
        order.status = "aftersale"
        await self.db.commit()
        await self.db.refresh(aftersale)
        logger.info(f"[AfterSale] 买家申请 order={order_no} id={aftersale.id}")
        return aftersale

    async def list_pending_for_merchant(self, merchant_id: int) -> list[AfterSale]:
        return await self.as_repo.list_pending_for_merchant(merchant_id)

    async def list_all_pending(self) -> list[AfterSale]:
        return await self.as_repo.list_all_pending()

    async def review(
        self,
        aftersale_id: int,
        decision: Literal["approve", "reject"],
        reviewer_id: int,
        comment: str,
    ) -> AfterSale:
        a = await self.as_repo.get(aftersale_id)
        if a is None:
            raise BizException(ErrCode.NOT_FOUND, "售后申请不存在")
        if a.status != "pending":
            raise BizException(ErrCode.BAD_REQUEST, f"当前状态 {a.status} 不可审核")

        if decision == "approve":
            await self.as_repo.mark_approved(a, reviewer_id=reviewer_id, comment=comment)
            logger.info(f"[AfterSale] 商家同意 id={a.id} order_id={a.order_id}（需手动退款）")
        else:
            await self.as_repo.mark_rejected(a, reviewer_id=reviewer_id, comment=comment)
            order = await self.db.get(Order, a.order_id)
            if order is not None and order.status == "aftersale":
                order.status = a.order_status_before or "completed"
            logger.info(f"[AfterSale] 商家驳回 id={a.id} order_id={a.order_id}")

        await self.db.commit()
        await self.db.refresh(a)
        return a

    async def buyer_cancel(self, aftersale_id: int, buyer_id: int) -> AfterSale:
        a = await self.as_repo.get(aftersale_id)
        if a is None:
            raise BizException(ErrCode.NOT_FOUND, "售后申请不存在")
        if a.buyer_id != buyer_id:
            raise BizException(ErrCode.FORBIDDEN, "无权操作")
        if a.status != "pending":
            raise BizException(ErrCode.BAD_REQUEST, f"当前状态 {a.status} 不可撤销")
        await self.as_repo.mark_cancelled(a)
        order = await self.db.get(Order, a.order_id)
        if order is not None and order.status == "aftersale":
            order.status = a.order_status_before or "completed"
        await self.db.commit()
        await self.db.refresh(a)
        return a

    async def close(self, aftersale_id: int, reviewer_id: int) -> AfterSale:
        """退款到账后商家手动关闭售后单。"""
        a = await self.as_repo.get(aftersale_id)
        if a is None:
            raise BizException(ErrCode.NOT_FOUND, "售后申请不存在")
        if a.status != "approved":
            raise BizException(ErrCode.BAD_REQUEST, f"当前状态 {a.status} 不可关闭")
        await self.as_repo.mark_closed(a)
        order = await self.db.get(Order, a.order_id)
        if order is not None and order.status == "aftersale":
            order.status = "completed"
        await self.db.commit()
        await self.db.refresh(a)
        return a


# ---------- Schemas ----------

class AfterSaleApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_no: str
    reason_type: str = Field(default="other")
    reason_detail: str = Field(default="", max_length=500)
    refund_amount_request: Decimal = Field(default=Decimal("0.00"))
    attachments: str | None = None


class AfterSaleReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    comment: str = Field(default="", max_length=500)


class AfterSaleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    order_id: int
    buyer_id: int
    reason_type: str
    reason_detail: str
    refund_amount_request: Decimal
    attachments: str | None = None
    status: str
    review_comment: str | None = None
    reviewed_at: datetime | None = None
    reviewed_by: int | None = None
    order_status_before: str
    created_at: datetime


class AfterSaleListOut(AfterSaleOut):
    order_no: str | None = None


# ---------- API ----------

@router.post("/aftersale/apply", response_model=AfterSaleOut)
async def buyer_apply(
    body: AfterSaleApplyIn,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
) -> AfterSaleOut:
    """买家提交售后申请。订单自动切到 aftersale 状态。"""
    svc = AfterSaleService(db)
    return await svc.apply(
        order_no=body.order_no,
        buyer_id=int(current_user.payload["uid"]),
        reason_type=body.reason_type,
        reason_detail=body.reason_detail,
        refund_amount_request=body.refund_amount_request,
        attachments=body.attachments,
    )


@router.get("/aftersale/merchant/pending", response_model=list[AfterSaleListOut])
async def merchant_list_pending(
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_roles("merchant", "admin")),
) -> list[AfterSaleListOut]:
    """商家查看待审核售后列表（admin 可看全部，merchant 只看自己接单的）。"""
    svc = AfterSaleService(db)
    uid = int(current_user.payload["uid"])
    roles = current_user.payload.get("roles") or []
    if "admin" in roles:
        list_instances = await svc.list_all_pending()
    else:
        list_instances = await svc.list_pending_for_merchant(merchant_id=uid)
    return await _with_order_no(db, list_instances)


@router.post("/aftersale/{aftersale_id}/review", response_model=AfterSaleOut)
async def merchant_review(
    aftersale_id: int,
    body: AfterSaleReviewIn,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_roles("merchant", "admin")),
) -> AfterSaleOut:
    """商家审核（approve / reject）。驳回时 comment 必填；approve 后需手动调退款接口。"""
    svc = AfterSaleService(db)
    return await svc.review(
        aftersale_id=aftersale_id,
        decision=body.decision,
        reviewer_id=int(current_user.payload["uid"]),
        comment=body.comment,
    )


@router.post("/aftersale/{aftersale_id}/cancel", response_model=AfterSaleOut)
async def buyer_cancel(
    aftersale_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
) -> AfterSaleOut:
    """买家撤销售后申请（仅 pending 可撤销）。订单状态自动回退。"""
    svc = AfterSaleService(db)
    return await svc.buyer_cancel(aftersale_id=aftersale_id, buyer_id=int(current_user.payload["uid"]))


@router.post("/aftersale/{aftersale_id}/close", response_model=AfterSaleOut)
async def merchant_close(
    aftersale_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_roles("merchant", "admin")),
) -> AfterSaleOut:
    """退款到账后商家手动关闭售后单（订单自动切回 completed）。"""
    svc = AfterSaleService(db)
    return await svc.close(aftersale_id=aftersale_id, reviewer_id=int(current_user.payload["uid"]))


async def _with_order_no(db: AsyncSession, aftersales: list[AfterSale]) -> list[AfterSaleListOut]:
    """N+1 友好地把 order_no 注入到返回模型。"""
    order_ids = [a.order_id for a in aftersales]
    if not order_ids:
        return []
    stmt = select(Order.id, Order.order_no).where(Order.id.in_(order_ids))
    rows = (await db.execute(stmt)).all()
    order_map = {oid: ono for oid, ono in rows}
    result = []
    for a in aftersales:
        data = AfterSaleOut.model_validate(a).model_dump()
        result.append(AfterSaleListOut(**data, order_no=order_map.get(a.order_id)))
    return result
