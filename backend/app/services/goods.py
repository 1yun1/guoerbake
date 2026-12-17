"""
商品 Service。
核心职责：
  1. 商品 CRUD + 状态流转（draft / on_shelf / off_shelf）
  2. 规格维度 / 选项 upsert，变更后自动按笛卡尔积重算 SKU
  3. 商品克隆复制（README 要求）
"""
from __future__ import annotations

from decimal import Decimal
from itertools import product
from typing import Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.db.session import get_db
from app.models.goods import Goods
from app.repositories.goods import (
    GoodsRepository,
    GoodsSkuRepository,
    SpecDimRepository,
    SpecOptionRepository,
)
from app.schemas.goods import (
    GoodsCreate,
    GoodsUpdate,
    SpecDimIn,
    SpecDimUpsert,
    SpecOptionUpsert,
    SpecOptionReorder,
)


VALID_STATUS = {"draft", "on_shelf", "off_shelf"}


def _finalize_goods(goods):
    """
    所有 Goods ORM 对象返回前的最终处理：
      1. _trim_soft_deleted — 过滤 selectinload 带回来的软删记录
      2. _presign_goods_images — 把 main_image_url / images 里的 COS key 转成签名 URL
    """
    if goods is None:
        return goods
    _trim_soft_deleted(goods)
    _presign_goods_images(goods)
    return goods


def _trim_soft_deleted(goods):
    """
    Goods.dimensions / .skus / dim.options 通过 selectinload 预加载时
    会把 is_deleted=True 的软删记录也带回来（selectinload 不感知业务过滤）。
    这里在返回给上层前手动过滤干净。
    """
    if goods is None:
        return
    dims = getattr(goods, "dimensions", None)
    if dims is not None:
        goods.dimensions = [d for d in dims if not getattr(d, "is_deleted", False)]
        for d in goods.dimensions:
            opts = getattr(d, "options", None)
            if opts is not None:
                d.options = [o for o in opts if not getattr(o, "is_deleted", False)]
    skus = getattr(goods, "skus", None)
    if skus is not None:
        goods.skus = [s for s in skus if not getattr(s, "is_deleted", False)]


def _presign_goods_images(goods):
    """
    main_image_url / images 里可能存的是 COS key（短路径，如 goods/ab/abcdef12.png），
    也可能是老数据的完整签名 URL。统一在这里调 maybe_presign：
      - http(s):// 开头 → 已是完整 URL，原样返回
      - 否则 → 当作 COS key，自动生成签名 URL（默认 1h）
    """
    try:
        from sqlalchemy.orm.attributes import set_committed_value

        from app.integrations.cos_client import get_cos_client
        cos = get_cos_client()
        if not cos.available:
            return  # COS 不可用就跳过，前端拿到 key 自己兜底

        # 主图（set_committed_value：只改返回值，不标记 dirty，避免签名 URL 被写回库）
        main = getattr(goods, "main_image_url", None)
        if main and isinstance(main, str):
            set_committed_value(goods, "main_image_url", cos.maybe_presign(main))

        # 相册
        imgs = getattr(goods, "images", None)
        if imgs and isinstance(imgs, list):
            set_committed_value(
                goods,
                "images",
                [cos.maybe_presign(img) if isinstance(img, str) else img for img in imgs],
            )
    except Exception:
        # presign 失败不阻塞主流程，最多前端图片显示不出来
        pass


