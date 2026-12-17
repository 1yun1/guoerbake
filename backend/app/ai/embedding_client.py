"""Embedding 客户端。

- online：走第三方 HTTP API（默认 deepseek-embedding-v1，1024 维）
- local  ：本地 Transformer 模型（暂不实现，保留分支）

⚠️ 与 Milvus Lite 共享单 worker 限制：
   当前 Embedding 客户端本身无状态，多 worker 只是性能问题；
   但 Milvus Lite 与 Embedding 共用同一进程时，多 worker 仍触发文件锁冲突。
"""
from __future__ import annotations

import asyncio
from typing import Sequence

import httpx
from loguru import logger

from app.core.config import settings


class EmbeddingError(Exception):
    """Embedding 调用失败。"""


class OnlineEmbeddingClient:
    """online 模式：调用第三方 Embedding API（异步 + 批量切分）。"""

    def __init__(self) -> None:
        self.base_url = (settings.EMBEDDING_BASE_URL or settings.LLM_BASE_URL or "").rstrip("/")
        self.api_key = settings.EMBEDDING_API_KEY or settings.LLM_API_KEY
        self.model = settings.EMBEDDING_MODEL or settings.EMBED_MODEL
        self.dimensions = settings.EMBEDDING_DIMENSIONS
        self.timeout = httpx.Timeout(settings.LLM_TIMEOUT or 30.0)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """批量 embedding，自动按 EMBED_BATCH_SIZE 切分。"""
        if not texts:
            return []

        if not self.base_url or not self.api_key:
            raise EmbeddingError(
                "Embedding 配置缺失：请配置 EMBEDDING_BASE_URL / EMBEDDING_API_KEY"
            )

        batches = [
            list(texts[i : i + settings.EMBED_BATCH_SIZE])
            for i in range(0, len(texts), settings.EMBED_BATCH_SIZE)
        ]

        results: list[list[float]] = []
        for batch in batches:
            vecs = await self._embed_batch(batch)
            results.extend(vecs)

        return results

    async def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        url = f"{self.base_url}/embeddings"
        payload = {
            "model": self.model,
            "input": texts,
        }
        # 百炼 text-embedding-v3 通过 dimensions 指定输出维度，需与 Milvus 集合维度一致
        if self.dimensions:
            payload["dimensions"] = self.dimensions
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(url, json=payload, headers=headers)

            if resp.status_code != 200:
                raise EmbeddingError(
                    f"Embedding API 返回 {resp.status_code}: {resp.text[:200]}"
                )

            data = resp.json()
            # deepseek 返回 {"data":[{"embedding":[...], "index":0}, ...]}
            items = data.get("data", [])
            # 按 index 排序保证与 texts 顺序一致
            items_sorted = sorted(items, key=lambda x: x["index"])
            return [item["embedding"] for item in items_sorted]


class LocalEmbeddingClient:
    """local 模式（暂不实现，占位类）。"""

    def __init__(self) -> None:
        raise EmbeddingError(
            "EMBED_MODE=local 暂不支持，请设置 EMBED_MODE=online 使用 deepseek-embedding-v1"
        )

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError("EMBED_MODE=local 暂不支持")


# ---------- 工厂 ----------

_embedding_client = None


def get_embedding_client():
    global _embedding_client
    if _embedding_client is None:
        mode = settings.EMBED_MODE.lower()
        if mode == "online":
            _embedding_client = OnlineEmbeddingClient()
        elif mode == "local":
            _embedding_client = LocalEmbeddingClient()
        else:
            raise EmbeddingError(f"不支持的 EMBED_MODE: {mode}")
    return _embedding_client
