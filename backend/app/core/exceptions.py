"""
统一业务异常 + 全局异常处理器。
业务接口禁止直接抛出 HTTPException，请抛 BizException，由全局 handler 统一转成 {code, msg, data}。
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic import ValidationError


class BizException(Exception):
    """业务层异常，不代表系统崩溃，400 级别返回给前端。"""

    def __init__(self, code: int, msg: str, data=None, http_status: int = 200) -> None:
        self.code = code
        self.msg = msg
        self.data = data
        self.http_status = http_status
        super().__init__(msg)


# 常用业务错误码（预留，业务模块继续扩展）
class ErrCode:
    OK = 0
    BAD_REQUEST = 40001
    UNAUTHORIZED = 40101
    FORBIDDEN = 40301
    NOT_FOUND = 40401
    INTERNAL = 50001


def install_exception_handlers(app: FastAPI) -> None:
    """把三个 handler 挂到 app 上。"""

    @app.exception_handler(BizException)
    async def _biz_handler(request: Request, exc: BizException) -> JSONResponse:
        request.state.tx_failed = True
        return JSONResponse(
            status_code=exc.http_status,
            content={"code": exc.code, "msg": exc.msg, "data": exc.data},
        )

    @app.exception_handler(HTTPException)
    async def _http_handler(request: Request, exc: HTTPException) -> JSONResponse:
        request.state.tx_failed = True
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.status_code, "msg": str(exc.detail), "data": None},
        )

    @app.exception_handler(ValidationError)
    async def _validate_handler(request: Request, exc: ValidationError) -> JSONResponse:
        # Pydantic 参数校验失败
        request.state.tx_failed = True
        return JSONResponse(
            status_code=422,
            content={"code": 42200, "msg": "参数校验失败", "data": exc.errors()},
        )

    @app.exception_handler(Exception)
    async def _unexpected_handler(request: Request, exc: Exception) -> JSONResponse:
        request.state.tx_failed = True
        logger.exception("未捕获异常", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={"code": ErrCode.INTERNAL, "msg": "系统繁忙，请稍后重试", "data": None},
        )
