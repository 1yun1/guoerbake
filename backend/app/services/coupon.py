"""优惠券 Service。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.models.category import Category
from app.models.goods import Goods
from app.repositories.coupon import CouponRepository
from app.schemas.coupon import CouponCreate, CouponUpdate


VALID_DISCOUNT_TYPE = {"fixed", "percent"}
VALID_STATUS = {0, 1}
VALID_SCOPE = {0, 1, 2}


async def _normalize_scope_ids(
    db: AsyncSession, scope: int, scope_ids: list[int] | None
) -> list[int]:
    """scope=0 固定存 []；scope=1/2 去重排序并校验 id 真实存在。"""
    if scope == 0:
        return []
    ids = sorted({int(i) for i in (scope_ids or [])})
    if not ids:
        raise BizException(ErrCode.BAD_REQUEST, "选择指定分类/商品时至少需要勾选一项")

    model = Category if scope == 1 else Goods
    existing = (await db.execute(
        select(model.id).where(
            model.id.in_(ids),
            model.is_deleted == False,  # noqa: E712
        )
    )).scalars().all()
    missing = sorted(set(ids) - set(existing))
    if missing:
        label = "分类" if scope == 1 else "商品"
        raise BizException(ErrCode.BAD_REQUEST, f"{label}不存在：{missing}")
    return ids


class CouponService:
    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        status: int | None = None,
        keyword: str | None = None,
    ):
        return await CouponRepository.page(
            db, page=page, page_size=page_size, status=status, keyword=keyword
        )

    @staticmethod
    async def get(db: AsyncSession, coupon_id: int):
        obj = await CouponRepository.get(db, coupon_id)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"优惠券 {coupon_id} 不存在")
        return obj

    @staticmethod
    async def create(db: AsyncSession, body: CouponCreate):
        if body.discount_type not in VALID_DISCOUNT_TYPE:
            raise BizException(
                ErrCode.BAD_REQUEST,
                f"discount_type 非法：{body.discount_type}，仅支持 fixed / percent",
            )
        if body.status not in VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, "status 只能是 0/1")
        if body.scope not in VALID_SCOPE:
            raise BizException(ErrCode.BAD_REQUEST, "scope 只能是 0/1/2")
        if body.discount_value <= 0:
            raise BizException(ErrCode.BAD_REQUEST, "discount_value 必须大于 0")
        if body.discount_type == "percent" and body.discount_value > 100:
            raise BizException(ErrCode.BAD_REQUEST, "percent 折扣百分比不能超过 100")
        if body.min_amount < 0:
            raise BizException(ErrCode.BAD_REQUEST, "min_amount 不能为负")
        if body.total_count < 0:
            raise BizException(ErrCode.BAD_REQUEST, "total_count 不能为负")
        if body.valid_from and body.valid_to and body.valid_from > body.valid_to:
            raise BizException(ErrCode.BAD_REQUEST, "valid_from 不能晚于 valid_to")

        scope_ids = await _normalize_scope_ids(db, body.scope, body.scope_ids)

        return await CouponRepository.create(
            db,
            name=body.name,
            discount_type=body.discount_type,
            discount_value=body.discount_value,
            min_amount=body.min_amount,
            scope=body.scope,
            scope_ids=scope_ids,
            total_count=body.total_count,
            remain_count=body.total_count,  # 默认剩余 = 发放总量
            valid_from=body.valid_from,
            valid_to=body.valid_to,
            status=body.status,
            remark=body.remark,
        )

    @staticmethod
    async def update(db: AsyncSession, coupon_id: int, body: CouponUpdate):
        current = await CouponService.get(db, coupon_id)  # 先存在性校验
        data = body.model_dump(exclude_unset=True)

        if "scope" in data and data["scope"] is not None and data["scope"] not in VALID_SCOPE:
            raise BizException(ErrCode.BAD_REQUEST, "scope 只能是 0/1/2")
        if "scope" in data or "scope_ids" in data:
            # 按「改后最终状态」校验并归一化范围
            final_scope = data.get("scope") if data.get("scope") is not None else current.scope
            final_ids = data["scope_ids"] if "scope_ids" in data else current.scope_ids
            data["scope_ids"] = await _normalize_scope_ids(db, final_scope, final_ids)
            data["scope"] = final_scope

        if "discount_type" in data and data["discount_type"] not in VALID_DISCOUNT_TYPE:
            raise BizException(
                ErrCode.BAD_REQUEST,
                f"discount_type 非法：{data['discount_type']}",
            )
        # 按「改后最终状态」校验百分比上限
        final_type = data.get("discount_type", current.discount_type)
        final_value = data.get("discount_value", current.discount_value)
        if final_type == "percent" and final_value is not None and final_value > 100:
            raise BizException(ErrCode.BAD_REQUEST, "percent 折扣百分比不能超过 100")
        if "status" in data and data["status"] not in VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, "status 只能是 0/1")
        if "discount_value" in data and data["discount_value"] is not None and data["discount_value"] <= 0:
            raise BizException(ErrCode.BAD_REQUEST, "discount_value 必须大于 0")
        if "min_amount" in data and data["min_amount"] is not None and data["min_amount"] < 0:
            raise BizException(ErrCode.BAD_REQUEST, "min_amount 不能为负")
        if "total_count" in data and data["total_count"] is not None and data["total_count"] < 0:
            raise BizException(ErrCode.BAD_REQUEST, "total_count 不能为负")

        return await CouponRepository.update(db, coupon_id, **data)

    @staticmethod
    async def delete(db: AsyncSession, coupon_id: int) -> None:
        if not await CouponRepository.soft_delete(db, coupon_id):
            raise BizException(ErrCode.NOT_FOUND, f"优惠券 {coupon_id} 不存在")
