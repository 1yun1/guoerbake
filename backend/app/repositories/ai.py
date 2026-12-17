"""AI 模块 repository（纯 DB 操作，无业务规则）。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai import AiDoc, AiMessage, AiSession, SensitiveWord


# ---------- ai_doc ----------

class AiDocRepository:
    @staticmethod
    async def create(
        db: AsyncSession,
        doc_id: str,
        title: str,
        source: str,
        doc_type: str,
        source_path: str | None = None,
    ) -> AiDoc:
        doc = AiDoc(
            doc_id=doc_id,
            title=title,
            source=source,
            source_path=source_path,
            doc_type=doc_type,
        )
        db.add(doc)
        await db.flush()
        return doc

    @staticmethod
    async def get_by_id(db: AsyncSession, doc_id: int) -> AiDoc | None:
        return await db.get(AiDoc, doc_id)

    @staticmethod
    async def get_by_doc_id(db: AsyncSession, doc_id: str) -> AiDoc | None:
        stmt = select(AiDoc).where(AiDoc.doc_id == doc_id, AiDoc.is_deleted.is_(False))
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def list(db: AsyncSession) -> list[AiDoc]:
        stmt = select(AiDoc).where(AiDoc.is_deleted.is_(False)).order_by(AiDoc.id.desc())
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def update_status(
        db: AsyncSession,
        doc_row_id: int,
        vector_status: str,
        chunk_count: int | None = None,
        error_msg: str | None = None,
        enabled: bool | None = None,
    ) -> None:
        fields = {"vector_status": vector_status, "updated_at": datetime.now()}
        if chunk_count is not None:
            fields["chunk_count"] = chunk_count
        if error_msg is not None:
            fields["error_msg"] = error_msg
        if enabled is not None:
            fields["enabled"] = enabled
        await db.execute(update(AiDoc).where(AiDoc.id == doc_row_id).values(**fields))

    @staticmethod
    async def soft_delete(db: AsyncSession, doc_row_id: int) -> None:
        await db.execute(
            update(AiDoc)
            .where(AiDoc.id == doc_row_id)
            .values(is_deleted=True, updated_at=datetime.now())
        )

    @staticmethod
    async def list_enabled_doc_ids(db: AsyncSession) -> list[str]:
        """所有 enabled=True 且 已完成向量化 的文档 doc_id 列表。"""
        stmt = select(AiDoc.doc_id).where(
            AiDoc.is_deleted.is_(False),
            AiDoc.enabled.is_(True),
            AiDoc.vector_status == "indexed",
        )
        return list((await db.execute(stmt)).scalars().all())


# ---------- ai_session ----------

class AiSessionRepository:
    @staticmethod
    async def create(
        db: AsyncSession,
        session_id: str,
        user_id: int | None = None,
        title: str | None = None,
    ) -> AiSession:
        sess = AiSession(session_id=session_id, user_id=user_id, title=title)
        db.add(sess)
        await db.flush()
        return sess

    @staticmethod
    async def get_by_session_id(db: AsyncSession, session_id: str) -> AiSession | None:
        stmt = select(AiSession).where(AiSession.session_id == session_id, AiSession.is_deleted.is_(False))
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def update_last_message(db: AsyncSession, row_id: int, now: datetime | None = None) -> None:
        await db.execute(
            update(AiSession)
            .where(AiSession.id == row_id)
            .values(last_message_at=now or datetime.now(), updated_at=datetime.now())
        )


# ---------- ai_message ----------

class AiMessageRepository:
    @staticmethod
    async def create(
        db: AsyncSession,
        session_row_id: int,
        role: str,
        content: str,
        attachments: list | None = None,
        referenced_doc_ids: list | None = None,
        risk_tags: list | None = None,
        handoff_requested: bool = False,
    ) -> AiMessage:
        msg = AiMessage(
            session_id=session_row_id,
            role=role,
            content=content,
            attachments=attachments or [],
            referenced_doc_ids=referenced_doc_ids or [],
            risk_tags=risk_tags or [],
            handoff_requested=handoff_requested,
        )
        db.add(msg)
        await db.flush()
        return msg

    @staticmethod
    async def list_by_session(db: AsyncSession, session_row_id: int, limit: int = 50) -> list[AiMessage]:
        stmt = (
            select(AiMessage)
            .where(AiMessage.session_id == session_row_id, AiMessage.is_deleted.is_(False))
            .order_by(AiMessage.id.asc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())