async def _build_dimensions_from_request(db: AsyncSession, goods_id: int, dims: list[SpecDimIn]):
    """
    根据请求里的 dimensions 数组：
      - 清空商品原有 dim / option（软删）
      - 重建维度 + 选项
      - 最后触发 SKU 重算
    若 dims 为空数组，即【无规格】商品，仅重建维度 SKU 保持空。
    """
    # 软删旧维度（级联删除由 repo 实现，这里手工调用，保证 is_deleted 标记）
    old_dims = await SpecDimRepository.list_by_goods(db, goods_id)
    for d in old_dims:
        await SpecDimRepository.soft_delete(db, d.id)
        # 关联选项
        opts = await SpecOptionRepository.list_by_dim(db, d.id)
        for o in opts:
            await SpecOptionRepository.soft_delete(db, o.id)

    # 重建
    new_dim_ids = []
    for dim_in in dims:
        dim = await SpecDimRepository.create(
            db,
            goods_id=goods_id,
            dim_name=dim_in.dim_name,
            sort_order=dim_in.sort_order,
        )
        new_dim_ids.append((dim.id, []))
        for opt_in in dim_in.options:
            opt = await SpecOptionRepository.create(
                db,
                dim_id=dim.id,
                option_name=opt_in.option_name,
                sort_order=opt_in.sort_order,
                price_delta=opt_in.price_delta,
            )
            new_dim_ids[-1][1].append(opt)

    # 重算 SKU
    await _regenerate_skus(db, goods_id, new_dim_ids)


async def _regenerate_skus(db: AsyncSession, goods_id: int, dims_with_opts: list[tuple[int, list]]):
    """
    按【维度顺序】笛卡尔积生成 SKU。
      - 先软删当前商品所有 SKU
      - 对每个组合生成一条 GoodsSku
    维度为空 → SKU 不生成（商品只靠 goods_price 卖）。
    """
    # 先软删旧 SKU
    await GoodsSkuRepository.delete_by_goods(db, goods_id)

    if not dims_with_opts:
        return

    # 笛卡尔积：dim_opts[0] × dim_opts[1] × ...
    # 每个元素是 option 对象；先把每维度抽成 opt 列表
    dim_opt_lists = [opts for (_dim_id, opts) in dims_with_opts if opts]
    if not dim_opt_lists:
        # 维度存在但全部空选项，不生成 SKU
        return

    skus_to_create = []
    base_price = Decimal((await GoodsRepository.get(db, goods_id, with_spec=False)).goods_price or 0)
    for combo in product(*dim_opt_lists):
        # option ids
        opt_ids = [o.id for o in combo]
        # option 名称（用于 spec_name）
        opt_names = [o.option_name for o in combo]
        # 计算售价 = base_price + sum(price_delta) — 全部用 Decimal 避免与 base_price(float→Decimal) 混加 TypeError
        delta_sum = sum((Decimal(str(o.price_delta or 0)) for o in combo), Decimal('0'))
        skus_to_create.append({
            "goods_id": goods_id,
            "spec_option_ids": opt_ids,
            "spec_name": "+".join(opt_names),
            "sale_price": base_price + delta_sum,
            "status": 1,
        })

    await GoodsSkuRepository.create_batch(db, skus_to_create)


