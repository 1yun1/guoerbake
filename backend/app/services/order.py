"""
订单 Service。核心职责：
  1. 下单参数全链路校验（商品上架 / SKU 存在 / 预定时间 lead_hours / 配送规则 / 过敏确认）
  2. 金额计算（goods / freight / discount / deposit / final，本阶段 discount/deposit 先 0）
  3. 订单号生成 + 幂等（Idempotency-Key 查重复 + order_no 唯一兜底）
  4. 状态机流转（严格控制合法 transition，非法 BizException）
  5. 取餐码生成（Redis INCR + 数据库唯一索引兜底）
  6. 商家接单 / 取消 / 核销 / 完成

⚠️ 暂不实现：微信支付回调（置 pending_pay → pending_confirm）、退款 / 售后、定时自动取消、AI 备注解析。
"""
from __future__ import annotations

import secrets
import string
from datetime import datetime, date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.models.coupon import Coupon, UserCoupon
from app.models.goods import Goods, GoodsSku
from app.models.order import OrderItem
from app.redis.redis_client import get_redis
from app.repositories.order import (
    OrderItemRepository,
    OrderRepository,
    PickupCodeRepository,
)
from app.repositories.shop_config import ShopConfigRepository
from app.schemas.order import CreateOrder


# =========================================================
# 1. 状态机
# =========================================================

_STATE_MACHINE: dict[str, set[str]] = {
    "pending_pay":      {"cancelled"},
    "pending_confirm":  {"making", "cancelled", "aftersale"},
    "making":           {"ready_for_pickup", "delivering", "aftersale"},
    "ready_for_pickup": {"completed", "aftersale"},
    "delivering":       {"delivered", "aftersale"},
    "delivered":        {"completed", "aftersale"},
    "completed":        set(),
    "cancelled":        set(),
    "aftersale":        set(),
}

_MERCHANT_CANCEL_ALLOWED = {"pending_confirm", "making"}
_BUYER_CANCEL_ALLOWED = {"pending_pay"}


# =========================================================
# 2. 工具
# =========================================================

def _gen_order_no() -> str:
    now = datetime.now()
    ts = now.strftime("%Y%m%d%H%M%S")
    rnd = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
    return f"O{ts}{rnd}"


async def _gen_pickup_code(db: AsyncSession, order_id: int) -> dict:
    """自提订单取餐码生成：Redis INCR + PickupCode 表唯一兜底。"""
    today = date.today()
    redis = get_redis()
    seq = await redis.incr(f"pickup_seq:{today.strftime('%Y%m%d')}")
    code_text = f"{today.strftime('%m%d')}-{seq:03d}"
    return {
        "order_id": order_id,
        "code_text": code_text,
        "pickup_date": today,
        "daily_seq": seq,
        "status": "pending",
    }


def _calc_freight(delivery_rules: dict | None, goods_amount: Decimal) -> Decimal:
    """根据 ShopConfig.delivery_rules 算运费。无配置则 0。"""
    if not delivery_rules:
        return Decimal("0.00")
    base = Decimal(str(delivery_rules.get("base_fee", 0)))
    free = Decimal(str(delivery_rules.get("free_threshold", 0)))
    if free > 0 and goods_amount >= free:
        return Decimal("0.00")
    return base


