"""Agent Service：对外暴露意图识别 / 售后判定 / 备注解析 / 工作流编排 四个入口。
其他模块（ChatService / AfterSaleService / OrderService 等）可以在这里直接调用 Agent。
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.aftersale_judge import judge_aftersale
from app.ai.agents.intent_router import classify_intent
from app.ai.agents.remark_parser import parse_remark
from app.ai.agents.workflow import run_agent_workflow


class AgentService:
    """AI Agent 统一服务层。"""

    def __init__(self, db: AsyncSession | None = None) -> None:
        self.db = db

    async def classify_intent(self, text: str) -> dict:
        return await classify_intent(text)

    async def judge_aftersale(
        self,
        user_text: str,
        order_status: str,
        allergen_confirmed: bool = False,
        paid_amount: float = 0.0,
        refund_policy: str = "",
    ) -> dict:
        return await judge_aftersale(
            user_text=user_text,
            order_status=order_status,
            allergen_confirmed=allergen_confirmed,
            paid_amount=paid_amount,
            refund_policy=refund_policy,
        )

    async def parse_remark(
        self,
        remark: str,
        sensitive_words: list[str] | None = None,
    ) -> dict:
        # 如果 db 在，尝试自动从 DB 加载高危词库
        if sensitive_words is None and self.db is not None:
            try:
                from sqlalchemy import select
                from app.models.ai import SensitiveWord
                rows = (await self.db.execute(
                    select(SensitiveWord.word).where(SensitiveWord.enabled == True)  # noqa: E712
                )).scalars().all()
                sensitive_words = list(rows)
            except Exception:
                sensitive_words = []
        return await parse_remark(remark, sensitive_words=sensitive_words or [])

    async def run_workflow(
        self,
        user_text: str,
        context: dict | None = None,
    ) -> dict:
        return await run_agent_workflow(
            user_text=user_text,
            db=self.db,
            context=context,
        )
