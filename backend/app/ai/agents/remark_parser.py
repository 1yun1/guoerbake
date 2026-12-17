"""
订单备注解析 Agent（LangGraph）。

输入：买家提交订单时的自然语言备注 / 祝福语 / 留言
输出：
  - tags       = [{"tag": "芒果过敏", "category": "allergen", "level": "high"}]
  - summary    = 结构化简要描述
  - risk_flags = 包含 high 过敏词时为 true

解析维度（对应订单 ai_tags 字段）：
  category 取值：allergen 过敏 / diet 忌口 / shape 造型 / blessing 祝福 / time 加急 / other 其他
  level   取值：high(必须拦截) / medium(需注意) / low(可忽略)

输出 JSON 示例：
{
  "tags": [
    {"tag": "芒果", "category": "allergen", "level": "high", "note": "明确写了芒果过敏"},
    {"tag": "半糖", "category": "diet", "level": "medium", "note": ""},
    {"tag": "小熊造型", "category": "shape", "level": "low", "note": ""}
  ],
  "summary": "客户芒果过敏，要求半糖，小熊造型",
  "risk_flags": true
}
"""
from __future__ import annotations

import json

from loguru import logger

from app.ai.agents.llm_client import llm_invoke


REMARK_PARSE_SYSTEM_PROMPT = """你是果儿食光私房烘焙店的订单备注解析器。
输入是买家在订单里的留言（可能混合了过敏提醒、忌口、造型要求、祝福语、加急时间）。
请把它拆成结构化标签：
  category 取值：allergen 过敏 / diet 忌口 / shape 造型 / blessing 祝福 / time 加急 / other
  level   取值：high(过敏、必须拦截) / medium(需商家留意) / low(普通备注)

如果备注里出现明确的过敏原词（芒果 / 坚果 / 花生 / 蛋奶 / 鱼 / 海鲜 / 乳糖 / 麸质），
必须打上 allergen + high，并在 note 里注明。

如果备注明显是祝福语（生日快乐 / 周年纪念 / 送女朋友 等），不要拆成标签，直接进 summary。

只输出一个 JSON，不要额外文字。"""


async def parse_remark(remark: str, sensitive_words: list[str] | None = None) -> dict:
    """
    解析订单备注。sensitive_words 是从 DB sensitive_word 表里查出来的过敏词库，
    作为 prompt 里的 hint，帮助 LLM 更准确命中。
    """
    hint = ""
    if sensitive_words:
        hint = f"\n高危过敏词库（命中务必标 high）：{', '.join(sensitive_words[:20])}"

    user_prompt = f"备注原文：{remark}{hint}"
    raw = await llm_invoke(REMARK_PARSE_SYSTEM_PROMPT, user_prompt, json_mode=True)

    try:
        data = json.loads(raw)
        tags = data.get("tags", []) or []
        # 清洗 category / level
        for t in tags:
            if t.get("category") not in {"allergen", "diet", "shape", "blessing", "time", "other"}:
                t["category"] = "other"
            if t.get("level") not in {"high", "medium", "low"}:
                t["level"] = "medium"
        risk_flags = any(t.get("level") == "high" for t in tags)
        return {
            "tags": tags,
            "summary": data.get("summary", "")[:200],
            "risk_flags": risk_flags,
        }
    except Exception as e:
        logger.warning(f"[RemarkParser] JSON 解析失败：{e} raw={raw[:200]}")
        return {"tags": [], "summary": remark[:200], "risk_flags": False}
