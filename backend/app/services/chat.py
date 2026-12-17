"""AI 客服 Service：RAG 检索 + LLM 问答 + 会话落库。

链路：
  query → embedding → Milvus search(enabled doc_ids 过滤)
  → 拼 context → 喂 LLM（deepseek-chat） → 存 ai_message
  → 返回 answer + references

⚠️ 单 worker 限制：与 Milvus Lite 共享进程，多并发 query 理论上安全（读操作）；
   但高并发上传 + 问答混合仍建议 standalone 模式。
"""
from __future__ import annotations

import uuid
from datetime import datetime

import httpx
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embedding_client import EmbeddingError, get_embedding_client
from app.ai.milvus_client import get_milvus_client
from app.core.config import settings
from app.core.exceptions import BizException, ErrCode
from app.repositories.ai import (
    AiDocRepository,
    AiMessageRepository,
    AiSessionRepository,
)
from app.repositories.sensitive_word import SensitiveWordRepository


class ChatService:
    """买家侧 AI 客服对话。"""

    def __init__(self, db: AsyncSession, user_id: int | None = None):
        self.db = db
        self.user_id = user_id

    # ---------- 主入口 ----------

    async def chat(self, session_id: str | None, message: str) -> dict:
        # 1) 会话（不存在就新建）
        sess = None
        if session_id:
            sess = await AiSessionRepository.get_by_session_id(self.db, session_id)
        if sess is None:
            session_id = session_id or f"sess_{uuid.uuid4().hex[:16]}"
            sess = await AiSessionRepository.create(
                self.db, session_id=session_id, user_id=self.user_id, title=message[:20]
            )

        # 2) 高危敏感词：命中直接转人工，跳过向量检索与 LLM，避免 AI 继续自动作答
        risk_words = await self._match_high_risk_words(message)

        if risk_words:
            hits: list[dict] = []
            answer = self._handoff_answer(risk_words)
            handoff = True
        else:
            # 3) 向量化 query
            try:
                q_vecs = await get_embedding_client().embed([message])
            except EmbeddingError as e:
                raise BizException(ErrCode.INTERNAL, f"Embedding 失败：{e}")
            query_vec = q_vecs[0]

            # 4) 过滤：只在 enabled + indexed 文档里召回
            enabled_doc_ids = await AiDocRepository.list_enabled_doc_ids(self.db)

            if not enabled_doc_ids:
                hits = []
                logger.warning("[ChatService] 无可用知识库文档（全部 disabled 或 未向量化）")
            else:
                hits = get_milvus_client().search(
                    query_vector=query_vec,
                    enabled_doc_ids=enabled_doc_ids,
                )

            # 5) 拼 Prompt → 调 LLM
            answer, handoff = await self._call_llm(message, hits)

        # 6) 存会话
        await self._persist(
            sess_row_id=sess.id,
            session_id=session_id,
            query=message,
            answer=answer,
            hits=hits,
            handoff=handoff,
            risk_words=risk_words,
        )

        return {
            "session_id": session_id,
            "answer": answer,
            "references": hits,
            "handoff_requested": handoff,
        }

    # ---------- LLM 调用 ----------

    async def _call_llm(self, query: str, hits: list[dict]) -> tuple[str, bool]:
        """
        返回 (answer, handoff_requested)。

        - 有 hit：把 chunk_text 拼成 context，喂 LLM
        - 无 hit：LLM 也生成，但提示"知识库未命中"
        """
        system = settings.AI_SYSTEM_PROMPT

        if hits:
            context_parts = [
                f"[来源文档 {i+1}（doc_id={h['doc_id']}）]\n{h['chunk_text']}"
                for i, h in enumerate(hits)
            ]
            context_block = "\n\n".join(context_parts)
            user_prompt = (
                f"以下是店铺知识库内容（仅供参考）：\n\n"
                f"{context_block}\n\n"
                f"用户问题：{query}\n\n"
                f"请依据知识库内容回答。如果知识库没有覆盖，请如实说明。"
            )
        else:
            user_prompt = (
                f"用户问题：{query}\n\n"
                f"当前知识库未检索到相关内容，请如实告知用户并建议联系商家。"
            )

        url = f"{settings.LLM_BASE_URL.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.LLM_API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": settings.LLM_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
        }

        async with httpx.AsyncClient(timeout=httpx.Timeout(settings.LLM_TIMEOUT)) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code != 200:
                logger.error(f"LLM 返回 {resp.status_code}: {resp.text[:300]}")
                raise BizException(ErrCode.INTERNAL, "AI 服务调用失败")

        data = resp.json()
        answer = data["choices"][0]["message"]["content"].strip()

        # 用户主动要求转人工 / 投诉退款等诉求（高危敏感词已在 chat() 前置拦截）
        handoff = self._detect_handoff(query, answer)

        return answer, handoff

    # ---------- 高危敏感词 ----------

    async def _match_high_risk_words(self, message: str) -> list[str]:
        """命中启用中 level=high 的敏感词，返回命中的词列表。"""
        words = await SensitiveWordRepository.list_high_risk_words(self.db)
        text = (message or "").lower()
        hit: list[str] = []
        for word in words:
            word = (word or "").strip()
            if word and word.lower() in text and word not in hit:
                hit.append(word)
        return hit

    @staticmethod
    def _handoff_answer(risk_words: list[str]) -> str:
        """高危词命中后的固定转人工话术（不再走 LLM 自动作答）。"""
        return (
            f"您的问题涉及「{'、'.join(risk_words)}」等高危内容，已为您转接人工客服，"
            f"请稍候，商家会尽快与您联系。"
        )

    @staticmethod
    def _detect_handoff(query: str, answer: str) -> bool:
        """用户主动要求转人工或涉及投诉 / 退款等敏感诉求。"""
        q = query.lower()
        return any(k in q for k in ("转人工", "人工客服", "人工", "投诉", "经理", "差评", "退款"))

    # ---------- 落库 ----------

    async def _persist(
        self,
        sess_row_id: int,
        session_id: str,
        query: str,
        answer: str,
        hits: list[dict],
        handoff: bool,
        risk_words: list[str] | None = None,
    ) -> None:
        await AiMessageRepository.create(
            db=self.db,
            session_row_id=sess_row_id,
            role="user",
            content=query,
        )
        await AiMessageRepository.create(
            db=self.db,
            session_row_id=sess_row_id,
            role="assistant",
            content=answer,
            referenced_doc_ids=list({h["doc_id"] for h in hits}),
            risk_tags=risk_words or [],
            handoff_requested=handoff,
        )
        await AiSessionRepository.update_last_message(self.db, sess_row_id)
        await self.db.commit()

    # ---------- 历史 ----------

    async def list_history(self, session_id: str) -> list:
        sess = await AiSessionRepository.get_by_session_id(self.db, session_id)
        if not sess:
            raise BizException(ErrCode.NOT_FOUND, "会话不存在")
        return await AiMessageRepository.list_by_session(self.db, sess.id)
