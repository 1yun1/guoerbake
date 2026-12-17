"""高危敏感词管理接口（商家 / 管理员后台）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles
from app.core.response import BaseResponse, ok
from app.db.session import get_db
from app.schemas.sensitive_word import (
    SensitiveWordCreate,
    SensitiveWordOut,
    SensitiveWordToggleIn,
    SensitiveWordUpdate,
)
from app.services.sensitive_word import SensitiveWordService

router = APIRouter(tags=["敏感词管理"])


@router.get(
    "/sensitive-words",
    response_model=BaseResponse[list[SensitiveWordOut]],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="敏感词列表（支持关键词 / 分类 / 级别 / 启用状态筛选）",
)
async def list_sensitive_words(
    keyword: str | None = Query(None, description="关键词模糊搜索"),
    category: str | None = Query(None, description="allergen / spicy / urgency / complaint"),
    level: str | None = Query(None, description="high / medium / low"),
    enabled: bool | None = Query(None, description="启用状态"),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    data = await SensitiveWordService.list(
        db, keyword=keyword, category=category, level=level, enabled=enabled
    )
    return ok([SensitiveWordOut.model_validate(row) for row in data])


@router.post(
    "/sensitive-words",
    response_model=BaseResponse[SensitiveWordOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="新增敏感词",
)
async def create_sensitive_word(
    body: SensitiveWordCreate,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    obj = await SensitiveWordService.create(db, body)
    return ok(SensitiveWordOut.model_validate(obj))


@router.put(
    "/sensitive-words/{word_id}",
    response_model=BaseResponse[SensitiveWordOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="编辑敏感词",
)
async def update_sensitive_word(
    word_id: int,
    body: SensitiveWordUpdate,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    obj = await SensitiveWordService.update(db, word_id, body)
    return ok(SensitiveWordOut.model_validate(obj))


@router.delete(
    "/sensitive-words/{word_id}",
    response_model=BaseResponse[None],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="删除敏感词（逻辑删除）",
)
async def delete_sensitive_word(
    word_id: int,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    await SensitiveWordService.delete(db, word_id)
    return ok(None)


@router.put(
    "/sensitive-words/{word_id}/toggle",
    response_model=BaseResponse[SensitiveWordOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="启用 / 禁用敏感词",
)
async def toggle_sensitive_word(
    word_id: int,
    body: SensitiveWordToggleIn,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    obj = await SensitiveWordService.toggle(db, word_id, body.enabled)
    return ok(SensitiveWordOut.model_validate(obj))
