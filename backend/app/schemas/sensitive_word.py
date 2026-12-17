"""高危敏感词 schemas。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SensitiveWordCreate(BaseModel):
    """新增敏感词。"""
    word: str = Field(..., min_length=1, max_length=32)
    category: str = Field(default="allergen", max_length=16)
    level: str = Field(default="medium", max_length=8)
    remark: str | None = Field(default=None, max_length=255)
    enabled: bool = True


class SensitiveWordUpdate(BaseModel):
    """编辑敏感词（字段均可选）。"""
    word: str | None = Field(default=None, min_length=1, max_length=32)
    category: str | None = Field(default=None, max_length=16)
    level: str | None = Field(default=None, max_length=8)
    remark: str | None = Field(default=None, max_length=255)
    enabled: bool | None = None


class SensitiveWordToggleIn(BaseModel):
    """启用 / 禁用。"""
    enabled: bool


class SensitiveWordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    word: str
    category: str
    level: str
    enabled: bool
    remark: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
