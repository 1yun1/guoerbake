"""售后纠纷多轮 StateGraph Agent API（Tag: AI AfterSale Agent）。

与 /agent/* 的区别：
  - /agent/*  — 单轮调试接口（直接复用 workflow.py），保留给外部测试
  - 本模块    — 多轮会话，StateGraph 状态机，支持索要订单号 / 索要凭证 / 累积证据 / 转人工

⚠️ 红线：本 Agent **不**自动执行退款、不自动改订单状态。decision 是建议。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.exceptions import BizException, ErrCode
from app.db.session import get_db
from app.ai.agents.aftersale_graph import reset_session, run_round

router = APIRouter(tags=["AI AfterSale Agent"])


class AfterSaleChatIn(BaseModel):
    session_id: str = Field(description="会话 ID（前端生成的 uuid，跨轮保持一致）", min_length=1)
    text: str = Field(description="用户这轮的文本内容", default="")
    attachments: list[str] | None = Field(
        default=None,
        description="这轮附带的凭证图片 key（来自 /cos/upload/aftersale 返回的 key）",
    )
    # 可选注入，省掉索要步骤（调用方已知道订单时可直接注入）
    order_no: str | None = Field(default=None, description="已锁定的订单号（可选）")
    order_context: dict | None = Field(default=None, description="订单上下文（可选，含 order_status / allergen_confirmed / paid_amount）")


class AfterSaleChatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    session_id: str
    final_answer: str
    intent: str
    confidence: float
    order_no: str | None = None
    evidence: list[str] = []
    decision: str | None = None
    handoff: bool = False
    need_human: bool = False
    messages: list[dict] = Field(description="累积的完整对话历史（user + assistant）")


@router.post("/agent/aftersale/chat", response_model=AfterSaleChatOut)
async def aftersale_chat(
    body: AfterSaleChatIn,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
) -> AfterSaleChatOut:
    """
    多轮售后纠纷 Agent：每一轮把上一轮的 session_id 传回来，
    就能保持状态继续对话。支持中途上传凭证图片（attachments 字段）。

    会话状态持久化到 data/ai_sessions/<session_id>.json，服务重启后自动恢复。

    权限隔离（在 LangGraph 之外执行）：
      - buyer   只能查自己 buyer_id == uid 的订单
      - merchant 只能查自己 merchant_id == uid 的订单
      - admin   全店订单
      - 已取消的订单不可售后
      - 没找到 / 无权限 → 用户友好提示，不暴露权限细节
    """
    try:
        sess = await run_round(
            session_id=body.session_id,
            user_text=body.text,
            attachments=body.attachments,
            order_no=body.order_no,
            order_context=body.order_context,
            # DB + 权限上下文 → 在 LangGraph 之外查真实 DB + 权限隔离
            db=db,
            current_user_role=current_user.role,
            current_user_id=int(current_user.payload.get("uid", 0)),
        )
    except Exception as e:
        raise BizException(ErrCode.INTERNAL_ERROR, f"Agent 执行异常：{e}")

    return AfterSaleChatOut(
        session_id=sess["session_id"],
        final_answer=sess.get("final_answer") or "",
        intent=sess.get("intent", "unknown"),
        confidence=float(sess.get("confidence", 0.0)),
        order_no=sess.get("order_no"),
        evidence=sess.get("evidence") or [],
        decision=sess.get("decision") or None,
        handoff=bool(sess.get("handoff")),
        need_human=bool(sess.get("need_human")),
        messages=sess.get("messages") or [],
    )


@router.delete("/agent/aftersale/session/{session_id}")
async def aftersale_end_session(
    session_id: str,
    _=Depends(get_current_user),
) -> dict:
    """手动结束 / 重置会话状态。用户要换一个问题聊时调用。"""
    reset_session(session_id)
    return {"session_id": session_id, "status": "reset"}
