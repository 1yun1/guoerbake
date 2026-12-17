"""
退款 Service。核心链路：
  1. create_refund          — 商家对已支付订单发起退款（幂等）
  2. handle_wechat_notify   — 微信退款异步回调：解 resource → 幂等落库
  3. list_by_order          — 查询订单全部退款记录
  4. page                   — 退款流水台账分页列表

⚠️ 本阶段不做：退款审核流（简化为商家直接发起）、售后纠纷、定金单独退还、部分退款累计上限校验。
"""
from __future__ import annotations

import secrets
import string
from datetime import date, datetime
from decimal import Decimal

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.integrations.wechat_pay import WechatPayError, get_wechat_pay
from app.models.order import Order, Payment, RefundRecord
from app.repositories.order import OrderRepository
from app.repositories.payment import PaymentRepository
from app.repositories.refund import RefundRepository
from app.schemas.refund import (
    CreateRefundIn,
    RefundOut,
    WechatRefundNotifyAcknowledgement,
)


def _gen_refund_no() -> str:
    now = datetime.now()
    ts = now.strftime("%Y%m%d%H%M%S")
    rnd = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
    return f"R{ts}{rnd}"


class RefundService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.pay_repo = PaymentRepository(db)
        self.refund_repo = RefundRepository(db)
        self.wx = get_wechat_pay()

    # ----------------------------------------------------------
    # 1. 发起退款（商家）
    # ----------------------------------------------------------

    async def create_refund(
        self,
        body: CreateRefundIn,
        operator_id: int,
    ) -> RefundOut:
        # 1. 订单 + 支付存在性
        order = await OrderRepository.get_by_no(self.db, body.order_no)
        if order is None or order.is_void:
            raise BizException(ErrCode.NOT_FOUND, "订单不存在")

        payment = await self.pay_repo.get_by_mch_order_no(order.order_no)
        if payment is None or payment.status != "success":
            raise BizException(ErrCode.BAD_REQUEST, "订单未支付，无法退款")

        # 2. 部分退款金额校验
        if body.refund_type == "partial":
            if body.refund_amount is None or body.refund_amount <= 0:
                raise BizException(ErrCode.BAD_REQUEST, "部分退款需提供大于 0 的金额")
            if body.refund_amount > payment.amount:
                raise BizException(ErrCode.BAD_REQUEST, f"退款金额不得超过实付金额 {payment.amount}")
            refund_amount = body.refund_amount
        else:
            refund_amount = payment.amount

        # 3. 幂等：同订单 + 同金额 + pending/success 的退款单 → 直接返回
        existing_list = await self.refund_repo.list_by_order_id(order.id)
        for r in existing_list:
            if r.refund_amount == refund_amount and r.status in ("pending", "success"):
                logger.info(f"[Refund] 幂等：订单 {order.order_no} 已有 {r.status} 退款 {r.refund_no}")
                return await self._to_out(r, order_no=order.order_no)

        # 4. 落 RefundRecord（pending）—— 先落库再调微信（防回调先到查不到）
        refund_no = _gen_refund_no()
        refund = await self.refund_repo.create_pending(
            order_id=order.id,
            payment_id=payment.id,
            refund_no=refund_no,
            refund_type=body.refund_type,
            refund_amount=refund_amount,
            reason=body.reason[:200] if body.reason else "",
            operator_id=operator_id,
        )
        await self.db.commit()
        await self.db.refresh(refund)

        # 5. 调微信退款
        try:
            out_refund_no = await self.wx.unified_refund(
                out_trade_no=order.order_no,
                out_refund_no=refund.refund_no,
                refund_amount_fen=self.wx.yuan_to_fen(refund_amount),
                total_amount_fen=self.wx.yuan_to_fen(payment.amount),
                reason=body.reason or "",
            )
            # 微信退款 API 可能同步返回 transaction_refund_id，也可能空（走回调）
            if out_refund_no and out_refund_no != refund.refund_no:
                refund.transaction_refund_id = out_refund_no
                await self.db.commit()
        except WechatPayError as e:
            await self.refund_repo.mark_failed(refund, raw_callback={"error": str(e)})
            await self.db.commit()
            raise BizException(ErrCode.WX_API_ERROR, f"微信退款失败：{e}")

        return await self._to_out(refund, order_no=order.order_no)

    # ----------------------------------------------------------
    # 2. 微信异步退款回调处理
    # ----------------------------------------------------------

    async def handle_wechat_notify(
        self,
        headers: dict[str, str],
        raw_body: str,
    ) -> WechatRefundNotifyAcknowledgement:
        if not self.wx.verify_notify_signature(headers, raw_body):
            return WechatRefundNotifyAcknowledgement(code="FAIL", message="验签失败")

        import json as _json
        try:
            notify = _json.loads(raw_body)
        except Exception:
            return WechatRefundNotifyAcknowledgement(code="FAIL", message="请求体非 JSON")

        try:
            resource = notify.get("resource", {})
            decrypted = self.wx.decrypt_notify_resource(resource)
            refund_id = decrypted.get("refund_id")       # 微信退款单号
            out_refund_no = decrypted.get("out_refund_no")
            refund_state = decrypted.get("refund_state")  # SUCCESS / CLOSED / PROCESSING / ABNORMAL
        except Exception as e:
            logger.error(f"[Refund] 回调解密/解析失败：{e} raw={raw_body}")
            return WechatRefundNotifyAcknowledgement(code="FAIL", message=f"解析失败：{e}")

        # 幂等：SUCCESS 已处理 → 直接 ACK
        refund = await self.refund_repo.get_by_refund_no(out_refund_no)
        if refund is None:
            logger.error(f"[Refund] 回调找不到 refund_no={out_refund_no}")
            return WechatRefundNotifyAcknowledgement(code="FAIL", message="退款单不存在")

        if refund.status == "success":
            return WechatRefundNotifyAcknowledgement(code="SUCCESS", message="幂等：已处理")

        if refund_state == "SUCCESS":
            await self.refund_repo.mark_success(
                refund,
                transaction_refund_id=refund_id,
                raw_callback=decrypted,
            )
            # Payment.status → refunded（只在全额退款时标 refunded，部分退款保持 success）
            if refund.refund_type == "full":
                payment: Payment | None = await self.db.get(Payment, refund.payment_id)
                if payment is not None:
                    payment.status = "refunded"
            await self.db.commit()
        else:
            # CLOSED / PROCESSING / ABNORMAL → 先不改状态，等下一次回调
            logger.warning(f"[Refund] 退款非成功态 state={refund_state} refund_no={out_refund_no}")

        return WechatRefundNotifyAcknowledgement(code="SUCCESS", message="成功")

    # ----------------------------------------------------------
    # 3. 查询订单退款列表（商家）
    # ----------------------------------------------------------

    async def list_by_order(self, order_no: str) -> list[RefundOut]:
        order = await OrderRepository.get_by_no(self.db, order_no)
        if order is None or order.is_void:
            raise BizException(ErrCode.NOT_FOUND, "订单不存在")
        records = await self.refund_repo.list_by_order_id(order.id)
        return [await self._to_out(r, order_no=order.order_no) for r in records]

    # ----------------------------------------------------------
    # 4. 退款流水台账分页列表
    # ----------------------------------------------------------

    async def page(
        self,
        *,
        page: int,
        page_size: int,
        keyword: str | None = None,
        status: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> tuple[list[RefundOut], int]:
        records, total = await self.refund_repo.page(
            page=page, page_size=page_size,
            keyword=keyword, status=status,
            start_date=start_date, end_date=end_date,
        )
        # 批量查订单号
        order_ids = list({r.order_id for r in records})
        order_map = await self.refund_repo.batch_get_orders(order_ids)
        out_list: list[RefundOut] = []
        for r in records:
            order_no = order_map.get(r.order_id).order_no if order_map.get(r.order_id) else None
            out_list.append(await self._to_out(r, order_no=order_no))
        return out_list, total

    # ----------------------------------------------------------
    # 工具
    # ----------------------------------------------------------

    async def _to_out(self, refund: RefundRecord, order_no: str | None = None) -> RefundOut:
        if order_no is None:
            order = await self.db.get(Order, refund.order_id)
            order_no = order.order_no if order else None
        return RefundOut(
            refund_no=refund.refund_no,
            order_no=order_no,
            refund_type=refund.refund_type,
            refund_amount=refund.refund_amount,
            status=refund.status,
            reason=refund.reason,
            created_at=refund.created_at,
            transaction_refund_id=refund.transaction_refund_id,
        )
