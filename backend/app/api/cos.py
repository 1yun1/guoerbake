"""COS 文件上传 API（Tag: COS Upload）。

⚠️ 已移除匿名上传，所有路由**必须**鉴权。
区分两类 folder：
  - goods    商家商品图   — 仅 merchant/admin 可上传
  - aftersale 售后凭证图 — buyer/merchant/admin 均可上传

存储策略：
  - DB 只存 COS key（短路径，~40 字符，永不失效）
  - 商品详情返回时 Service 层自动把 key presign 成临时 URL
  - 上传前 MD5 去重，相同文件不再重复上传
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, ConfigDict

from app.core.deps import get_current_user, require_roles
from app.core.exceptions import BizException, ErrCode
from app.core.response import BaseResponse, ok
from app.integrations.cos_client import (
    CosUploadError,
    build_image_key,
    compute_md5,
    get_cos_client,
    validate_image,
)

router = APIRouter(tags=["COS Upload"])


ALLOWED_FOLDERS = {"goods", "aftersale"}

FOLDER_ROLES: dict[str, tuple[str, ...]] = {
    "goods": ("merchant", "admin"),       # 商家商品图
    "aftersale": ("buyer", "merchant", "admin"),  # 售后凭证（买家提交售后时也要上传）
}


class ImageUploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    key: str                        # COS 对象 key（存 DB 用这个）
    url: str | None = None          # 可选：上传后短暂可用的签名 URL（1h），前端可直接用
    is_new_upload: bool = True      # 这次是新上传还是命中 MD5 去重
    size: int
    content_type: str
    filename: str
    folder: str


class PresignOut(BaseModel):
    key: str
    url: str
    expire_seconds: int


@router.post("/cos/upload/goods", response_model=BaseResponse[ImageUploadOut])
async def upload_goods_image(
    file: UploadFile = File(...),
    _=Depends(require_roles("merchant", "admin")),
) -> BaseResponse[ImageUploadOut]:
    """商家/管理员上传商品图，folder=goods。"""
    return ok(await _do_upload(file, "goods"))


@router.post("/cos/upload/aftersale", response_model=BaseResponse[ImageUploadOut])
async def upload_aftersale_evidence(
    file: UploadFile = File(...),
    _=Depends(get_current_user),  # buyer / merchant / admin 都可以
) -> BaseResponse[ImageUploadOut]:
    """买家/商家/管理员上传售后凭证图，folder=aftersale。"""
    return ok(await _do_upload(file, "aftersale"))


@router.get("/cos/presign", response_model=BaseResponse[PresignOut])
async def get_presigned_url(
    key: str,
    expire_seconds: int = 3600,
    _=Depends(get_current_user),
) -> BaseResponse[PresignOut]:
    """
    给已上传的 COS key 生成临时访问签名 URL。
    
    前端展示图片时再调这个接口拿签名（签名会过期，不应该长期存 DB）。
    expire_seconds 上限 86400（24 小时）。
    """
    cos = get_cos_client()
    if not cos.available:
        raise BizException(ErrCode.INTERNAL_ERROR, "COS 未配置")

    safe_key = key.strip().lstrip("/")
    if not safe_key:
        raise BizException(ErrCode.BAD_REQUEST, "key 不能为空")

    capped = min(max(60, expire_seconds), 86400)
    try:
        url = cos.get_presigned_url(safe_key, expire_seconds=capped)
    except CosUploadError as e:
        raise BizException(ErrCode.INTERNAL_ERROR, str(e))

    return ok(PresignOut(key=safe_key, url=url, expire_seconds=capped))


async def _do_upload(file: UploadFile, folder: str) -> ImageUploadOut:
    """内部共享逻辑：读文件 → 校验 → 算 MD5 → 生成去重 key → 上传（或跳过）→ 返回。"""
    if folder not in ALLOWED_FOLDERS:
        raise BizException(ErrCode.BAD_REQUEST, f"不支持的 folder：{folder}")

    cos = get_cos_client()
    if not cos.available:
        raise BizException(ErrCode.INTERNAL_ERROR, "COS 未配置，无法上传")

    filename = file.filename or "unnamed"
    content_type = file.content_type or "application/octet-stream"
    body = await file.read()
    size = len(body)

    # 双重校验（CosUploadError → 400 BAD_REQUEST，不冒泡到 500）
    try:
        validate_image(size, filename, content_type)
    except CosUploadError as e:
        raise BizException(ErrCode.BAD_REQUEST, str(e), http_status=400)

    # 算 MD5 → 生成去重 key（天然相同文件同 key）
    md5_hex = compute_md5(body)
    key = build_image_key(filename, folder=folder, md5_hex=md5_hex)

    # 上传（skip_if_exists=True，已存在直接跳过）
    try:
        key, is_new = cos.upload_bytes(key, body, content_type=content_type, skip_if_exists=True)
    except CosUploadError as e:
        raise BizException(ErrCode.INTERNAL_ERROR, str(e))

    # 返回签名 URL 给前端临时展示（前端最终存 key，不存 url）
    url = None
    try:
        url = cos.get_presigned_url(key, expire_seconds=3600)
    except CosUploadError:
        pass  # presign 失败不影响上传主流程

    return ImageUploadOut(
        key=key,
        url=url,
        is_new_upload=is_new,
        size=size,
        content_type=content_type,
        filename=filename,
        folder=folder,
    )
