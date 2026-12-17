"""loguru 统一日志配置：stdout + 文件轮转，按 settings.LOG_DIR 输出。"""
from __future__ import annotations

import os
import sys

from loguru import logger

from app.core.config import settings


def setup_logger() -> None:
    # 先清掉 loguru 默认 handler，再自己加
    logger.remove()

    os.makedirs(settings.LOG_DIR, exist_ok=True)

    fmt = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level:<7}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
        "<level>{message}</level>"
    )

    logger.add(sys.stdout, level=settings.LOG_LEVEL, format=fmt, colorize=True)

    # 业务日志轮转：单文件 20MB，保留 30 天，压缩为 gz
    logger.add(
        os.path.join(settings.LOG_DIR, "app_{time:YYYY-MM-DD}.log"),
        level=settings.LOG_LEVEL,
        rotation="20 MB",
        retention="30 days",
        compression="gz",
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<7} | {name}:{function}:{line} | {message}",
        enqueue=True,  # 多进程安全
    )

    # 错误级别独立落盘，便于告警
    logger.add(
        os.path.join(settings.LOG_DIR, "error.log"),
        level="ERROR",
        rotation="10 MB",
        retention="30 days",
        encoding="utf-8",
        filter=lambda record: record["level"].no >= 40,
        enqueue=True,
    )
