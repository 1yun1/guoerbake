"""知识库（文档上传 / 管理）相关 schema。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# ---------- 手动粘贴 ----------

class ManualDocCreate(BaseModel):
    """手动粘贴方式创建知识库文档。"""
    title: str = Field(..., min_length=1, max_length=128)
    content: str = Field(..., min_length=1, max_length=100_000)  # 10 万字封顶


# ---------- 文档元信息输出 ----------

class AiDocOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    doc_id: str
    title: str
    source: str            # upload / manual / system
    doc_type: str          # docx / md / txt / pdf / manual
    source_path: str | None = None
    vector_status: str     # pending / parsing / indexed / failed
    error_msg: str | None = None
    chunk_count: int = 0
    enabled: bool = True
    created_at: datetime
    updated_at: datetime


# ---------- 启用 / 禁用 ----------

class AiDocToggleIn(BaseModel):
    enabled: bool


# ---------- 向量切片（后台查看） ----------

class AiDocChunkOut(BaseModel):
    """Milvus 中的单个切片。"""
    chunk_index: int
    chunk_text: str


class AiDocChunkPageOut(BaseModel):
    items: list[AiDocChunkOut]
    total: int
    page: int
    page_size: int


# ---------- 重跑向量化 ----------

class AiDocReindexOut(BaseModel):
    doc_row_id: int
    chunk_count: int
    vector_status: str
