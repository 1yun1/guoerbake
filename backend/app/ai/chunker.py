"""文本切分器：纯文本 → chunks。

使用 LangChain RecursiveCharacterTextSplitter（已在 requirements.txt）。
递归按 \n\n → \n → 空格 → "" 的顺序切，尽量保留段落结构。
"""
from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.config import settings


def split_text(text: str) -> list[str]:
    if not text or not text.strip():
        return []

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.CHUNK_SIZE,
        chunk_overlap=settings.CHUNK_OVERLAP,
        separators=["\n\n", "\n", "。", "；", "，", " ", ""],
    )
    return splitter.split_text(text)
