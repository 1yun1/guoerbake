"""
LangGraph 编排：把意图识别 / RAG QA / 售后判定 / 备注解析 / 转人工 串成一张 StateGraph。

State 结构：
  user_text       str        用户输入
  context         dict       订单状态 / 过敏留痕 / 已支付金额 等上下文
  intent          str        faq / aftersale / remark_parse / handoff / unknown
  confidence      float      意图置信度
  rag_answer      dict       RAG 结果（answer + references）
  aftersale       dict       售后判定结果
  remark_tags     dict       备注解析结果
  final_answer    str        给用户的最终回复
  handoff         bool       是否转人工

⚠️ MVP 版为了稳定，用"顺序链式 if/else"手写编排，而不是 LangGraph StateGraph API。
   原因：LangGraph 的 checkpointer / Node / Edge 学习成本高，且当前三套 Agent 没有复杂环回，
   手写编排更易维护、更易测试。后续如需多轮对话持久化或环回，再迁移到 StateGraph。
"""
from __future__ import annotations

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.aftersale_judge import judge_aftersale
from app.ai.agents.intent_router import classify_intent
from app.ai.agents.remark_parser import parse_remark


async def run_agent_workflow(
    *,
    user_text: str,
    db: AsyncSession | None = None,
    context: dict | None = None,
) -> dict:
    """
    三步编排：意图识别 → 分发到对应 Agent → 汇总结果。
    """
    state: dict = {
        "user_text": user_text,
        "context": context or {},
        "intent": "unknown",
        "confidence": 0.0,
        "rag_answer": None,
        "aftersale": None,
        "remark_tags": None,
        "final_answer": "",
        "handoff": False,
    }

    # Step 1: 意图识别
    try:
        intent_result = await classify_intent(user_text)
        state.update(intent_result)
    except Exception as e:
        logger.error(f"[Workflow] 意图识别失败：{e}")
        state["intent"] = "unknown"
        state["reason"] = f"意图识别异常：{e}"

    intent = state["intent"]

    # Step 2: 分发
    if intent == "faq":
        # FAQ 场景的 RAG 走已有 ChatService.chat，这里只填个占位说明，实际 RAG 由上层在 intent=faq 时调用
        state["final_answer"] = "已识别为店铺规则咨询，请走 RAG 链路回答。"

    elif intent == "aftersale":
        ctx = state["context"] or {}
        state["aftersale"] = await judge_aftersale(
            user_text=user_text,
            order_status=str(ctx.get("order_status", "unknown")),
            allergen_confirmed=bool(ctx.get("allergen_confirmed", False)),
            paid_amount=float(ctx.get("paid_amount", 0.0)),
            refund_policy=str(ctx.get("refund_policy", "")),
        )
        state["final_answer"] = state["aftersale"].get("suggestion", "")
        state["handoff"] = bool(state["aftersale"].get("need_human", False))

    elif intent == "remark_parse":
        sensitive_words = ctx.get("sensitive_words", []) if (ctx := state["context"]) else []
        state["remark_tags"] = await parse_remark(user_text, sensitive_words=sensitive_words)
        state["final_answer"] = state["remark_tags"].get("summary", "")

    elif intent == "handoff":
        state["handoff"] = True
        state["final_answer"] = "已为您转人工客服，请稍候。"

    else:  # unknown
        state["handoff"] = True
        state["final_answer"] = "抱歉我没太理解，是否需要转人工客服？"

    return state
