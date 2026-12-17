"""FastAPI 应用入口。启动流程：logging → lifespan DB/Redis/Milvus 初始化 → 注册异常处理器 → 挂业务路由。

⚠️ Milvus Lite 生产约束（务必遵守）：
  1. 必须单 worker 运行：`uvicorn --workers 1` / gunicorn 单 worker。
     多进程并发写同一 .db 文件会触发 PermissionError / 文件锁冲突。
  2. Lite 模式适合 ≤50 文档的知识库 + ≤20MB 向量数据，超过这个量线上部署改：
     MILVUS_MODE=standalone  +  Docker Milvus Standalone（官方镜像）
  3. Lite 数据文件：backend/data/milvus.db，备份时整体拷贝该文件即可。
  4. Windows proactor loop 下 dispose 有噪音，已在 db/session.py 做吞异常兜底。

⚠️ LangChain PendingDeprecationWarning：已在下方 monkey-patch Reviver.__init__ 消除，
   不要在代码里再 `warnings.filterwarnings('ignore', ...)`，会被 langchain 内部
   注册的 ('default', LangChainDeprecationWarning) 压栈覆盖。

⚠️ 会话持久化目录：backend/data/ai_sessions/*.json，随服务自动创建和读写，
   无需额外部署。清空会话时直接删除该目录下对应文件即可。
"""
from __future__ import annotations

import warnings
from contextlib import asynccontextmanager

# 🛠️ langchain-core Reviver.__init__ 在 `allowed_objects=None` 时调 warn_deprecated，
#    而 Reviver() 在 jsonplus 模块加载时就实例化（LC_REVIVER = Reviver()），
#    且 langchain 内部还注册了 ('default', LangChainDeprecationWarning) 压在
#    warnings.filterwarnings('ignore', ...) 上面，导致入口层 filterwarnings 无效。
#    治本方案：patch Reviver.__init__，把 None 替换成 "core"，彻底绕过 warn。
from langchain_core.load.load import Reviver as _Reviver  # noqa: E402
_Reviver_orig_init = _Reviver.__init__  # noqa: E402

def _reviver_init_patched(self, allowed_objects=None, *args, **kwargs):  # noqa: E402
    if allowed_objects is None:
        allowed_objects = "core"
    return _Reviver_orig_init(self, allowed_objects=allowed_objects, *args, **kwargs)

_Reviver.__init__ = _reviver_init_patched  # noqa: E402

from fastapi import FastAPI, Request

from app.api import (
    agent_aftersale_router,
    agent_router,
    aftersale_router,
    auth_router,
    category_router,
    chat_router,
    combo_router,
    coupon_router,
    cos_router,
    export_router,
    goods_router,
    kb_router,
    order_router,
    payment_router,
    raw_material_router,
    refund_router,
    sensitive_word_router,
    shop_config_router,
    statistics_router,
    user_router,
)
from app.core.config import settings
from app.core.exceptions import install_exception_handlers
from app.core.logging import setup_logger
from app.core.response import BaseResponse, ok
from app.db.session import close_db, get_engine
from app.redis.redis_client import close_redis


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logger()
    from loguru import logger
    logger.info(f"[lifespan] {settings.APP_NAME} starting, env={settings.APP_ENV}")

    # DB + Redis
    get_engine()
    from app.redis.redis_client import get_redis
    get_redis()

    # Milvus（Lite 单 worker 启动时确保 Collection 存在）
    try:
        from app.ai.milvus_client import get_milvus_client
        col_name = get_milvus_client().get_or_create_collection()
        logger.info(f"[lifespan] Milvus connected, collection={col_name}, mode={settings.MILVUS_MODE}")
    except Exception as e:
        # Milvus 不阻塞业务主链路，只打 warn
        logger.warning(f"[lifespan] Milvus 初始化失败，AI 相关接口不可用：{e}")

    # 定时任务（APScheduler）
    from app.tasks.order_timeout import shutdown_scheduler, start_scheduler
    await start_scheduler()

    try:
        yield
    finally:
        await shutdown_scheduler()
        # Milvus 先关再 close_db —— Lite 释放 LOCK 是同步非阻塞，先关避免 SQLite 和 MySQL 同时关
        try:
            from app.ai.milvus_client import close_milvus
            close_milvus()
        except Exception as e:
            logger.debug(f"[lifespan] Milvus shutdown 异常（可忽略）：{e}")
        await close_db()
        await close_redis()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    install_exception_handlers(app)

    @app.middleware("http")
    async def _commit_tx_before_response(request: Request, call_next):
        """在响应发送前提交事务，避免「保存成功后立即读取」读到旧数据。

        FastAPI ≥0.106 中 yield 依赖的清理在响应发送后才执行，导致写请求的 commit
        晚于客户端下一次读取；这里把 commit/rollback 提前到响应发出之前。
        """
        response = await call_next(request)
        session = getattr(request.state, "db", None)
        if session is None:
            return response

        failed = bool(getattr(request.state, "tx_failed", False)) or response.status_code >= 400
        try:
            if failed:
                await session.rollback()
            else:
                await session.commit()
        except Exception:
            await session.rollback()
            raise
        return response

    @app.get("/health", response_model=BaseResponse[str], tags=["health"])
    async def health() -> BaseResponse[str]:
        return ok("healthy")

    # ---------- 业务路由（统一挂在 /api/v1 前缀下） ----------
    app.include_router(auth_router, prefix=settings.API_V1_PREFIX)
    app.include_router(cos_router, prefix=settings.API_V1_PREFIX)
    app.include_router(category_router, prefix=settings.API_V1_PREFIX)
    app.include_router(goods_router, prefix=settings.API_V1_PREFIX)
    app.include_router(combo_router, prefix=settings.API_V1_PREFIX)
    app.include_router(coupon_router, prefix=settings.API_V1_PREFIX)
    app.include_router(order_router, prefix=settings.API_V1_PREFIX)
    app.include_router(agent_router, prefix=settings.API_V1_PREFIX)
    app.include_router(agent_aftersale_router, prefix=settings.API_V1_PREFIX)
    app.include_router(aftersale_router, prefix=settings.API_V1_PREFIX)
    app.include_router(payment_router, prefix=settings.API_V1_PREFIX)
    app.include_router(refund_router, prefix=settings.API_V1_PREFIX)
    app.include_router(shop_config_router, prefix=settings.API_V1_PREFIX)
    app.include_router(user_router, prefix=settings.API_V1_PREFIX)
    app.include_router(statistics_router, prefix=settings.API_V1_PREFIX)
    app.include_router(raw_material_router, prefix=settings.API_V1_PREFIX)
    app.include_router(sensitive_word_router, prefix=settings.API_V1_PREFIX)
    app.include_router(export_router, prefix=settings.API_V1_PREFIX)
    # AI 模块
    app.include_router(kb_router, prefix=settings.API_V1_PREFIX)
    app.include_router(chat_router, prefix=settings.API_V1_PREFIX)

    return app


app = create_app()
