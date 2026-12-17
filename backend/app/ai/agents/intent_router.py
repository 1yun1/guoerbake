"""
意图识别 Agent（LangGraph）。

输入：买家的一段自然语言文本
输出：
  intent  = faq(走 RAG) | aftersale(售后判定) | remark_parse(备注解析) | handoff(转人工) | unknown
  confidence = 0..1
  reason     = 简短解释

不做 RAG 检索，不直接写订单 —— 只做分类决策，决策结果交给上层编排。
"""
from __future__ import annotations

import json
from typing import Literal

from loguru import logger

from app.ai.agents.llm_client import llm_invoke


INTENT_SYSTEM_PROMPT = """你是果儿食光私房烘焙店的 AI 客服意图分类器。
根据用户输入，从下面 5 种意图中选择一个最合适的：
  - faq            : 店铺规则咨询（营业时间 / 配送费 / 起订量 / 预定提前期 / 可预订日期 / 配送范围）
  - aftersale      : 售后相关（退款 / 退货 / 重做 / 已交付不满意 / 配送慢投诉）
  - remark_parse   : 订单备注解析（忌口 / 过敏 / 造型 / 祝福语 / 加急时间）
  - handoff        : 明确要求人工客服、投诉升级、或超出 AI 知识范围
  - unknown        : 其他

只输出一个 JSON 对象，不要输出额外文字。格式：
{"intent": "faq|aftersale|remark_parse|handoff|unknown", "confidence": 0.0~1.0, "reason": "一句话解释"}"""


async def classify_intent(text: str) -> dict:
    """同步封装：返回 dict。"""
    raw = await llm_invoke(INTENT_SYSTEM_PROMPT, text, json_mode=True)
    try:
        data = json.loads(raw)
        intent = str(data.get("intent", "unknown"))
        allowed = {"faq", "aftersale", "remark_parse", "handoff", "unknown"}
        if intent not in allowed:
            intent = "unknown"
        confidence = float(data.get("confidence", 0.5))
        return {
            "intent": intent,
            "confidence": min(1.0, max(0.0, confidence)),
            "reason": data.get("reason", ""),
        }
    except Exception as e:
        logger.warning(f"[IntentRouter] JSON 解析失败：{e} raw={raw[:200]}")
        return {"intent": "unknown", "confidence": 0.0, "reason": f"解析失败：{e}"}
