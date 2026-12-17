"""套餐 Service。"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.core.exceptions import BizException, ErrCode
from app.db.session import get_db
from app.integrations.cos_client import get_cos_client
from app.repositories.combo import ComboItemRepository, ComboRepository
from app.repositories.goods import GoodsRepository
from app.schemas.combo import ComboCreate, ComboUpdate


VALID_STATUS = {"draft", "on_shelf", "off_shelf"}


def _presign_combo(c) -> None:
    """对 ORM Combo 对象做签名 URL 替换（仅改返回值，不标记 dirty，避免写回数据库）。"""
    cos = get_cos_client()
    if c.main_image_url:
        set_committed_value(c, "main_image_url", cos.maybe_presign(c.main_image_url))


def _presign_list(items) -> None:
    for c in items:
        _presign_combo(c)


class ComboService:
    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        keyword: str | None = None,
    ):
        items, total = await ComboRepository.page(
            db, page=page, page_size=page_size, status=status, keyword=keyword
        )
        _presign_list(items)
        return items, total

    @staticmethod
    async def get(db: AsyncSession, combo_id: int):
        obj = await ComboRepository.get(db, combo_id)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"套餐 {combo_id} 不存在")
        _presign_combo(obj)
        return obj

    @staticmethod
    async def create(db: AsyncSession, body: ComboCreate):
        if body.status not in VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, f"status 非法：{body.status}")
        if not body.items:
            raise BizException(ErrCode.BAD_REQUEST, "套餐至少包含 1 件商品")

        # 校验 goods_id 存在
        for it in body.items:
            g = await GoodsRepository.get(db, it.goods_id, with_spec=False)
            if not g:
                raise BizException(ErrCode.BAD_REQUEST, f"商品 {it.goods_id} 不存在")

        combo = await ComboRepository.create(
            db,
            title=body.title,
            main_image_url=body.main_image_url,
            sale_price=body.sale_price,
            lead_hours=body.lead_hours,
            daily_limit_total=body.daily_limit_total,
            allergen_tags=body.allergen_tags,
            detail_rich_text=body.detail_rich_text,
            status=body.status,
        )
        await ComboItemRepository.create_batch(
            db,
            combo.id,
            [it.model_dump() for it in body.items],
        )
        obj = await ComboRepository.get(db, combo.id)
        _presign_combo(obj)
        return obj

    @staticmethod
    async def update(db: AsyncSession, combo_id: int, body: ComboUpdate):
        await ComboService.get(db, combo_id)
        data = body.model_dump(exclude_unset=True)
        if "status" in data and data["status"] not in VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, f"status 非法：{data['status']}")
        obj = await ComboRepository.update(db, combo_id, **data)
        _presign_combo(obj)
        return obj

    @staticmethod
    async def replace_items(db: AsyncSession, combo_id: int, items):
        await ComboService.get(db, combo_id)
        for it in items:
            g = await GoodsRepository.get(db, it.goods_id, with_spec=False)
            if not g:
                raise BizException(ErrCode.BAD_REQUEST, f"商品 {it.goods_id} 不存在")
        await ComboItemRepository.delete_by_combo(db, combo_id)
        await ComboItemRepository.create_batch(
            db, combo_id, [it.model_dump() for it in items]
        )
        obj = await ComboRepository.get(db, combo_id)
        _presign_combo(obj)
        return obj

    @staticmethod
    async def delete(db: AsyncSession, combo_id: int) -> None:
        if not await ComboRepository.soft_delete(db, combo_id):
            raise BizException(ErrCode.NOT_FOUND, f"套餐 {combo_id} 不存在")
