"""高危敏感词仓储：纯 CRUD，无业务规则。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai import SensitiveWord


class SensitiveWordRepository:
    @staticmethod
    async def list(
        db: AsyncSession,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        level: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> list[SensitiveWord]:
        stmt = select(SensitiveWord).where(SensitiveWord.is_deleted == False)  # noqa: E712
        if keyword:
            stmt = stmt.where(SensitiveWord.word.like(f"%{keyword}%"))
        if category:
            stmt = stmt.where(SensitiveWord.category == category)
        if level:
            stmt = stmt.where(SensitiveWord.level == level)
        if enabled is not None:
            stmt = stmt.where(SensitiveWord.enabled == enabled)
        stmt = stmt.order_by(SensitiveWord.id.desc())
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def get(db: AsyncSession, word_id: int) -> Optional[SensitiveWord]:
        obj = await db.get(SensitiveWord, word_id)
        if not obj or obj.is_deleted:
            return None
        return obj

    @staticmethod
    async def get_by_word(db: AsyncSession, word: str) -> Optional[SensitiveWord]:
        """按词查询（包含已软删记录，因为 word 有全局唯一索引）。"""
        stmt = select(SensitiveWord).where(SensitiveWord.word == word)
        return (await db.execute(stmt)).scalars().first()

    @staticmethod
    async def list_high_risk_words(db: AsyncSession, level: str = "high") -> list[str]:
        """启用中的高危敏感词（AI 客服命中即转人工）。"""
        stmt = select(SensitiveWord.word).where(
            SensitiveWord.is_deleted == False,  # noqa: E712
            SensitiveWord.enabled == True,  # noqa: E712
            SensitiveWord.level == level,
        )
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def create(db: AsyncSession, **kwargs) -> SensitiveWord:
        obj = SensitiveWord(**kwargs)
        db.add(obj)
        await db.flush()
        return obj

    @staticmethod
    async def soft_delete(db: AsyncSession, obj: SensitiveWord) -> None:
        obj.is_deleted = True
        await db.flush()
