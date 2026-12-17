"""协议 / 政策页面 schemas。四类固定 key：terms_of_service / privacy_policy / refund_policy / allergen_warning。"""
from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class AgreementUpsert(BaseModel):
    """后台 upsert 单个协议。四个固定 key 覆盖更新。"""
    title: str
    content_rich_text: str


class AgreementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    agreement_key: str
    title: str
    content_rich_text: str
    version: int
    created_at: datetime | None = None
    updated_at: datetime | None = None
