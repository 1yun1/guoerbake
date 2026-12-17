"""Agent API（Tag: AI Agent）。

对外暴露意图识别、售后判定、备注解析、工作流编排四个入口。
其他业务模块（订单 / 售后 / ChatService）可调用 AgentService 直接用，不一定要走 HTTP。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.services.agent import AgentService


router = APIRouter(tags=["AI Agent"])


# ---------- Schemas ----------

class IntentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(..., min_length=1, max_length=500)


class AfterSaleJudgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_text: str = Field(..., min_length=1, max_length=500)
    order_status: str
    allergen_confirmed: bool = False
    paid_amount: float = 0.0
    refund_policy: str = ""


class RemarkParseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    remark: str = Field(..., min_length=1, max_length=1000)
    sensitive_words: list[str] | None = Field(default=None, description="不传则从 DB 高危词库加载")


class WorkflowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_text: str = Field(..., min_length=1, max_length=500)
    context: dict | None = Field(default=None, description="订单状态等上下文（可选）")


# ---------- API ----------

@router.post("/agent/intent", response_model=dict)
async def classify_intent(body: IntentIn) -> dict:
    """意图识别：faq / aftersale / remark_parse / handoff / unknown。"""
    svc = AgentService()
    return await svc.classify_intent(body.text)


@router.post("/agent/aftersale-judge", response_model=dict)
async def judge_aftersale(body: AfterSaleJudgeIn) -> dict:
    """售后判定：给商家退款/重做/驳回/转人工建议，不自动调退款接口。"""
    svc = AgentService()
    return await svc.judge_aftersale(
        user_text=body.user_text,
        order_status=body.order_status,
        allergen_confirmed=body.allergen_confirmed,
        paid_amount=body.paid_amount,
        refund_policy=body.refund_policy,
    )


@router.post("/agent/remark-parse", response_model=dict)
async def parse_remark(
    body: RemarkParseIn,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """订单备注解析：提取忌口/过敏/造型/加急等结构化标签。"""
    svc = AgentService(db=db)
    return await svc.parse_remark(body.remark, sensitive_words=body.sensitive_words)


@router.post("/agent/workflow", response_model=dict)
async def run_workflow(body: WorkflowIn) -> dict:
    """完整工作流：意图识别 → 分发到对应 Agent → 汇总结果。"""
    svc = AgentService()
    return await svc.run_workflow(body.user_text, context=body.context)
