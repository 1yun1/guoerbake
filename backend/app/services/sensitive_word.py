"""高危敏感词 Service：后台维护词库（列表 / 新增 / 编辑 / 删除 / 启停）。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.repositories.sensitive_word import SensitiveWordRepository
from app.schemas.sensitive_word import SensitiveWordCreate, SensitiveWordUpdate


class SensitiveWordService:
    """词库维护服务。

    注意：word 上有全局唯一索引（含软删记录），因此新增时若命中已软删的同名记录，
    直接复用该行并恢复，避免唯一键冲突。
    """

    VALID_CATEGORIES = {"allergen", "spicy", "urgency", "complaint"}
    VALID_LEVELS = {"high", "medium", "low"}

    @staticmethod
    async def list(
        db: AsyncSession,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        level: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> list:
        return await SensitiveWordRepository.list(
            db, keyword=keyword, category=category, level=level, enabled=enabled
        )

    @staticmethod
    async def create(db: AsyncSession, body: SensitiveWordCreate):
        word = (body.word or "").strip()
        if not word:
            raise BizException(ErrCode.BAD_REQUEST, "关键词不能为空")
        SensitiveWordService._check_category(body.category)
        SensitiveWordService._check_level(body.level)

        existing = await SensitiveWordRepository.get_by_word(db, word)
        if existing:
            if not existing.is_deleted:
                raise BizException(ErrCode.BAD_REQUEST, f"敏感词「{word}」已存在")
            # 复用软删记录（唯一索引占用），恢复并覆盖配置
            existing.is_deleted = False
            existing.category = body.category
            existing.level = body.level
            existing.remark = body.remark
            existing.enabled = body.enabled
            await db.flush()
            return existing

        return await SensitiveWordRepository.create(
            db,
            word=word,
            category=body.category,
            level=body.level,
            remark=body.remark,
            enabled=body.enabled,
        )

    @staticmethod
    async def update(db: AsyncSession, word_id: int, body: SensitiveWordUpdate):
        obj = await SensitiveWordRepository.get(db, word_id)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"敏感词 {word_id} 不存在")

        data = body.model_dump(exclude_unset=True)

        if data.get("word") is not None:
            word = data["word"].strip()
            if not word:
                raise BizException(ErrCode.BAD_REQUEST, "关键词不能为空")
            if word != obj.word:
                dup = await SensitiveWordRepository.get_by_word(db, word)
                if dup and dup.id != obj.id:
                    raise BizException(ErrCode.BAD_REQUEST, f"敏感词「{word}」已存在")
            obj.word = word

        if data.get("category") is not None:
            SensitiveWordService._check_category(data["category"])
            obj.category = data["category"]

        if data.get("level") is not None:
            SensitiveWordService._check_level(data["level"])
            obj.level = data["level"]

        # remark 允许显式清空（传 null / 空串）
        if "remark" in data:
            obj.remark = data["remark"] or None

        if data.get("enabled") is not None:
            obj.enabled = data["enabled"]

        await db.flush()
        return obj

    @staticmethod
    async def delete(db: AsyncSession, word_id: int) -> None:
        obj = await SensitiveWordRepository.get(db, word_id)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"敏感词 {word_id} 不存在")
        await SensitiveWordRepository.soft_delete(db, obj)

    @staticmethod
    async def toggle(db: AsyncSession, word_id: int, enabled: bool):
        obj = await SensitiveWordRepository.get(db, word_id)
        if not obj:
            raise BizException(ErrCode.NOT_FOUND, f"敏感词 {word_id} 不存在")
        obj.enabled = enabled
        await db.flush()
        return obj

    # ---------- 校验 ----------

    @staticmethod
    def _check_category(category: str) -> None:
        if category not in SensitiveWordService.VALID_CATEGORIES:
            raise BizException(
                ErrCode.BAD_REQUEST,
                "category 只能是 allergen / spicy / urgency / complaint",
            )

    @staticmethod
    def _check_level(level: str) -> None:
        if level not in SensitiveWordService.VALID_LEVELS:
            raise BizException(ErrCode.BAD_REQUEST, "level 只能是 high / medium / low")
