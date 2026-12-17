"""分类 schemas。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class CategoryCreate(BaseModel):
    name: str
    icon_url: str | None = None
    sort_order: int = 0
    status: int = 1  # 0 隐藏 / 1 显示
    spec_template: list[dict[str, Any]] | None = None


class CategoryUpdate(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="ignore")
    name: str | None = None
    icon_url: str | None = None
    sort_order: int | None = None
    status: int | None = None
    spec_template: list[dict[str, Any]] | None = None


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    icon_url: str | None = None
    sort_order: int
    status: int
    spec_template: list[dict[str, Any]] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
