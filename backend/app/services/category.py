"""分类 Service：后台 CRUD + 公开只读列表。"""
from __future__ import annotations

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.db.session import get_db
from app.repositories.category import CategoryRepository
from app.schemas.category import CategoryCreate, CategoryUpdate


class CategoryService:
    VALID_STATUS = {0, 1}

    @staticmethod
    async def list_visible(db: AsyncSession) -> list:
        return await CategoryRepository.get_all(db, only_visible=True)

    @staticmethod
    async def list_all(db: AsyncSession) -> list:
        return await CategoryRepository.get_all(db, only_visible=False)

    @staticmethod
    async def get(db: AsyncSession, cat_id: int):
        obj = await CategoryRepository.get(db, cat_id)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"分类 {cat_id} 不存在")
        return obj

    @staticmethod
    async def create(db: AsyncSession, body: CategoryCreate):
        if body.status not in CategoryService.VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, "status 只能是 0/1")
        return await CategoryRepository.create(db, **body.model_dump())

    @staticmethod
    async def update(db: AsyncSession, cat_id: int, body: CategoryUpdate):
        await CategoryService.get(db, cat_id)  # 先存在性校验
        data = body.model_dump(exclude_unset=True)
        if "status" in data and data["status"] not in CategoryService.VALID_STATUS:
            raise BizException(ErrCode.BAD_REQUEST, "status 只能是 0/1")
        return await CategoryRepository.update(db, cat_id, **data)

    @staticmethod
    async def delete(db: AsyncSession, cat_id: int) -> None:
        if not await CategoryRepository.soft_delete(db, cat_id):
            raise BizException(ErrCode.NOT_FOUND, f"分类 {cat_id} 不存在")
