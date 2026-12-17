"""
售后判定 Agent（LangGraph）。

输入：
  - 用户描述（买家申诉）
  - 订单当前状态（completed / delivered / aftersale 等）
  - 是否过敏留痕
  - 已支付金额
  - 店铺退改规则（可选；如果 RAG 知识库能召回更好）

输出：
  - decision     = refund_full | refund_partial | remake | reject | handoff
  - reason       = 判定理由
  - suggestion   = 给商家的操作建议（含建议退款金额）
  - risk_tags    = 高危标签（过敏 / 投诉升级 / 媒体提及 等）

⚠️ 本 Agent **不**直接调退款接口，只给建议。商家或上层编排器根据 decision 决定下一步。
"""
from __future__ import annotations

import json
from typing import Literal

from loguru import logger

from app.ai.agents.llm_client import llm_invoke


AFTERSALE_SYSTEM_PROMPT = """你是果儿食光私房烘焙店的售后纠纷 AI 助理。
根据输入的订单状态、买家申诉、过敏留痕等信息，给出退款 / 重做 / 驳回 / 转人工的判定建议。

判定原则：
  1. 过敏相关（allergen_confirmed=true 或用户提到过敏）→ 优先全额退款 decision=refund_full，risk_tags 加 high
  2. 未付款 / 已取消的订单 → decision=reject，reason="订单状态不可售后"
  3. 配送慢（delivering 或 delivered 但用户催单）→ decision=refund_partial 或 handoff，风险等级 medium
  4. 实物不符 / 质量问题 → decision=remake 或 refund_partial，由商家最终决定
  5. 未制作的订单（pending_confirm / making）且买家明确要求退款 → decision=refund_full，不退货
  6. 已完成但无正当理由 → decision=reject，risk_tags 加 low

输出 JSON：
{
  "decision": "refund_full|refund_partial|remake|reject|handoff",
  "refund_amount": 0.00,
  "reason": "给商家看的判定理由",
  "suggestion": "给商家的操作建议",
  "risk_tags": [{"tag": "过敏", "level": "high", "note": "用户提到芒果过敏"}],
  "need_human": true
}"""


async def judge_aftersale(
    *,
    user_text: str,
    order_status: str,
    allergen_confirmed: bool = False,
    paid_amount: float = 0.0,
    refund_policy: str = "",
) -> dict:
    user_prompt = json.dumps({
        "user_complaint": user_text,
        "order_status": order_status,
        "allergen_confirmed": allergen_confirmed,
        "paid_amount": paid_amount,
        "refund_policy_hint": refund_policy or "未提供，按通用规则判定",
    }, ensure_ascii=False)

    raw = await llm_invoke(AFTERSALE_SYSTEM_PROMPT, user_prompt, json_mode=True)
    try:
        data = json.loads(raw)
        decision = str(data.get("decision", "handoff"))
        allowed = {"refund_full", "refund_partial", "remake", "reject", "handoff"}
        if decision not in allowed:
            decision = "handoff"
        return {
            "decision": decision,
            "refund_amount": float(data.get("refund_amount", paid_amount if decision == "refund_full" else 0.0)),
            "reason": data.get("reason", ""),
            "suggestion": data.get("suggestion", ""),
            "risk_tags": data.get("risk_tags", []),
            "need_human": bool(data.get("need_human", decision == "handoff")),
        }
    except Exception as e:
        logger.warning(f"[AfterSaleJudge] JSON 解析失败：{e} raw={raw[:200]}")
        return {
            "decision": "handoff",
            "refund_amount": 0.0,
            "reason": f"解析失败：{e}",
            "suggestion": "请人工审核",
            "risk_tags": [],
            "need_human": True,
        }
