"""知识库文档管理接口（商家 / 管理员后台）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles, CurrentUser
from app.core.response import BaseResponse, ok
from app.db.session import get_db
from app.schemas.kb import AiDocOut, AiDocToggleIn, ManualDocCreate
from app.services.kb import KBService

router = APIRouter(tags=["知识库 RAG"])


@router.post(
    "/kb/documents/upload",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="上传文档并自动入库（解析 → 切分 → 向量化 → Milvus）",
)
async def upload_document(
    file: UploadFile = File(..., description="支持 docx / md / txt / pdf，≤ 10MB"),
    title: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = KBService(db)
    data = await svc.upload_file(file=file, title=title)
    return ok(data)


@router.post(
    "/kb/documents/manual",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="手动粘贴文本入库",
)
async def create_manual_document(
    body: ManualDocCreate,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = KBService(db)
    data = await svc.create_manual(title=body.title, content=body.content)
    return ok(data)


@router.get(
    "/kb/documents",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="知识库文档列表",
)
async def list_documents(
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = KBService(db)
    data = await svc.list_docs()
    return ok(data)


@router.get(
    "/kb/documents/{doc_id}",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="知识库文档详情",
)
async def get_document(
    doc_id: int,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = KBService(db)
    data = await svc.get_doc(doc_row_id=doc_id)
    return ok(data)


@router.get(
    "/kb/documents/{doc_id}/chunks",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="文档向量切片分页列表（只读，来自 Milvus）",
)
async def list_document_chunks(
    doc_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = KBService(db)
    data = await svc.list_chunks(doc_row_id=doc_id, page=page, page_size=page_size)
    return ok(data)


@router.put(
    "/kb/documents/{doc_id}/toggle",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="启用 / 禁用文档（禁用后 RAG 不再召回该文档）",
)
async def toggle_document(
    doc_id: int,
    body: AiDocToggleIn,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = KBService(db)
    await svc.toggle_enabled(doc_row_id=doc_id, enabled=body.enabled)
    return ok(True)


@router.delete(
    "/kb/documents/{doc_id}",
    response_model=BaseResponse,
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="删除文档（同时清理 Milvus 切片 + MySQL 软删）",
)
async def delete_document(
    doc_id: int,
    db: AsyncSession = Depends(get_db),
) -> BaseResponse:
    svc = KBService(db)
    await svc.delete(doc_row_id=doc_id)
    return ok(True)
