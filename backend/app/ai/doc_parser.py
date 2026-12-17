"""文档解析器：上传文件 → 纯文本。

支持类型（doc_type 与 MySQL ai_doc.doc_type 对应）：
- docx   ：python-docx
- md     ：markdown + beautifulsoup4 去标签
- txt    ：直接 utf-8
- pdf    ：pypdf
- manual ：前端粘贴文本（不走文件）

不依赖 Unstructured（大体积），只用 requirements.txt 已有的库。
"""
from __future__ import annotations

import io
import os
from typing import Tuple

from loguru import logger


class DocParseError(Exception):
    """文档解析失败。"""


async def parse_file(filename: str, file_bytes: bytes) -> Tuple[str, str]:
    """
    统一入口：返回 (doc_type, pure_text)。

    :param filename: 原始文件名（用于推断 doc_type）
    :param file_bytes: 文件二进制
    :return: (doc_type, 纯文本)
    """
    ext = os.path.splitext(filename)[1].lower().lstrip(".")

    if ext in ("docx",):
        return "docx", _parse_docx(file_bytes)
    if ext in ("md", "markdown"):
        return "md", _parse_md(file_bytes)
    if ext in ("txt", "text"):
        return "txt", _parse_txt(file_bytes)
    if ext in ("pdf",):
        return "pdf", _parse_pdf(file_bytes)

    raise DocParseError(f"不支持的文件类型：{ext or '(无扩展名)'}，支持 docx / md / txt / pdf")


def parse_manual(text: str) -> Tuple[str, str]:
    """手动粘贴文本（doc_type=manual）。"""
    if not text or not text.strip():
        raise DocParseError("手动文本不能为空")
    return "manual", text.strip()


# ---------- docx ----------

def _parse_docx(data: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(data))
    parts = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            row_texts = [cell.text.strip() for cell in row.cells]
            parts.append(" | ".join(row_texts))
    return "\n".join(parts)


# ---------- markdown ----------

def _parse_md(data: bytes) -> str:
    import markdown
    from bs4 import BeautifulSoup

    md_str = data.decode("utf-8", errors="ignore")
    html = markdown.markdown(md_str)
    soup = BeautifulSoup(html, "html.parser")
    return soup.get_text(separator="\n", strip=True)


# ---------- txt ----------

def _parse_txt(data: bytes) -> str:
    return data.decode("utf-8", errors="ignore").strip()


# ---------- pdf ----------

def _parse_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as e:
        raise DocParseError(f"PDF 解析失败：{e}")

    pages: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            pages.append(text.strip())
    if not pages:
        raise DocParseError("PDF 未提取到任何文本内容（可能为纯扫描件图片）")
    return "\n\n".join(pages)
