"""user 仓储。openid 唯一查询 + id 查询 + 白名单 update。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


class UserRepository:
    @staticmethod
    async def get_by_id(db: AsyncSession, user_id: int) -> Optional[User]:
        return await db.get(User, user_id)

    @staticmethod
    async def get_by_openid(db: AsyncSession, openid: str) -> Optional[User]:
        stmt = select(User).where(User.openid == openid, User.is_deleted == False)  # noqa: E712
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_by_username(db: AsyncSession, username: str) -> Optional[User]:
        """按 PC 后台登录用户名查询（admin 角色专用）。"""
        stmt = select(User).where(User.username == username, User.is_deleted == False)  # noqa: E712
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> User:
        obj = User(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def update(db: AsyncSession, user_id: int, **kwargs) -> Optional[User]:
        obj = await UserRepository.get_by_id(db, user_id)
        if not obj:
            return None
        for k, v in kwargs.items():
            setattr(obj, k, v)
        await db.flush()
        return obj

    @staticmethod
    async def page(
        db: AsyncSession,
        *,
        page: int,
        page_size: int,
        role: str | None = None,
        only_whitelisted: bool = False,
    ) -> tuple[list[User], int]:
        from sqlalchemy import func
        where = [User.is_deleted == False]  # noqa: E712
        if role:
            where.append(User.role == role)
        if only_whitelisted:
            where.append(User.is_merchant_whitelisted == True)  # noqa: E712

        count = (await db.execute(select(func.count()).select_from(User).where(*where))).scalar_one()
        stmt = (
            select(User)
            .where(*where)
            .order_by(User.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = (await db.execute(stmt)).scalars().all()
        return items, count
