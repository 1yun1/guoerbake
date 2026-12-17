"""
LLM 调用封装（deepseek-chat）。

为 LangGraph 节点提供统一的 invoke 入口；不做流式（MVP），不返回 token 用量。
"""
from __future__ import annotations

from typing import Any

import httpx
from loguru import logger

from app.core.config import settings


async def llm_invoke(system_prompt: str, user_prompt: str, *, json_mode: bool = False) -> str:
    """
    调 deepseek-chat（或 settings.LLM_MODEL 指定的 chat model）。
    返回纯文本；JSON 解析由调用方负责。
    """
    if not settings.LLM_API_KEY or not settings.LLM_BASE_URL:
        logger.warning("[LLM] LLM_API_KEY / LLM_BASE_URL 未配置，返回占位响应")
        return "LLM 未配置，请先在 .env 中填写 LLM_API_KEY 和 LLM_BASE_URL"

    url = settings.LLM_BASE_URL.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": settings.LLM_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {settings.LLM_API_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(url, json=payload, headers=headers)
        data = resp.json()
        if resp.status_code != 200:
            logger.error(f"[LLM] 调用失败 status={resp.status_code} body={data}")
            raise RuntimeError(f"LLM 调用失败：{data.get('error', {}).get('message', resp.text)}")
        return data["choices"][0]["message"]["content"].strip()
