"""商品路由。公开列表 / 后台 CRUD + 克隆 + 规格维护。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from app.core.deps import require_roles
from app.db.session import AsyncSession, get_db
from app.core.response import BaseResponse, ok
from app.schemas.common import PageResp
from app.schemas.goods import (
    GoodsBriefOut,
    GoodsCreate,
    GoodsOut,
    GoodsUpdate,
    SpecDimIn,
)
from app.services.goods import GoodsService

router = APIRouter(tags=["商品 Goods"])


# --------------------- 公开（买家小程序） ---------------------

@router.get(
    "/public/goods",
    response_model=BaseResponse[list[GoodsBriefOut]],
    summary="公开：上架商品列表",
)
async def public_list(db: AsyncSession = Depends(get_db)):
    """返回字段精简版（无 dimensions / skus），规格由详情接口取。"""
    full = await GoodsService.list_public(db)
    # GoodsBriefOut 只取公共字段
    brief = [
        GoodsBriefOut.model_validate(
            {k: getattr(g, k) for k in GoodsBriefOut.model_fields.keys()}
        )
        for g in full
    ]
    return ok(brief)


@router.get(
    "/public/goods/{goods_id}",
    response_model=BaseResponse[GoodsOut],
    summary="公开：商品详情（含完整规格）",
)
async def public_detail(goods_id: int, db: AsyncSession = Depends(get_db)):
    return ok(await GoodsService.get(db, goods_id))


# --------------------- 后台 ---------------------

@router.get(
    "/goods",
    response_model=BaseResponse[PageResp[GoodsBriefOut]],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：商品分页列表",
)
async def page(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=1000),  # combo form 拉全量商品需要 500+
    status: Optional[str] = Query(default=None, description="draft / on_shelf / off_shelf"),
    category_id: Optional[int] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    # 兼容：前端历史版本传过的参数，已弃用但不报错
    image_size: Optional[int] = Query(default=None, include_in_schema=False),
    db: AsyncSession = Depends(get_db),
):
    items, total = await GoodsService.page(
        db, page=page, page_size=page_size,
        status=status, category_id=category_id, keyword=keyword,
    )
    brief = [
        GoodsBriefOut.model_validate(
            {k: getattr(g, k) for k in GoodsBriefOut.model_fields.keys()}
        )
        for g in items
    ]
    return ok(PageResp(items=brief, total=total, page=page, page_size=page_size))


@router.post(
    "/goods",
    response_model=BaseResponse[GoodsOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：新增商品（含规格 dimensions 数组）",
)
async def create(body: GoodsCreate, db: AsyncSession = Depends(get_db)):
    return ok(await GoodsService.create(db, body))


@router.get(
    "/goods/{goods_id}",
    response_model=BaseResponse[GoodsOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：商品详情",
)
async def get(goods_id: int, db: AsyncSession = Depends(get_db)):
    return ok(await GoodsService.get(db, goods_id))


@router.put(
    "/goods/{goods_id}",
    response_model=BaseResponse[GoodsOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：更新商品基本字段（规格变更走下一个接口）",
)
async def update(goods_id: int, body: GoodsUpdate, db: AsyncSession = Depends(get_db)):
    return ok(await GoodsService.update(db, goods_id, body))


@router.put(
    "/goods/{goods_id}/status",
    response_model=BaseResponse[GoodsOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：上架 / 下架 / 草稿切换",
)
async def toggle_status(
    goods_id: int,
    target: str = Query(..., description="on_shelf / off_shelf / draft"),
    db: AsyncSession = Depends(get_db),
):
    return ok(await GoodsService.toggle_status(db, goods_id, target))


@router.delete(
    "/goods/{goods_id}",
    response_model=BaseResponse[None],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：软删除商品",
)
async def delete(goods_id: int, db: AsyncSession = Depends(get_db)):
    await GoodsService.soft_delete(db, goods_id)
    return ok(None)


@router.post(
    "/goods/{goods_id}/clone",
    response_model=BaseResponse[GoodsOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：一键克隆商品（主表 + 规格 + SKU 全拷，归为草稿）",
)
async def clone(goods_id: int, db: AsyncSession = Depends(get_db)):
    return ok(await GoodsService.clone(db, goods_id))


@router.put(
    "/goods/{goods_id}/dimensions",
    response_model=BaseResponse[GoodsOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：重写商品规格维度（全量替换，自动重算 SKU 笛卡尔积）",
)
async def upsert_dimensions(
    goods_id: int,
    body: list[SpecDimIn],
    db: AsyncSession = Depends(get_db),
):
    return ok(await GoodsService.upsert_dimensions(db, goods_id, body))
