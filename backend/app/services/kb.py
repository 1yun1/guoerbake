"""知识库 Service：上传文档 → 解析 → 切分 → 向量化 → Milvus 入库。

⚠️ 注意：本 Service 与 Milvus Lite 共用单 worker 限制，
   文档上传会触发 Milvus 写入，多并发上传可能竞争 Lite 文件锁。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.chunker import split_text
from app.ai.doc_parser import DocParseError, parse_file, parse_manual
from app.ai.embedding_client import EmbeddingError, get_embedding_client
from app.ai.milvus_client import get_milvus_client
from app.core.exceptions import BizException, ErrCode
from app.repositories.ai import AiDocRepository
from app.schemas.kb import AiDocChunkOut, AiDocOut


class KBService:
    """知识库文档管理 Service。"""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ---------- 上传 ----------

    async def upload_file(
        self,
        file: UploadFile,
        title: Optional[str] = None,
    ) -> dict:
        """上传文件 → 自动解析 + 切分 + 向量化入库。"""
        filename = file.filename or "unnamed.bin"
        # 限制文件大小 10MB（COS 上传前就拦）
        content = await file.read()
        if len(content) > 10 * 1024 * 1024:
            raise BizException(ErrCode.BAD_REQUEST, "文件大小不得超过 10MB")

        # 1) 解析
        try:
            doc_type, pure_text = await parse_file(filename, content)
        except DocParseError as e:
            raise BizException(ErrCode.BAD_REQUEST, str(e))

        return await self._ingest(
            title=title or filename,
            source="upload",
            doc_type=doc_type,
            pure_text=pure_text,
            source_path=None,
        )

    async def create_manual(self, title: str, content: str) -> dict:
        """手动粘贴文本入库。"""
        doc_type, pure_text = parse_manual(content)
        return await self._ingest(
            title=title,
            source="manual",
            doc_type=doc_type,
            pure_text=pure_text,
            source_path=None,
        )

    # ---------- 内部统一管线 ----------

    async def _ingest(
        self,
        title: str,
        source: str,
        doc_type: str,
        pure_text: str,
        source_path: str | None,
    ) -> dict:
        """解析 → 切分 → embedding → 写入 Milvus + 更新 MySQL ai_doc。"""
        # 生成 doc_id（稳定 ID，Milvus / MySQL 通用）
        doc_id = f"doc_{uuid.uuid4().hex[:16]}"

        # 写 MySQL（先 pending）
        doc = await AiDocRepository.create(
            db=self.db,
            doc_id=doc_id,
            title=title[:128],
            source=source,
            doc_type=doc_type,
            source_path=source_path,
        )
        await AiDocRepository.update_status(self.db, doc.id, vector_status="parsing")
        await self.db.flush()

        try:
            # 2) 切分
            chunks = split_text(pure_text)
            if not chunks:
                raise BizException(ErrCode.BAD_REQUEST, "文档解析后为空，无法入库")

            # 3) embedding
            embeddings = await get_embedding_client().embed(chunks)

            # 4) 写入 Milvus
            count = get_milvus_client().insert_chunks(
                doc_id=doc_id,
                chunks=chunks,
                embeddings=embeddings,
            )

            # 5) 更新 MySQL（indexed）
            await AiDocRepository.update_status(
                self.db,
                doc.id,
                vector_status="indexed",
                chunk_count=count,
                error_msg=None,
            )
            await self.db.commit()

            return {
                "id": doc.id,
                "doc_id": doc_id,
                "title": doc.title,
                "chunk_count": count,
                "vector_status": "indexed",
            }

        except BizException:
            raise
        except EmbeddingError as e:
            await AiDocRepository.update_status(
                self.db, doc.id, vector_status="failed", error_msg=f"Embedding 失败：{e}"
            )
            await self.db.commit()
            raise BizException(ErrCode.INTERNAL, f"向量化失败：{e}")
        except Exception as e:
            await AiDocRepository.update_status(
                self.db, doc.id, vector_status="failed", error_msg=str(e)[:500]
            )
            await self.db.commit()
            raise BizException(ErrCode.INTERNAL, f"知识库入库异常：{e}")

    # ---------- 列表 ----------

    async def list_docs(self) -> list:
        rows = await AiDocRepository.list(self.db)
        return [AiDocOut.model_validate(row) for row in rows]

    # ---------- 详情 ----------

    async def get_doc(self, doc_row_id: int) -> AiDocOut:
        doc = await AiDocRepository.get_by_id(self.db, doc_row_id)
        if not doc or doc.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, "文档不存在")
        return AiDocOut.model_validate(doc)

    # ---------- 向量切片（只读） ----------

    async def list_chunks(
        self,
        doc_row_id: int,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """按文档查询 Milvus 切片（分页在应用层完成，Milvus 不做偏移分页）。"""
        doc = await AiDocRepository.get_by_id(self.db, doc_row_id)
        if not doc or doc.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, "文档不存在")

        # 未成功入库的文档没有切片，直接返回空页
        if doc.vector_status != "indexed":
            return {"items": [], "total": 0, "page": page, "page_size": page_size}

        rows = get_milvus_client().list_chunks(doc.doc_id)
        start = (page - 1) * page_size
        items = [AiDocChunkOut(**row) for row in rows[start:start + page_size]]
        return {
            "items": items,
            "total": len(rows),
            "page": page,
            "page_size": page_size,
        }

    # ---------- 启用 / 禁用 ----------

    async def toggle_enabled(self, doc_row_id: int, enabled: bool) -> None:
        doc = await AiDocRepository.get_by_id(self.db, doc_row_id)
        if not doc or doc.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, "文档不存在")
        await AiDocRepository.update_status(self.db, doc_row_id, vector_status=doc.vector_status, enabled=enabled)
        await self.db.commit()

    # ---------- 删除 ----------

    async def delete(self, doc_row_id: int) -> None:
        doc = await AiDocRepository.get_by_id(self.db, doc_row_id)
        if not doc or doc.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, "文档不存在")

        # 先删 Milvus 切片
        get_milvus_client().delete_by_doc_id(doc.doc_id)

        # MySQL 软删
        await AiDocRepository.soft_delete(self.db, doc_row_id)
        await self.db.commit()
