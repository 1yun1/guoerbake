"""AI 客服对话相关 schema。"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatMessageIn(BaseModel):
    """单轮对话输入。"""
    session_id: str | None = Field(default=None, description="已有会话 ID，留空则新建")
    message: str = Field(..., min_length=1, max_length=4000)
    # 可选：前端一次性传历史（session_id 已有就忽略）
    history: list[dict] | None = None


class ChatRefChunk(BaseModel):
    """一个召回的知识 chunk（溯源用）。"""
    doc_id: str
    chunk_index: int
    chunk_text: str
    similarity: float


class ChatOut(BaseModel):
    """对话输出。"""
    session_id: str
    answer: str
    references: list[ChatRefChunk] = Field(default_factory=list)
    handoff_requested: bool = False


# ---------- 会话 & 历史 ----------

class AiSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: str
    user_id: int | None = None
    title: str | None = None
    status: int
    last_message_at: datetime | None = None
    created_at: datetime


class AiMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    attachments: list = Field(default_factory=list)
    referenced_doc_ids: list = Field(default_factory=list)
    risk_tags: list = Field(default_factory=list)
    handoff_requested: bool = False
    created_at: datetime
