"""用户管理 Service：merchant 白名单开关、简单列表。"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizException, ErrCode
from app.repositories.user import UserRepository
from app.schemas.user import MerchantWhitelistUpdate


class UserService:
    @staticmethod
    async def page(db: AsyncSession, *, page: int, page_size: int, role: str | None = None):
        return await UserRepository.page(db, page=page, page_size=page_size, role=role)

    @staticmethod
    async def get(db: AsyncSession, user_id: int):
        obj = await UserRepository.get_by_id(db, user_id)
        if not obj or obj.is_deleted:
            raise BizException(ErrCode.NOT_FOUND, f"用户 {user_id} 不存在")
        return obj

    @staticmethod
    async def set_merchant_whitelist(
        db: AsyncSession, user_id: int, body: MerchantWhitelistUpdate
    ):
        obj = await UserService.get(db, user_id)

        # 白名单开关
        patch = {"is_merchant_whitelisted": body.is_merchant_whitelisted}
        # 若带 role_override 则覆盖（用于快速把 buyer 提升为 merchant）
        if body.role_override:
            if body.role_override not in AuthService.VALID_ROLES:
                raise BizException(ErrCode.BAD_REQUEST, f"role 非法：{body.role_override}")
            patch["role"] = body.role_override
        else:
            # 默认规则：白名单开 → 自动切 merchant；关闭 → 回 buyer
            patch["role"] = "merchant" if body.is_merchant_whitelisted else "buyer"

        updated = await UserRepository.update(db, user_id, **patch)
        return updated


# 为了复用 VALID_ROLES 常量，这里 import 一下（循环依赖通过延迟调用规避）
from app.services.auth import AuthService  # noqa: E402
