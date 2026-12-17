"""
数据库基础层：
- engine / async SessionLocal
- DeclarativeBase（统一 metadata）
- AuditMixin（created_at / updated_at / is_deleted 逻辑删除）
- 金额字段常量 DECIMAL(10,2)
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import AsyncGenerator, Optional

from sqlalchemy import DECIMAL, Boolean, DateTime, MetaData, event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from fastapi import Request

from app.core.config import settings

# MySQL 默认 utf8mb4
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Base(DeclarativeBase):
    metadata = metadata


class AuditMixin:
    """统一审计 + 逻辑删除 mixin。新增业务表若需要审计字段继承它；否则直接继承 Base。

    ⚠️ 时间戳用 Python-side default 而不是 server_default/onupdate=func.now()：
       SQLAlchemy 在 flush 后会自动 refresh server_default/onupdate 字段以拿到 DB 端计算值，
       这在 Windows + asyncmy + greenlet 组合下容易因 greenlet context 丢失触发
       MissingGreenlet。改用 Python-side default 后 flush 后无需任何额外 SELECT refresh。
       DB 表本身保留了 DEFAULT/ON UPDATE CURRENT_TIMESTAMP 作为双保险。
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, nullable=False, comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, nullable=False, comment="更新时间"
    )
    # 逻辑删除：True 代表业务作废/已删除，不做物理删除
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, comment="逻辑删除标记"
    )


@event.listens_for(AuditMixin, "before_update", propagate=True)
def _audit_set_updated_at(mapper, connection, target) -> None:
    """所有继承 AuditMixin 的 model 每次 UPDATE 前自动刷新 updated_at。

    注意：这里用 Python-side default + before_update 事件双保险，
    彻底绕开 SQLAlchemy flush 后自动 refresh server_default/onupdate 的行为
    （该行为在 Windows + asyncmy + greenlet 下会触发 MissingGreenlet）。
    """
    target.updated_at = datetime.now()


def money_column(
    nullable: bool = False,
    default: Optional[Decimal] = None,
    comment: str = "金额（元）",
):
    """金额字段统一工厂：DECIMAL(10,2)，禁止 float。

    :param comment: 列注释，默认 "金额（元）"。
    """
    return mapped_column(
        DECIMAL(10, 2),
        nullable=nullable,
        default=default,
        comment=comment,
    )


# ---------- engine / session ----------

_engine: Optional[AsyncEngine] = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.DATABASE_URL,
            echo=settings.DEBUG,
            future=True,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
        )
    return _engine


AsyncSessionLocal = async_sessionmaker(
    bind=None,  # create 时再绑定 engine
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


def _session_factory() -> async_sessionmaker:
    """APScheduler 任务 / CLI 脚本等非 FastAPI 上下文调用时，
    走这个函数延迟创建 session（engine 已由 lifespan 或显式 get_engine() 初始化）。"""
    return async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


async def get_db(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """FastAPI Depends 注入用，每次请求一个独立 session，异常时回滚。

    ⚠️ 提交时机：yield 依赖的清理在响应发送之后才执行（FastAPI ≥0.106），
    为避免「保存成功后立即读取却读不到」，session 挂到 request.state，
    由 main.py 的中间件在响应发送前统一提交/回滚。
    """
    async with AsyncSessionLocal(bind=get_engine()) as session:
        request.state.db = session
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def close_db() -> None:
    """应用关闭时释放连接池。

    ⚠️ Windows + asyncmy 已知问题：dispose 时 `AttributeError: 'NoneType' object has no attribute 'send'`
       是 asyncmy + proactor_event_loop 组合在 socket 已关闭后的噪音，不影响功能。
       Linux + selector loop 正常，这里只做静默兜底。
    """
    global _engine
    if _engine is not None:
        try:
            await _engine.dispose()
        except Exception as e:
            import platform
            if platform.system() == "Windows" and "send" in str(e):
                # Windows asyncmy 关闭阶段噪音，吞掉
                return
            raise
        _engine = None
