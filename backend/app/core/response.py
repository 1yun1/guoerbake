"""
统一返回体：{code, msg, data}。
业务接口优先用 OK / success 装饰或直接返回 BaseResponse.model_dump()，禁止裸 dict 裸对象。
"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class BaseResponse(BaseModel, Generic[T]):
    code: int = Field(0, description="业务码：0 表示成功，非 0 表示业务错误")
    msg: str = Field("ok", description="提示信息")
    data: T | None = Field(default=None, description="业务数据体")


def ok(data: Any = None, msg: str = "ok") -> BaseResponse:
    return BaseResponse(code=0, msg=msg, data=data)


def fail(code: int, msg: str, data: Any = None) -> BaseResponse:
    return BaseResponse(code=code, msg=msg, data=data)
