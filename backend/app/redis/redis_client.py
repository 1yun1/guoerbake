"""Redis 异步客户端封装：统一连接管理 + key 前缀 + 常用命令别名。"""
from __future__ import annotations

import pickle
from typing import Any, Optional

import redis.asyncio as redis
from redis.asyncio.client import Redis

from app.core.config import settings


_redis_client: Optional[Redis] = None


def get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            encoding="utf-8",
        )
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.close()
        _redis_client = None


def _k(key: str) -> str:
    """自动拼接统一前缀。"""
    return f"{settings.REDIS_KEY_PREFIX}{key}"


class RedisService:
    """业务层封装，所有方法自动带 key 前缀。"""

    def __init__(self) -> None:
        self.client: Redis = get_redis()

    # ---------- 通用 ----------
    async def get(self, key: str) -> Optional[str]:
        return await self.client.get(_k(key))

    async def set(self, key: str, value: Any, ex: Optional[int] = None) -> None:
        await self.client.set(_k(key), value, ex=ex)

    async def delete(self, key: str) -> None:
        await self.client.delete(_k(key))

    async def exists(self, key: str) -> bool:
        return bool(await self.client.exists(_k(key)))

    async def incr(self, key: str) -> int:
        return int(await self.client.incr(_k(key)))

    async def expire(self, key: str, seconds: int) -> None:
        await self.client.expire(_k(key), seconds)

    # ---------- SETNX 幂等锁 ----------
    async def acquire_lock(self, key: str, value: str = "1", ex: int = 60) -> bool:
        """SETNX 获取锁，返回 True 表示抢锁成功。"""
        return bool(await self.client.set(_k(f"lock:{key}"), value, nx=True, ex=ex))

    async def release_lock(self, key: str, value: str = "1") -> None:
        """释放锁。value 必须与 acquire 时一致，避免误删别人的锁。"""
        lua = """
        if redis.call("get", KEYS[1]) == ARGV[1] then
            return redis.call("del", KEYS[1])
        else
            return 0
        end
        """
        await self.client.eval(lua, 1, _k(f"lock:{key}"), value)

    # ---------- 订单超时 ZSet ----------
    async def zadd(self, key: str, score: float, member: str) -> None:
        await self.client.zadd(_k(key), {member: score})

    async def zrangebyscore(self, key: str, min_score: float, max_score: float) -> list:
        return await self.client.zrangebyscore(_k(key), min_score, max_score)

    # ---------- 复杂对象（pickle） ----------
    async def get_pickle(self, key: str) -> Any:
        raw = await self.client.get(_k(key))
        return pickle.loads(raw) if raw else None

    async def set_pickle(self, key: str, value: Any, ex: Optional[int] = None) -> None:
        await self.client.set(_k(key), pickle.dumps(value), ex=ex)