async def _apply_coupon(
    db: AsyncSession,
    *,
    buyer_id: int,
    user_coupon_id: int,
    order_goods: list[dict],
    goods_amount: Decimal,
) -> tuple[Decimal, UserCoupon]:
    """校验用户优惠券 + 订单商品范围，返回 (优惠金额, 券实例)。

    范围计算口径：仅命中分类/商品的商品金额参与门槛判断与优惠计算。
    """
    uc = await db.get(UserCoupon, user_coupon_id)
    if not uc:
        raise BizException(ErrCode.BAD_REQUEST, f"优惠券 {user_coupon_id} 不存在")
    if uc.user_id != buyer_id:
        raise BizException(ErrCode.FORBIDDEN, "该优惠券不属于当前用户")
    if uc.status != 0:
        raise BizException(ErrCode.BAD_REQUEST, "该优惠券已使用或已过期")

    coupon = await db.get(Coupon, uc.coupon_id)
    if not coupon or coupon.is_deleted:
        raise BizException(ErrCode.BAD_REQUEST, "优惠券不存在或已删除")
    if coupon.status != 1:
        raise BizException(ErrCode.BAD_REQUEST, "优惠券已停用")

    now = datetime.now()
    # 券实例有效期 + 模板有效期 双重校验
    if uc.valid_from and now < uc.valid_from:
        raise BizException(ErrCode.BAD_REQUEST, "优惠券尚未生效")
    if uc.valid_to and now > uc.valid_to:
        raise BizException(ErrCode.BAD_REQUEST, "优惠券已过期")
    if coupon.valid_from and now < coupon.valid_from:
        raise BizException(ErrCode.BAD_REQUEST, "优惠券尚未生效")
    if coupon.valid_to and now > coupon.valid_to:
        raise BizException(ErrCode.BAD_REQUEST, "优惠券已过期")

    # 按适用范围计算「命中商品金额」
    scope_ids = {int(i) for i in (coupon.scope_ids or [])}
    if coupon.scope == 0:
        matched = goods_amount
    elif coupon.scope == 1:
        matched = sum(
            (g["subtotal"] for g in order_goods if g["category_id"] in scope_ids),
            Decimal("0.00"),
        )
    else:
        matched = sum(
            (g["subtotal"] for g in order_goods if g["goods_id"] in scope_ids),
            Decimal("0.00"),
        )

    if matched <= 0:
        raise BizException(ErrCode.BAD_REQUEST, "订单中没有该优惠券适用的商品")
    if matched < Decimal(str(coupon.min_amount)):
        raise BizException(
            ErrCode.BAD_REQUEST,
            f"优惠金额可用商品合计 ¥{matched} 未达到使用门槛 ¥{coupon.min_amount}",
        )

    value = Decimal(str(coupon.discount_value))
    if coupon.discount_type == "percent":
        discount = (matched * (Decimal("100") - value) / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        discount = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 优惠不能超过命中金额
    if discount > matched:
        discount = matched
    if discount < 0:
        discount = Decimal("0.00")
    return discount, uc


# =========================================================
# 3. OrderService
# =========================================================

class OrderService:
    # ---------- 买家侧：下单 ----------
    @staticmethod
    async def create(
        db: AsyncSession,
        *,
        buyer_id: int,
        body: CreateOrder,
        idempotency_key: str | None = None,
    ) -> tuple:
        """返回 (order, items)。"""
        # --- 幂等 ---
        if idempotency_key:
            existed = await OrderRepository.get_by_idempotency(db, idempotency_key)
            if existed:
                items = (await db.execute(
                    select(OrderItem).where(OrderItem.order_id == existed.order_id)
                )).scalars().all()
                return existed, items

        # --- 商品 + SKU 校验 ---
        goods_amount = Decimal("0.00")
        items_to_insert = []
        order_goods: list[dict] = []  # 供优惠券范围校验使用

        for it in body.items:
            goods = await db.get(Goods, it.goods_id)
            if not goods or goods.is_deleted:
                raise BizException(ErrCode.BAD_REQUEST, f"商品 {it.goods_id} 不存在")
            if goods.status != "on_shelf":
                raise BizException(ErrCode.BAD_REQUEST, f"商品「{goods.title}」未上架")

            # 预定时间 ≥ now + lead_hours
            reserve_dt = datetime.combine(
                body.reserve_date,
                datetime.strptime(body.reserve_time, "%H:%M").time(),
            )
            if reserve_dt <= datetime.now() + timedelta(hours=goods.lead_hours):
                raise BizException(
                    ErrCode.BAD_REQUEST,
                    f"「{goods.title}」需提前 {goods.lead_hours} 小时预定",
                )

            # 可用日期排除
            exclude = (goods.available_dates or {}).get("exclude", [])
            if body.reserve_date.strftime("%Y-%m-%d") in exclude:
                raise BizException(ErrCode.BAD_REQUEST, f"「{goods.title}」不接受该日期预定")

            # SKU / 无规格商品 price
            if goods.dimensions:
                if not it.sku_id:
                    raise BizException(ErrCode.BAD_REQUEST, f"「{goods.title}」需选择规格")
                sku = await db.get(GoodsSku, it.sku_id)
                if not sku or sku.is_deleted or sku.goods_id != it.goods_id or sku.status != 1:
                    raise BizException(ErrCode.BAD_REQUEST, f"商品「{goods.title}」的规格不可售")
                unit_price = sku.sale_price
                spec_name = sku.spec_name
            else:
                if it.sku_id:
                    raise BizException(ErrCode.BAD_REQUEST, f"商品「{goods.title}」无规格，sku_id 应为空")
                if goods.goods_price is None:
                    raise BizException(ErrCode.BAD_REQUEST, f"商品「{goods.title}」价格未配置")
                unit_price = goods.goods_price
                spec_name = None

            subtotal = unit_price * it.quantity
            goods_amount += subtotal
            order_goods.append({
                "goods_id": goods.id,
                "category_id": goods.category_id,
                "subtotal": subtotal,
            })
            items_to_insert.append({
                "goods_id": goods.id,
                "sku_id": it.sku_id,
                "goods_title": goods.title,
                "spec_name": spec_name,
                "quantity": it.quantity,
                "unit_price": unit_price,
                "subtotal": subtotal,
            })

        # --- 配送字段 ---
        if body.delivery_type == "delivery":
            if not all([body.receiver_name, body.receiver_phone, body.receiver_address]):
                raise BizException(ErrCode.BAD_REQUEST, "配送订单必须填写收件人/电话/地址")
        else:
            if not body.pickup_point:
                raise BizException(ErrCode.BAD_REQUEST, "自提订单必须选择自提点")

        # --- 过敏二次确认 ---
        if not body.allergen_confirmed:
            raise BizException(ErrCode.BAD_REQUEST, "必须勾选过敏风险二次确认")

        # --- 运费 + 金额 ---
        shop_cfg = await ShopConfigRepository.get_single(db)
        freight_amount = Decimal("0.00")
        if body.delivery_type == "delivery":
            freight_amount = _calc_freight(
                shop_cfg.delivery_rules if shop_cfg else None, goods_amount,
            )

        # --- 优惠券（金额门槛 + 商品范围）---
        discount_amount = Decimal("0.00")
        used_coupon: UserCoupon | None = None
        if body.user_coupon_id:
            discount_amount, used_coupon = await _apply_coupon(
                db,
                buyer_id=buyer_id,
                user_coupon_id=body.user_coupon_id,
                order_goods=order_goods,
                goods_amount=goods_amount,
            )

        deposit_amount = Decimal("0.00")
        final_amount = goods_amount + freight_amount - discount_amount

        # --- 写 Order ---
        order = await OrderRepository.create(
            db,
            order_no=_gen_order_no(),
            buyer_id=buyer_id,
            merchant_id=None,
            delivery_type=body.delivery_type,
            status="pending_pay",
            reserve_date=body.reserve_date,
            reserve_time=body.reserve_time,
            goods_amount=goods_amount,
            freight_amount=freight_amount,
            discount_amount=discount_amount,
            deposit_amount=deposit_amount,
            final_amount=final_amount,
            receiver_name=body.receiver_name,
            receiver_phone=body.receiver_phone,
            receiver_address=body.receiver_address,
            pickup_point=body.pickup_point,
            remark=body.remark,
            allergen_confirmed=body.allergen_confirmed,
            idempotency_key=idempotency_key,
        )

        await OrderItemRepository.create_batch(db, order.id, items_to_insert)

        # --- 核销优惠券 ---
        if used_coupon is not None:
            used_coupon.status = 1
            used_coupon.used_at = datetime.now()
            used_coupon.used_order_id = order.id
            await db.flush()

        return order, items_to_insert

    # ---------- 买家查询 ----------
    @staticmethod
    async def page_buyer(db: AsyncSession, *, buyer_id: int, page: int, page_size: int, status: str | None = None):
        return await OrderRepository.page(db, page=page, page_size=page_size, buyer_id=buyer_id, status=status)

    @staticmethod
    async def get_buyer(db: AsyncSession, *, buyer_id: int, order_id: int):
        order = await OrderRepository.get(db, order_id)
        if not order or order.buyer_id != buyer_id:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        return order

    # ---------- 商家查询 ----------
    @staticmethod
    async def page_merchant(
        db: AsyncSession,
        *,
        merchant_id: int,
        page: int,
        page_size: int,
        status: str | None = None,
        keyword: str | None = None,
        delivery_type: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ):
        orders, total = await OrderRepository.page(
            db,
            page=page, page_size=page_size,
            merchant_id=merchant_id, status=status,
            keyword=keyword, delivery_type=delivery_type,
            start_date=start_date, end_date=end_date,
        )
        orders = await OrderService._enrich_list(db, orders)
        return orders, total

    @staticmethod
    async def get_merchant(db: AsyncSession, *, merchant_id: int, order_id: int):
        order = await OrderRepository.get(db, order_id)
        if not order or order.merchant_id != merchant_id:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        return order

    # ---------- 状态流转：底层 ----------
    @staticmethod
    async def _transition(
        db: AsyncSession,
        *,
        order_id: int,
        target: str,
        actor_merchant_id: int | None = None,
        reason: str | None = None,
    ):
        order = await OrderRepository.get(db, order_id)
        if not order:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")

        legal_next = _STATE_MACHINE.get(order.status, set())
        if target not in legal_next:
            raise BizException(
                ErrCode.BAD_REQUEST,
                f"当前状态 {order.status} 不可流转到 {target}，合法下一状态：{sorted(legal_next) or '终态'}",
            )

        patch: dict = {"status": target}
        now = datetime.now()

        if target == "making":
            patch["merchant_confirmed_at"] = now
            # 自提订单进入 making 时生成取餐码
            if order.delivery_type == "pickup":
                code_data = await _gen_pickup_code(db, order.id)
                await PickupCodeRepository.create(db, **code_data)

        if target == "cancelled":
            patch["cancelled_at"] = now
            if reason:
                patch["cancel_reason"] = reason
            pc = await PickupCodeRepository.get_by_order(db, order.id)
            if pc:
                await PickupCodeRepository.update(db, pc.id, is_invalidated=True)

        if target == "completed":
            patch["completed_at"] = now
            # 自提：核销
            pc = await PickupCodeRepository.get_by_order(db, order.id)
            if pc:
                await PickupCodeRepository.update(
                    db, pc.id, status="used", verified_at=now, verified_by=actor_merchant_id,
                )

        return await OrderRepository.update(db, order_id, **patch)

    # ---------- 商家：接单 ----------
    @staticmethod
    async def merchant_confirm(db: AsyncSession, *, merchant_id: int, order_id: int):
        order = await OrderRepository.get(db, order_id, with_items=False)
        if not order:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        # 绑定商家（第一次接管）
        if order.merchant_id is None:
            await OrderRepository.update(db, order_id, merchant_id=merchant_id)
        return await OrderService._transition(db, order_id=order_id, target="making", actor_merchant_id=merchant_id)

    # ---------- 商家：取消 / 拒单 ----------
    @staticmethod
    async def merchant_cancel(db: AsyncSession, *, merchant_id: int, order_id: int, reason: str | None = None):
        order = await OrderRepository.get(db, order_id, with_items=False)
        if not order or order.merchant_id != merchant_id:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        if order.status not in _MERCHANT_CANCEL_ALLOWED:
            raise BizException(ErrCode.BAD_REQUEST, f"当前状态 {order.status} 不允许商家取消")
        return await OrderService._transition(db, order_id=order_id, target="cancelled", reason=reason)

    # ---------- 商家：出餐 / 配送 ----------
    @staticmethod
    async def merchant_mark_ready(db: AsyncSession, *, merchant_id: int, order_id: int):
        order = await OrderRepository.get(db, order_id, with_items=False)
        if not order:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        if order.merchant_id is None:
            await OrderRepository.update(db, order_id, merchant_id=merchant_id)
        target = "ready_for_pickup" if order.delivery_type == "pickup" else "delivering"
        return await OrderService._transition(db, order_id=order_id, target=target)

    # ---------- 商家：已送达 ----------
    @staticmethod
    async def merchant_mark_delivered(db: AsyncSession, *, merchant_id: int, order_id: int):
        order = await OrderRepository.get(db, order_id, with_items=False)
        if not order or order.merchant_id != merchant_id:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        return await OrderService._transition(db, order_id=order_id, target="delivered")

    # ---------- 商家：核销自提（手动输入取餐码） ----------
    @staticmethod
    async def merchant_verify_pickup(db: AsyncSession, *, merchant_id: int, code_text: str):
        pc = await PickupCodeRepository.get_by_code(db, code_text)
        if not pc or pc.is_invalidated:
            raise BizException(ErrCode.BAD_REQUEST, "取餐码无效")
        if pc.status != "pending":
            raise BizException(ErrCode.BAD_REQUEST, f"取餐码已 {pc.status}")
        return await OrderService._transition(
            db, order_id=pc.order_id, target="completed", actor_merchant_id=merchant_id,
        )

    # ---------- 商家：标记完成（配送） ----------
    @staticmethod
    async def merchant_complete(db: AsyncSession, *, merchant_id: int, order_id: int):
        order = await OrderRepository.get(db, order_id, with_items=False)
        if not order or order.merchant_id != merchant_id:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        return await OrderService._transition(db, order_id=order_id, target="completed")

    # ---------- 买家：取消 ----------
    @staticmethod
    async def buyer_cancel(db: AsyncSession, *, buyer_id: int, order_id: int, reason: str | None = None):
        order = await OrderRepository.get(db, order_id, with_items=False)
        if not order or order.buyer_id != buyer_id:
            raise BizException(ErrCode.NOT_FOUND, f"订单 {order_id} 不存在")
        if order.status not in _BUYER_CANCEL_ALLOWED:
            raise BizException(ErrCode.BAD_REQUEST, f"当前状态 {order.status} 不允许买家取消")
        return await OrderService._transition(db, order_id=order_id, target="cancelled", reason=reason)

    # ---------- admin 汇总 ----------
    @staticmethod
    async def page_admin(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        keyword: str | None = None,
        delivery_type: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ):
        orders, total = await OrderRepository.page(
            db,
            page=page, page_size=page_size,
            status=status,
            keyword=keyword, delivery_type=delivery_type,
            start_date=start_date, end_date=end_date,
        )
        orders = await OrderService._enrich_list(db, orders)
        return orders, total

    # ---------- 工具：批量填充 items / buyer 信息 ----------
    @staticmethod
    async def _enrich_list(db: AsyncSession, orders: list) -> list:
        """Order 模型未定义 items/buyer relationship，这里独立批量查询后 setattr 补到对象上。"""
        if not orders:
            return orders
        order_ids = [o.id for o in orders]
        buyer_ids = list({o.buyer_id for o in orders if o.buyer_id})
        items_map = await OrderRepository.batch_get_items(db, order_ids)
        buyer_map = await OrderRepository.batch_get_buyers(db, buyer_ids)
        for o in orders:
            # setattr 到 SQLAlchemy 对象上，model_validate 能读到
            setattr(o, "items", items_map.get(o.id, []))
            buyer = buyer_map.get(o.buyer_id)
            setattr(o, "buyer_nickname", buyer.nickname if buyer else None)
            setattr(o, "buyer_phone", buyer.phone if buyer else None)
        return orders
