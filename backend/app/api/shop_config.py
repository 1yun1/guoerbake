"""店铺配置 + 协议政策路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.deps import require_roles
from app.db.session import AsyncSession, get_db
from app.core.response import BaseResponse, ok
from app.schemas.agreement import AgreementOut, AgreementUpsert
from app.schemas.shop_config import ShopConfigOut, ShopConfigUpsert
from app.services.shop_config import AgreementService, ShopConfigService

router = APIRouter(tags=["店铺 ShopConfig / 协议 Agreement"])


# --------------------- 店铺配置 ---------------------

@router.get(
    "/shop-config",
    response_model=BaseResponse[ShopConfigOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：读取店铺配置（单行）",
)
async def get_config(db: AsyncSession = Depends(get_db)):
    return ok(await ShopConfigService.get(db))


@router.put(
    "/shop-config",
    response_model=BaseResponse[ShopConfigOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：upsert 店铺配置（单行）",
)
async def upsert_config(body: ShopConfigUpsert, db: AsyncSession = Depends(get_db)):
    return ok(await ShopConfigService.upsert(db, body))


# --------------------- 协议政策 ---------------------

@router.get(
    "/agreements",
    response_model=BaseResponse[list[AgreementOut]],
    summary="公开：已配置的四类协议列表（匿名可读）",
)
async def list_agreements(db: AsyncSession = Depends(get_db)):
    return ok(await AgreementService.list(db))


@router.get(
    "/agreements/{key}",
    response_model=BaseResponse[AgreementOut],
    summary="公开：按 key 取单个协议",
)
async def get_agreement(key: str, db: AsyncSession = Depends(get_db)):
    return ok(await AgreementService.get_by_key(db, key))


@router.put(
    "/agreements/{key}",
    response_model=BaseResponse[AgreementOut],
    dependencies=[Depends(require_roles("merchant", "admin"))],
    summary="后台：upsert 单个协议（仅允许 terms_of_service / privacy_policy / refund_policy / allergen_warning）",
)
async def upsert_agreement(key: str, body: AgreementUpsert, db: AsyncSession = Depends(get_db)):
    return ok(await AgreementService.upsert(db, key, body))
