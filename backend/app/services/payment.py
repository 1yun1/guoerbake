"""
支付 Service。核心链路：
  1. create_payment  — 买家对 pending_pay 订单发起支付（幂等）
  2. handle_wechat_notify — 微信异步回调：验签 → 解密 → 幂等落库 → 推进订单状态
  3. get_payment_status  — 买家查询自己订单的支付状态

⚠️ 本阶段不做：退款、定时自动取消、支付失败后重试。
⚠️ 回调 URL 必须公网 HTTPS，内网开发可用 cpolar / ngrok 穿透。
"""
from __future__ import annotations

import secrets
import string
from datetime import datetime

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.integrations.wechat_pay import WechatPayError, get_wechat_pay
from app.models.order import Order, Payment
from app.repositories.order import OrderRepository
from app.repositories.payment import PaymentRepository
from app.schemas.payment import (
    CreatePaymentIn,
    PaymentStatusOut,
    WechatNotifyAcknowledgement,
    WechatPrepayOut,
)


def _gen_payment_no() -> str:
    """P + YYYYMMDDHHMMSS + 6 位随机。"""
    now = datetime.now()
    ts = now.strftime("%Y%m%d%H%M%S")
    rnd = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
    return f"P{ts}{rnd}"


class PaymentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.order_repo = OrderRepository(db)
        self.pay_repo = PaymentRepository(db)
        self.wx = get_wechat_pay()

    # ----------------------------------------------------------
    # 1. 发起支付（买家）
    # ----------------------------------------------------------

    async def create_payment(
        self,
        order_no: str,
        current_buyer_id: int,
    ) -> WechatPrepayOut:
        # 1. 找订单
        order = await self.order_repo.get_by_order_no(order_no)
        if order is None or order.is_void:
            raise BizException(ErrCode.NOT_FOUND, "订单不存在")
        if order.buyer_id != current_buyer_id:
            raise BizException(ErrCode.FORBIDDEN, "无权操作该订单")

        if order.status != "pending_pay":
            raise BizException(
                ErrCode.BAD_REQUEST,
                f"订单当前状态为 {order.status}，无法发起支付",
            )

        # 2. 幂等：同订单已有 pending / success 的支付单 → 直接返回
        existing = await self.pay_repo.get_by_mch_order_no(order.order_no)
        if existing is not None and existing.status in ("pending", "success"):
            if existing.status == "success":
                raise BizException(ErrCode.BAD_REQUEST, "订单已支付，请勿重复发起")
            # 已有 pending：直接返回 prepay_id 给前端（微信侧有效期内可直接调起）
            # 但我们没存 prepay_id → 重新下一次单最稳
            await self.pay_repo.mark_failed(existing, raw_callback={"reason": "re-create"})

        # 3. 落 Payment（status=pending）—— 保证微信回调先到时也能命中
        payment_no = _gen_payment_no()
        payment = await self.pay_repo.create(
            order_id=order.id,
            payment_no=payment_no,
            mch_order_no=order.order_no,
            amount=order.final_amount,
        )
        await self.db.commit()
        await self.db.refresh(payment)

        # 4. 微信下单
        try:
            openid = await self._get_buyer_openid(order.buyer_id)
            prepay_id = await self.wx.jsapi_unified_order(
                mch_order_no=order.order_no,
                openid=openid,
                description=f"果儿食光 · {order.order_no}",
                amount_fen=self.wx.yuan_to_fen(order.final_amount),
                attach=str(order.id),
            )
        except WechatPayError as e:
            # 下单失败：回滚 pending 记录
            await self.pay_repo.mark_failed(payment, raw_callback={"error": str(e)})
            await self.db.commit()
            raise BizException(ErrCode.WX_API_ERROR, f"微信下单失败：{e}")

        # 5. 组装前端参数
        jsapi_params = self.wx.build_jsapi_params(prepay_id)

        return WechatPrepayOut(
            order_no=order.order_no,
            payment_no=payment.payment_no,
            amount=order.final_amount,
            expire_seconds=1800,
            **jsapi_params,
        )

    # ----------------------------------------------------------
    # 2. 微信异步回调处理
    # ----------------------------------------------------------

    async def handle_wechat_notify(
        self,
        headers: dict[str, str],
        raw_body: str,
    ) -> WechatNotifyAcknowledgement:
        # 1. 验签（MVP 版返回 True，后续补真实验签）
        if not self.wx.verify_notify_signature(headers, raw_body):
            return WechatNotifyAcknowledgement(code="FAIL", message="验签失败")

        import json as _json
        try:
            notify = _json.loads(raw_body)
        except Exception:
            return WechatNotifyAcknowledgement(code="FAIL", message="请求体非 JSON")

        # 2. 解密 resource
        transaction_id: str
        out_trade_no: str
        result_code: str
        try:
            resource = notify.get("resource", {})
            decrypted = self.wx.decrypt_notify_resource(resource)
            transaction_id = decrypted["transaction_id"]
            out_trade_no = decrypted["out_trade_no"]
            result_code = decrypted["result_code"]
        except Exception as e:
            logger.error(f"支付回调解密/解析失败：{e} raw={raw_body}")
            return WechatNotifyAcknowledgement(code="FAIL", message=f"解析失败：{e}")

        # 3. 幂等：transaction_id 已成功处理 → 直接 ACK
        existing_by_trans = await self.pay_repo.get_by_transaction_id(transaction_id)
        if existing_by_trans is not None and existing_by_trans.status == "success":
            return WechatNotifyAcknowledgement(code="SUCCESS", message="幂等：已处理")

        # 4. 找 mch_order_no 对应的 Payment
        payment = await self.pay_repo.get_by_mch_order_no(out_trade_no)
        if payment is None:
            logger.error(f"支付回调找不到 Payment out_trade_no={out_trade_no}")
            return WechatNotifyAcknowledgement(code="FAIL", message="支付单不存在")

        # 5. 状态推进
        if result_code == "SUCCESS":
            # 5a. Payment success
            await self.pay_repo.mark_success(
                payment,
                transaction_id=transaction_id,
                paid_at=datetime.now(),
                raw_callback=decrypted,
            )
            # 5b. Order：pending_pay → pending_confirm + paid_at
            order: Order = await self.db.get(Order, payment.order_id)
            if order is not None and order.status == "pending_pay":
                order.status = "pending_confirm"
                order.paid_at = datetime.now()
                await self.db.flush()
        else:
            # 非 SUCCESS：标记 failed，不推进订单
            await self.pay_repo.mark_failed(payment, raw_callback=decrypted)

        await self.db.commit()
        return WechatNotifyAcknowledgement(code="SUCCESS", message="成功")

    # ----------------------------------------------------------
    # 3. 查询支付状态（买家）
    # ----------------------------------------------------------

    async def get_payment_status(
        self,
        order_id: int,
        current_buyer_id: int,
    ) -> PaymentStatusOut:
        order = await self.db.get(Order, order_id)
        if order is None or order.is_void:
            raise BizException(ErrCode.NOT_FOUND, "订单不存在")
        if order.buyer_id != current_buyer_id:
            raise BizException(ErrCode.FORBIDDEN, "无权查看该订单")

        payment = await self.pay_repo.get_by_mch_order_no(order.order_no)
        return PaymentStatusOut(
            order_no=order.order_no,
            order_status=order.status,
            payment_status=payment.status if payment else "pending",
            paid_at=payment.paid_at if payment else None,
            transaction_id=payment.transaction_id if payment else None,
            payment_amount=payment.amount if payment else order.final_amount,
        )

    # ----------------------------------------------------------
    # 内部工具
    # ----------------------------------------------------------

    async def _get_buyer_openid(self, buyer_id: int) -> str:
        from app.models.user import User
        user = await self.db.get(User, buyer_id)
        if user is None or not user.openid:
            raise BizException(ErrCode.BAD_REQUEST, "用户 openid 缺失")
        return user.openid
