"""
公共 schema：分页 / 通用响应辅助。
"""
from __future__ import annotations

from typing import TypeVar, Generic

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageQuery(BaseModel):
    """统一分页请求参数。"""
    page: int = Field(default=1, ge=1, description="第几页（1-based）")
    page_size: int = Field(default=20, ge=1, le=200, description="每页条数")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class PageResp(BaseModel, Generic[T]):
    """统一分页响应体。"""
    items: list[T]
    total: int
    page: int
    page_size: int


class IdResp(BaseModel):
    """仅返回 id。"""
    id: int
