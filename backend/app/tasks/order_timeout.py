"""
定时任务模块。

⚠️ 单 worker 限制：APScheduler 只在单 worker 场景跑，多 worker 会重复扫单。
   如果未来改成多 worker 部署，要么切换 standalone Milvus + Redis Stream 锁，
   要么只在一个专门的 worker 里启动 scheduler。

当前只实现：
  超时未支付订单自动关闭（pending_pay + created_at <= now - timeout → cancelled）
  超时时长从 shop_config.order_timeout_seconds 读取（默认 15 分钟）
"""
from __future__ import annotations

from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from loguru import logger
from sqlalchemy import select, update

from app.db.session import _session_factory
from app.models.order import Order
from app.models.shop_config import ShopConfig


# ---------- 超时关闭任务 ----------

async def _close_expired_pending_pay() -> None:
    """扫描并关闭超时未支付订单。

    Job 自己创建 sessionmaker（延迟绑定 engine，不依赖 FastAPI Depends）。
    每 1 分钟跑一次；shop_config.order_timeout_seconds 控制具体超时阈值。
    """
    try:
        factory = _session_factory()
        async with factory() as db:
            # 1) 取超时阈值（单行 upsert）
            cfg = (await db.execute(select(ShopConfig))).scalar_one_or_none()
            timeout = cfg.order_timeout_seconds if cfg else 15 * 60  # 默认 15 分钟

            cutoff = datetime.now() - timedelta(seconds=timeout)

            # 2) 扫描 pending_pay 且已超时的订单
            stmt = (
                select(Order)
                .where(
                    Order.status == "pending_pay",
                    Order.created_at <= cutoff,
                    Order.is_void == False,  # noqa: E712 SQLAlchemy 避免使用 == False
                )
            )
            rows = (await db.execute(stmt)).scalars().all()
            if not rows:
                return

            # 3) 批量更新状态 + cancel_reason + cancelled_at
            ids = [o.id for o in rows]
            update_stmt = (
                update(Order)
                .where(Order.id.in_(ids))
                .values(
                    status="cancelled",
                    cancel_reason=f"系统自动关闭：未支付超时（阈值 {timeout}s）",
                    cancelled_at=datetime.now(),
                )
            )
            await db.execute(update_stmt)
            await db.commit()

            logger.warning(
                f"[Task] 自动关闭 pending_pay 超时订单 {len(rows)} 笔"
                f"（超时阈值 {timeout}s，cutoff={cutoff.strftime('%Y-%m-%d %H:%M:%S')}）"
            )
            for o in rows:
                logger.info(f"[Task] 已关闭 order_no={o.order_no} buyer_id={o.buyer_id}")
    except Exception as e:
        # 定时任务里任何异常都只打日志，不向上抛（APScheduler 自己捕获）
        logger.error(f"[Task] close_expired_pending_pay 执行异常：{e}")


# ---------- Scheduler 启动 ----------

_scheduler: AsyncIOScheduler | None = None


async def start_scheduler() -> None:
    """FastAPI lifespan 启动时调用，注册 Job 并启动。"""
    global _scheduler
    if _scheduler is not None:
        return

    _scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")
    # 每分钟扫一次；超时阈值由 shop_config.order_timeout_seconds 决定
    _scheduler.add_job(
        _close_expired_pending_pay,
        trigger=IntervalTrigger(minutes=1),
        id="close_expired_pending_pay",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
    )
    _scheduler.start()
    logger.info("[Task] APScheduler 启动，已注册 Job：close_expired_pending_pay（每 1 分钟）")


async def shutdown_scheduler() -> None:
    """FastAPI lifespan 退出时调用，优雅关闭。"""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("[Task] APScheduler 已关闭")
