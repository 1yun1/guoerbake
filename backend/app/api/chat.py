"""AI 客服接口（买家侧）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, get_optional_user
from app.core.response import BaseResponse, ok
from app.db.session import get_db
from app.schemas.chat import ChatMessageIn
from app.services.chat import ChatService

router = APIRouter(tags=["AI 客服 Chat"])


@router.post(
    "/ai/chat",
    response_model=BaseResponse,
    dependencies=[Depends(get_optional_user)],
    summary="AI 客服对话（RAG 检索 + LLM 问答）。匿名 / 登录用户均可调用。",
)
async def ai_chat(
    body: ChatMessageIn,
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser | None = Depends(get_optional_user),
) -> BaseResponse:
    svc = ChatService(db, user_id=current_user.payload.get("uid") if current_user else None)
    data = await svc.chat(session_id=body.session_id, message=body.message)
    return ok(data)


@router.get(
    "/ai/chat/history/{session_id}",
    response_model=BaseResponse,
    dependencies=[Depends(get_optional_user)],
    summary="会话历史（可匿名，session_id 由前端保存）",
)
async def chat_history(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = ChatService(db)
    data = await svc.list_history(session_id=session_id)
    return ok(data)
