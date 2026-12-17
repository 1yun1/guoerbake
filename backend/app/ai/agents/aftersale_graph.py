"""
LangGraph StateGraph 多轮售后 Agent。

与 workflow.py 的区别：
  - workflow.py 是单轮 if/else 链式（保留，给外部测试 / 简单场景）
  - 本文件是 StateGraph 状态机，支持**多轮**：索要订单号 → 索要凭证 → 接收凭证 → 判定 → 转人工

复用已有单轮 Agent：
  - intent_router.classify_intent  — 每轮重识别意图
  - aftersale_judge.judge_aftersale — 证据齐了再判

⚠️ 红线：不自动调退款 / 不自动改订单状态。decision 是建议，最终由商家手动确认。
⚠️ Milvus Lite 模式保留，**禁止多 worker**（文件锁冲突）。线上部署改为 MILVUS_MODE=standalone + Docker。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, TypedDict

from loguru import logger

# LangGraph 0.2.x API
from langgraph.graph import StateGraph, END

from app.ai.agents.intent_router import classify_intent
from app.ai.agents.aftersale_judge import judge_aftersale


# ---------- 会话文件存储 ----------

# 持久化目录：backend/data/ai_sessions/<session_id>.json
# 服务重启后会话上下文自动恢复，无需手动迁移。
_SESSION_DIR = Path(__file__).resolve().parents[3] / "data" / "ai_sessions"
_SESSION_DIR.mkdir(parents=True, exist_ok=True)
_file_lock = threading.Lock()


def _session_file(session_id: str) -> Path:
    # session_id 做基础清洗，避免路径穿越
    safe = re.sub(r"[^\w\-]", "_", session_id)[:80]
    return _SESSION_DIR / f"{safe}.json"


# ---------- 状态定义 ----------

class AfterSaleState(TypedDict, total=False):
    """多轮售后会话状态。

    每一轮用户发来一条消息（可带 attachments），StateGraph 跑完一轮后推进状态。

    新增字段（真实订单查询 + 权限隔离）：
      - current_user_role: str       # 调用方角色 buyer / merchant / admin
      - current_user_id: int         # 调用方 user.id（用于权限隔离）
      - db_available: bool            # 是否注入了 db session（单元测试时可以 False）
      - order_lookup_error: str | None  # 订单查询的用户友好提示（没找到 / 没权限）
    """
    session_id: str
    messages: list[dict]
    last_user_text: str
    last_user_attachments: list[str]
    intent: str
    confidence: float
    order_no: str | None
    order_context: dict
    evidence: list[str]
    evidence_asked: bool
    order_asked: bool
    decision: str
    final_answer: str
    handoff: bool
    need_human: bool

    # —— 真实订单查询 & 权限隔离 ——
    current_user_role: str
    current_user_id: int
    db_available: bool
    order_lookup_error: str | None


# ---------- 会话持久化 ----------

def _empty_state(session_id: str) -> AfterSaleState:
    return AfterSaleState(
        session_id=session_id,
        messages=[],
        last_user_text="",
        last_user_attachments=[],
        intent="unknown",
        confidence=0.0,
        order_no=None,
        order_context={},
        evidence=[],
        evidence_asked=False,
        order_asked=False,
        decision="",
        final_answer="",
        handoff=False,
        need_human=False,
        current_user_role="",
        current_user_id=0,
        db_available=False,
        order_lookup_error=None,
    )


def _load_session(session_id: str) -> AfterSaleState:
    f = _session_file(session_id)
    if not f.exists():
        return _empty_state(session_id)
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
        # 合并默认值：防止文件被旧版本 schema 写入后缺字段
        base = _empty_state(session_id)
        base.update({k: v for k, v in raw.items() if k in base})
        return base
    except Exception as e:
        logger.warning(f"[AfterSaleGraph] 会话文件损坏，重置：{session_id} err={e}")
        return _empty_state(session_id)


def _save_session(state: AfterSaleState) -> None:
    f = _session_file(state["session_id"])
    try:
        serializable = {k: v for k, v in state.items()
                        if isinstance(v, (str, int, float, bool, list, dict, type(None)))}
        with _file_lock:
            f.write_text(json.dumps(serializable, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.error(f"[AfterSaleGraph] 会话保存失败：{state['session_id']} err={e}")


def _reset_session_file(session_id: str) -> None:
    f = _session_file(session_id)
    try:
        with _file_lock:
            f.unlink(missing_ok=True)
    except Exception as e:
        logger.warning(f"[AfterSaleGraph] 会话文件删除失败：{session_id} err={e}")


# ---------- 会话 API ----------

def get_or_create_session(session_id: str) -> AfterSaleState:
    """从磁盘加载会话（服务重启后仍能恢复）。"""
    return _load_session(session_id)


def reset_session(session_id: str) -> None:
    """手动结束会话（删除磁盘文件）。"""
    _reset_session_file(session_id)


# ---------- 节点实现 ----------

async def node_intent_recognize(state: AfterSaleState) -> dict:
    """每轮都先跑意图识别。

    快速路径只在"还没跑过 LLM 必要"的场景跳过：
      - order_asked=True 还没给订单号 → 这轮必然是报订单号，intent=aftersale
      - 无文本但有附件 → 直接走 aftersale（用户只传图片了）
    如果 state 已经有上下文，但 LLM 明确返回 faq/handoff —— 尊重 LLM 结果（允许中途切换话题）。
    """
    text = state.get("last_user_text", "").strip()
    attachments = state.get("last_user_attachments") or []

    # 快速路径 1: 上轮已在索要订单号（order_asked=True）→ 这轮必然是给订单号，跳过 LLM
    if state.get("order_asked") and not state.get("order_no"):
        return {"intent": "aftersale", "confidence": 0.8}

    # 快速路径 2: 没有文本但有附件 → 当成 aftersale
    if not text and attachments:
        return {
            "intent": "aftersale",
            "confidence": 0.7,
            "final_answer": "已收到您上传的凭证图片，请问这是哪个订单的问题？请提供订单号。",
            "order_asked": not state.get("order_no"),
        }
    if not text:
        return {"intent": "unknown", "confidence": 0.0, "final_answer": "请描述一下您遇到的问题。"}

    # 正常跑 LLM —— 允许用户中途切换 faq / handoff
    result = await classify_intent(text)
    intent = result["intent"]
    confidence = result["confidence"]

    # 只有 LLM 说 aftersale 且我们还没 order_no —— 才索要订单号
    if intent == "aftersale" and not state.get("order_no"):
        answer = "好的，请问这是哪个订单的问题？可以报一下订单号吗？"
        return {
            "intent": intent,
            "confidence": confidence,
            "order_asked": True,
            "final_answer": answer,
        }

    # LLM 说 faq / handoff / unknown —— 尊重结果，哪怕我们之前在聊 aftersale
    return {
        "intent": intent,
        "confidence": confidence,
    }


async def node_collect_order_context(state: AfterSaleState) -> dict:
    """
    用户报了订单号 → 提取 + 合并 run_round 预先注入的查询结果。

    设计原则：本节点不直接碰 DB —— DB 查询 + 权限隔离全部在 run_round 里完成。
    这样节点是纯函数，避免循环导入 + 便于单测。

    run_round 预先注入的三种结果：
      1. 成功：order_no + order_context + 友好 final_answer
      2. 未找到 / 无权限：order_lookup_error + 友好 final_answer
      3. 无 db：降级 mock
    """
    # 已经被 run_round 注入了 order_no + order_context（查询成功）
    if state.get("order_no") and state.get("order_context"):
        # run_round 已经给了 final_answer（已定位订单），这里不再覆盖
        return {}

    # run_round 已注入查询失败提示
    if state.get("order_lookup_error"):
        return {}

    # 还没注入 → 从文本提取订单号（run_round 没查到时我们自己兜底提取）
    text = state.get("last_user_text", "")
    m = re.search(r"(?:订单号[:：]?\s*)([A-Za-z0-9\-_]{6,24})", text) \
        or re.search(r"\b[A-Z0-9\-]{8,}\b", text)
    order_no = m.group(1) if m else None

    if order_no and re.search(r"[A-Z0-9]", order_no):
        # 只返回 order_no 占位，让 run_round 下一轮继续查询（当前 run_round 没查到的情况下）
        return {"order_no": order_no}

    # 完全没匹配到订单号 → 返回空，让 intent_router 给引导
    return {}


async def node_check_evidence(state: AfterSaleState) -> dict:
    """
    检查用户是否已经上传了凭证。没有就索要；有就合并进 evidence 列表。
    如果本轮已经问过，就不再重复问（防止死循环）。
    """
    new_att = state.get("last_user_attachments") or []
    evidence = list(state.get("evidence") or [])
    added = False
    for k in new_att:
        if k and k not in evidence:
            evidence.append(k)
            added = True

    if evidence:
        return {
            "evidence": evidence,
            "final_answer": "已收到您上传的凭证。正在为您判定，请稍候…" if added else "",
        }

    if state.get("evidence_asked"):
        return {
            "evidence": evidence,
            "final_answer": "如果不方便上传凭证也没关系，我先帮您转人工客服处理，可以吗？",
            "handoff": True,
            "need_human": True,
        }

    return {
        "evidence": evidence,
        "evidence_asked": True,
        "final_answer": "麻烦您上传一下问题照片作为凭证，可以直接上传图片。",
    }


async def node_judge(state: AfterSaleState) -> dict:
    """证据齐了 → 调 judge_aftersale 判定。"""
    ctx = state.get("order_context") or {}
    result = await judge_aftersale(
        user_text=state.get("last_user_text", ""),
        order_status=ctx.get("order_status", "completed"),
        allergen_confirmed=bool(ctx.get("allergen_confirmed", False)),
        paid_amount=float(ctx.get("paid_amount", 0.0)),
    )
    decision = result["decision"]
    if result.get("need_human") or decision == "handoff":
        return {
            "decision": decision,
            "final_answer": f"已了解。{result.get('suggestion','')} 这件事我帮您转人工客服处理，稍后会有人跟进。",
            "handoff": True,
            "need_human": True,
        }

    refund_amount = result.get("refund_amount", 0.0)
    mapping = {
        "refund_full": f"根据订单情况，建议全额退款 ¥{refund_amount:.2f}。我已将售后申请提交给商家审核。",
        "refund_partial": f"根据订单情况，建议部分退款 ¥{refund_amount:.2f}。我已将售后申请提交给商家审核。",
        "remake": "根据订单情况，建议免费重做一份。我已将售后申请提交给商家审核。",
        "reject": f"很抱歉，根据退改规则这个订单暂不支持退款。{result.get('reason','')}",
    }
    return {
        "decision": decision,
        "final_answer": mapping.get(decision, result.get("suggestion", "已记录，将转人工处理。")),
        "handoff": False,
        "need_human": False,
    }


async def node_summarize_handoff(state: AfterSaleState) -> dict:
    """意图直接是 handoff → 立即转人工。"""
    return {
        "final_answer": "好的，马上为您转接人工客服，稍等。",
        "handoff": True,
        "need_human": True,
        "decision": "handoff",
    }


async def node_summarize_faq(state: AfterSaleState) -> dict:
    """意图是 faq → 简化版回复（后续可接 RAG）。"""
    return {
        "final_answer": "关于您的问题，我正在查询知识库，请稍候…（MVP 版暂未接 RAG 检索，可转人工咨询）",
    }


async def node_summarize_unknown(state: AfterSaleState) -> dict:
    """意图识别失败 → 引导或转人工。"""
    return {
        "final_answer": "抱歉没太听清，能再说详细一点吗？如果是售后问题可以直接描述遇到什么情况。",
    }


async def node_order_lookup_failed(state: AfterSaleState) -> dict:
    """订单查询失败时给出最终答复，不继续往下走。"""
    msg = state.get("order_lookup_error") or "订单信息暂时查询不到。"
    return {
        "final_answer": msg,
    }


# ---------- 条件路由 ----------

def route_aftersale(state: AfterSaleState) -> str:
    intent = state.get("intent", "unknown")
    if intent == "handoff":
        return "summarize_handoff"
    if intent == "faq":
        return "summarize_faq"
    if intent == "aftersale":
        if state.get("order_no"):
            return "check_evidence"
        return "collect_order_context"
    return "summarize_unknown"


def route_aftersale_deep(state: AfterSaleState) -> str:
    """collect_order_context 之后的路由。"""
    # 订单查询失败 → 直接给答复，不再索要
    if state.get("order_lookup_error") and not state.get("order_no"):
        return "order_lookup_failed"
    # 已经索要过订单号，还是没拿到 → 这轮 END，等下一轮用户给
    if state.get("order_asked") and not state.get("order_no"):
        return "END"
    if not state.get("order_no"):
        return "intent_recognize"
    return "check_evidence"


# ---------- 构建 StateGraph ----------

def build_aftersale_graph():
    graph = StateGraph(AfterSaleState)

    graph.add_node("intent_recognize", node_intent_recognize)
    graph.add_node("collect_order_context", node_collect_order_context)
    graph.add_node("order_lookup_failed", node_order_lookup_failed)
    graph.add_node("check_evidence", node_check_evidence)
    graph.add_node("judge", node_judge)
    graph.add_node("summarize_handoff", node_summarize_handoff)
    graph.add_node("summarize_faq", node_summarize_faq)
    graph.add_node("summarize_unknown", node_summarize_unknown)

    graph.set_entry_point("intent_recognize")

    graph.add_conditional_edges(
        "intent_recognize",
        route_aftersale,
        {
            "collect_order_context": "collect_order_context",
            "check_evidence": "check_evidence",
            "summarize_handoff": "summarize_handoff",
            "summarize_faq": "summarize_faq",
            "summarize_unknown": "summarize_unknown",
        },
    )

    graph.add_conditional_edges(
        "collect_order_context",
        route_aftersale_deep,
        {
            "check_evidence": "check_evidence",
            "intent_recognize": "intent_recognize",
            "order_lookup_failed": "order_lookup_failed",
            "END": END,
        },
    )

    graph.add_conditional_edges(
        "check_evidence",
        lambda s: "judge" if s.get("evidence") else "END",
        {
            "judge": "judge",
            "END": END,
        },
    )

    graph.add_edge("judge", END)
    graph.add_edge("summarize_handoff", END)
    graph.add_edge("summarize_faq", END)
    graph.add_edge("summarize_unknown", END)
    graph.add_edge("order_lookup_failed", END)

    return graph.compile()


# ---------- 对外 API ----------

_graph = None


def get_graph():
    global _graph
    if _graph is None:
        _graph = build_aftersale_graph()
    return _graph


async def run_round(
    session_id: str,
    *,
    user_text: str,
    attachments: list[str] | None = None,
    order_no: str | None = None,
    order_context: dict | None = None,
    # —— 真实订单查询 + 权限隔离 ——
    db=None,
    current_user_role: str | None = None,
    current_user_id: int | None = None,
) -> AfterSaleState:
    """
    多轮执行 StateGraph 的一个回合。

    持久化：每轮结束自动写入 data/ai_sessions/<session_id>.json，
    服务重启后再次 run_round 会从磁盘恢复 state。

    权限隔离（在 LangGraph 之外执行，节点不碰 DB）：
      有 db 且 current_user_role + current_user_id → 查真实 DB + buyer/merchant/admin 范围拦截。
      无 db → 降级 mock（单测友好）。

      返回三种结果：
        1. 成功 → 注入 order_no + order_context + final_answer
        2. 未找到 / 无权限 / 已取消 → 注入 order_lookup_error + 友好 final_answer
        3. 无 db → mock 占位
    """
    sess = get_or_create_session(session_id)

    # 注入本轮用户输入
    sess["last_user_text"] = user_text
    sess["last_user_attachments"] = attachments or []

    # —— 权限上下文 + DB 查询（LangGraph 之外执行，避免节点内循环导入）——
    if current_user_role is not None:
        sess["current_user_role"] = current_user_role
    if current_user_id is not None:
        sess["current_user_id"] = current_user_id

    # DB 查询只在还没 order_no 时做（有就跳过）
    if db is not None and current_user_role and current_user_id and not sess.get("order_no"):
        await _lookup_and_auth_order(sess, db)

    # 外部注入 order_no + order_context（可选，省索要）
    if order_no and not sess.get("order_no"):
        sess["order_no"] = order_no
    if order_context and not sess.get("order_context"):
        sess["order_context"] = order_context

    # 跑图
    try:
        g = get_graph()
        result = await g.ainvoke(dict(sess))
    except Exception as e:
        logger.error(f"[AfterSaleGraph] 执行异常：{e}")
        sess["final_answer"] = f"抱歉，系统暂时出错了：{e}"
        sess["handoff"] = True
        sess["need_human"] = True
        _save_session(sess)
        return sess

    sess.update(result)

    # 追加消息历史
    if sess.get("final_answer"):
        sess.setdefault("messages", []).append({
            "role": "user",
            "content": user_text,
            "attachments": attachments or [],
        })
        sess["messages"].append({
            "role": "assistant",
            "content": sess["final_answer"],
        })

    # —— 每轮结束持久化 ——
    _save_session(sess)
    return sess


async def _lookup_and_auth_order(sess: AfterSaleState, db) -> None:
    """
    从 sess 文本提取订单号 → 查真实 DB → 权限隔离 → 把结果写回 sess。

    写回三种可能：
      1. sess["order_no"] + sess["order_context"] + sess["final_answer"]（成功）
      2. sess["order_lookup_error"] + sess["final_answer"]（失败，阻止继续往下走）
      3. 什么都不写（没提取到订单号，交给意图识别节点）
    """
    from app.repositories.order import OrderRepository

    text = sess.get("last_user_text", "")
    m = re.search(r"(?:订单号[:：]?\s*)([A-Za-z0-9\-_]{6,24})", text) \
        or re.search(r"\b[A-Z0-9\-]{8,}\b", text)
    order_no = m.group(1) if m else None

    # 没提取到 → 让 LangGraph 自己引导
    if not order_no or not re.search(r"[A-Z0-9]", order_no):
        return

    role = sess.get("current_user_role", "")
    uid = sess.get("current_user_id", 0)

    try:
        order = await OrderRepository.get_by_no(db, order_no)
    except Exception as e:
        logger.error(f"[AfterSaleGraph] 订单查询异常：order_no={order_no} err={e}")
        sess["order_lookup_error"] = "系统暂时查询不到订单信息，请稍后再试。"
        sess["final_answer"] = "系统暂时查询不到订单信息，请稍后再试。"
        return

    # 未找到
    if not order or order.is_deleted or order.is_void:
        sess["order_lookup_error"] = f"抱歉，没有找到订单 {order_no}，请核对后重新提供。"
        sess["final_answer"] = sess["order_lookup_error"]
        return

    # 权限隔离
    if role == "buyer" and order.buyer_id != uid:
        sess["order_lookup_error"] = f"抱歉，您没有权限查看订单 {order_no}。请确认是否是您本人的订单。"
        sess["final_answer"] = sess["order_lookup_error"]
        return
    if role == "merchant" and order.merchant_id is not None and order.merchant_id != uid:
        sess["order_lookup_error"] = f"抱歉，您没有权限查看订单 {order_no}。"
        sess["final_answer"] = sess["order_lookup_error"]
        return

    # 售后状态检查：已取消不可售后
    if order.status == "cancelled":
        sess["order_lookup_error"] = f"订单 {order_no} 已取消，暂时无法发起售后。"
        sess["final_answer"] = sess["order_lookup_error"]
        return

    # 成功 → 注入订单上下文
    sess["order_no"] = order.order_no
    sess["order_context"] = {
        "order_status": order.status,
        "allergen_confirmed": bool(order.allergen_confirmed),
        "paid_amount": float(order.final_amount or 0),
        "goods_amount": float(order.goods_amount or 0),
        "order_id": order.id,
    }
    sess["final_answer"] = f"好的，已定位到订单 {order_no}（状态：{order.status}）。"
