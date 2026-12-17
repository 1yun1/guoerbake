"""店铺配置（单行 upsert）+ 协议政策（四类固定 key）。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.shop_config import Agreement, ShopConfig


# ---------- ShopConfig（单行表，全局唯一） ----------

class ShopConfigRepository:
    @staticmethod
    async def get_single(db: AsyncSession) -> Optional[ShopConfig]:
        """只取 id 最小的一行（业务保证 id=1，其他行是历史残留）。"""
        stmt = (
            select(ShopConfig)
            .where(ShopConfig.is_deleted == False)  # noqa: E712
            .order_by(ShopConfig.id.asc())
            .limit(1)
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def upsert(db: AsyncSession, **kwargs) -> ShopConfig:
        obj = await ShopConfigRepository.get_single(db)
        if obj is None:
            obj = ShopConfig(**kwargs)
            db.add(obj)
        else:
            for k, v in kwargs.items():
                if v is not None:
                    setattr(obj, k, v)
        await db.flush()
        return obj


# ---------- Agreement ----------

class AgreementRepository:
    @staticmethod
    async def list_all(db: AsyncSession) -> list[Agreement]:
        stmt = (
            select(Agreement)
            .where(Agreement.is_deleted == False)  # noqa: E712
            .order_by(Agreement.id.asc())
        )
        return (await db.execute(stmt)).scalars().all()

    @staticmethod
    async def get_by_key(db: AsyncSession, key: str) -> Optional[Agreement]:
        stmt = select(Agreement).where(Agreement.agreement_key == key, Agreement.is_deleted == False)  # noqa: E712
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def upsert(db: AsyncSession, agreement_key: str, title: str, content_rich_text: str) -> Agreement:
        obj = await AgreementRepository.get_by_key(db, agreement_key)
        if obj is None:
            obj = Agreement(agreement_key=agreement_key, title=title, content_rich_text=content_rich_text, version=1)
            db.add(obj)
        else:
            obj.title = title
            obj.content_rich_text = content_rich_text
            obj.version += 1
        await db.flush()
        return obj
