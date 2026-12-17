"""
店铺配置单行 upsert + 协议政策四类固定 key。
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.repositories.shop_config import AgreementRepository, ShopConfigRepository
from app.schemas.agreement import AgreementUpsert
from app.schemas.shop_config import ShopConfigUpsert

# README 要求的四个固定 key，其他一律拒绝
AGREEMENT_ALLOWED_KEYS = {
    "terms_of_service",   # 用户服务协议
    "privacy_policy",     # 隐私政策
    "refund_policy",      # 退改政策
    "allergen_warning",   # 过敏风险说明
}


class ShopConfigService:
    @staticmethod
    async def get(db: AsyncSession):
        obj = await ShopConfigRepository.get_single(db)
        if obj is None:
            # 初始化一行默认配置，避免前端拿到 null
            obj = await ShopConfigRepository.upsert(
                db,
                shop_name="果儿食光小集",
                business_hours={"weekdays": [1, 2, 3, 4, 5, 6, 7], "ranges": [{"start": "09:00", "end": "20:00"}]},
                order_cutoff_time="18:00",
                delivery_rules={"mode": "radius", "radius_km": 5, "base_fee": 8, "free_threshold": 100},
                pickup_points=[],
                order_timeout_seconds=15 * 60,
                deposit_enabled=False,
                deposit_ratio=0.3,
            )
        return obj

    @staticmethod
    async def upsert(db: AsyncSession, body: ShopConfigUpsert):
        return await ShopConfigRepository.upsert(db, **body.model_dump(exclude_unset=True))


class AgreementService:
    @staticmethod
    async def list(db: AsyncSession):
        return await AgreementRepository.list_all(db)

    @staticmethod
    async def get_by_key(db: AsyncSession, key: str):
        if key not in AGREEMENT_ALLOWED_KEYS:
            from app.core.exceptions import BizException, ErrCode
            raise BizException(ErrCode.BAD_REQUEST, f"agreement_key 非法：{key}，仅允许 {sorted(AGREEMENT_ALLOWED_KEYS)}")
        obj = await AgreementRepository.get_by_key(db, key)
        if not obj:
            from app.core.exceptions import BizException, ErrCode
            raise BizException(ErrCode.NOT_FOUND, f"协议 {key} 未配置")
        return obj

    @staticmethod
    async def upsert(db: AsyncSession, key: str, body: AgreementUpsert):
        if key not in AGREEMENT_ALLOWED_KEYS:
            from app.core.exceptions import BizException, ErrCode
            raise BizException(ErrCode.BAD_REQUEST, f"agreement_key 非法：{key}，仅允许 {sorted(AGREEMENT_ALLOWED_KEYS)}")
        return await AgreementRepository.upsert(db, key, body.title, body.content_rich_text)
