"""分类路由。区分：公开只读 vs 后台写（merchant/admin）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.core.config import settings
from app.core.deps import require_roles
from app.db.session import AsyncSession, get_db
from app.core.response import BaseResponse, ok
from app.schemas.category import CategoryCreate, CategoryOut, CategoryUpdate
from app.services.category import CategoryService

router = APIRouter(tags=["分类 Category"])


# --------------------- 公开 ---------------------

@router.get(
    "/public/categories",
    response_model=BaseResponse[list[CategoryOut]],
    summary="公开：可见分类列表（前端买家页下拉）",
)
async def public_list(db: AsyncSession = Depends(get_db)):
    return ok(await CategoryService.list_visible(db))


# --------------------- 后台 ---------------------

@router.get(
    "/categories",
    response_model=BaseResponse[list[CategoryOut]],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：全部分类列表（含隐藏）",
)
async def admin_list(db: AsyncSession = Depends(get_db)):
    return ok(await CategoryService.list_all(db))


@router.post(
    "/categories",
    response_model=BaseResponse[CategoryOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：新增分类",
)
async def create(body: CategoryCreate, db: AsyncSession = Depends(get_db)):
    return ok(await CategoryService.create(db, body))


@router.get(
    "/categories/{cat_id}",
    response_model=BaseResponse[CategoryOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：分类详情",
)
async def get(cat_id: int, db: AsyncSession = Depends(get_db)):
    return ok(await CategoryService.get(db, cat_id))


@router.put(
    "/categories/{cat_id}",
    response_model=BaseResponse[CategoryOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：更新分类",
)
async def update(cat_id: int, body: CategoryUpdate, db: AsyncSession = Depends(get_db)):
    return ok(await CategoryService.update(db, cat_id, body))


@router.delete(
    "/categories/{cat_id}",
    response_model=BaseResponse[None],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：软删除分类",
)
async def delete(cat_id: int, db: AsyncSession = Depends(get_db)):
    await CategoryService.delete(db, cat_id)
    return ok(None)