class GoodsService:
    # ---------- 公开：买家小程序 ----------
    @staticmethod
    async def list_public(db: AsyncSession) -> list:
        return [_finalize_goods(g) for g in await GoodsRepository.list_public(db)]

    # ---------- 后台：列表 + 详情 ----------
    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        category_id: int | None = None,
        keyword: str | None = None,
    ):
        items, total = await GoodsRepository.page(
            db, page=page, page_size=page_size,
            status=status, category_id=category_id, keyword=keyword,
        )
        return [_finalize_goods(g) for g in items], total

    @staticmethod
    async def get(db: AsyncSession, goods_id: int):
        obj = await GoodsRepository.get(db, goods_id)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"商品 {goods_id} 不存在")
        return _finalize_goods(obj)

    # ---------- 创建 ----------
    @staticmethod
    async def create(db: AsyncSession, body: GoodsCreate):
        if body.status not in VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, f"status 非法：{body.status}")
        # 无规格 → goods_price 必须填
        if not body.dimensions and body.goods_price is None:
            raise BizException(ErrCode.BAD_REQUEST, "无规格商品必须填写 goods_price")
        # 有规格 → goods_price 作为 SKU 基础价，必填
        if body.dimensions and body.goods_price is None:
            raise BizException(ErrCode.BAD_REQUEST, "带规格商品必须填写 goods_price（作为 SKU 基础价）")

        obj = await GoodsRepository.create(db, **body.model_dump(exclude={"dimensions"}))
        if body.dimensions:
            await _build_dimensions_from_request(db, obj.id, body.dimensions)
        return _finalize_goods(await GoodsRepository.get(db, obj.id))

    # ---------- 更新 ----------
    @staticmethod
    async def update(db: AsyncSession, goods_id: int, body: GoodsUpdate):
        await GoodsService.get(db, goods_id)
        data = body.model_dump(exclude_unset=True)
        if "status" in data and data["status"] not in VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, f"status 非法：{data['status']}")
        # update 用 with_spec=False，返回对象没有 dimensions/skus，不需要 trim
        return await GoodsRepository.update(db, goods_id, **data)

    # ---------- 克隆复制 ----------
    @staticmethod
    async def clone(db: AsyncSession, goods_id: int):
        """
        一键复制：主表字段全拷 + 规格维度 + 规格选项 + SKU 全部重建。
        克隆后自动归为草稿，避免误上架。
        """
        src = _finalize_goods(await GoodsRepository.get(db, goods_id))
        if not src:
            raise BizException(ErrCode.NOT_FOUND, f"商品 {goods_id} 不存在")

        new_goods = await GoodsRepository.create(
            db,
            category_id=src.category_id,
            title=f"{src.title}（副本）",
            main_image_url=src.main_image_url,
            images=list(src.images or []),
            status="draft",
            goods_price=src.goods_price,
            lead_hours=src.lead_hours,
            available_dates=src.available_dates,
            daily_limit_total=src.daily_limit_total,
            daily_limit_per_user=src.daily_limit_per_user,
            allergen_tags=src.allergen_tags,
            detail_rich_text=src.detail_rich_text,
            sort_order=src.sort_order,
        )

        # 复制规格维度与选项（src.dimensions 已经过 trim，不含软删）
        dims_to_rebuild: list[SpecDimIn] = []
        for dim in src.dimensions:
            dims_to_rebuild.append(
                SpecDimIn(
                    dim_name=dim.dim_name,
                    sort_order=dim.sort_order,
                    options=[
                        {"option_name": o.option_name, "sort_order": o.sort_order, "price_delta": Decimal(str(o.price_delta or 0))}
                        for o in dim.options
                    ],
                )
            )
        if dims_to_rebuild:
            await _build_dimensions_from_request(db, new_goods.id, dims_to_rebuild)

        return _finalize_goods(await GoodsRepository.get(db, new_goods.id))

    # ---------- 删除 / 上架 / 下架 ----------
    @staticmethod
    async def toggle_status(db: AsyncSession, goods_id: int, target: str):
        if target not in VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, f"status 非法：{target}")
        obj = await GoodsRepository.update(db, goods_id, status=target)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"商品 {goods_id} 不存在")
        return obj  # with_spec=False，没有 dimensions/skus，不需要 trim

    @staticmethod
    async def soft_delete(db: AsyncSession, goods_id: int) -> None:
        if not await GoodsRepository.soft_delete(db, goods_id):
            raise BizException(ErrCode.NOT_FOUND, f"商品 {goods_id} 不存在")

    # ---------- 规格维度 upsert（商品保持不变，只调整规格） ----------
    @staticmethod
    async def upsert_dimensions(db: AsyncSession, goods_id: int, dims: list[SpecDimIn]):
        if not await GoodsRepository.get(db, goods_id, with_spec=False):
            raise BizException(ErrCode.NOT_FOUND, f"商品 {goods_id} 不存在")
        await _build_dimensions_from_request(db, goods_id, dims)
        return _finalize_goods(await GoodsRepository.get(db, goods_id))
