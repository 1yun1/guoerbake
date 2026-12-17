"""
认证 Service。
  - 买家 / 商家登录：wx.login code → code2session → openid → 查/建 user → 发 JWT
  - PC 后台管理员登录：username + password → 查 user → bcrypt 验密码 → 发 JWT
  - Redis 会话：login:session:<token> 存 active 标记，登出时 DEL（简易 token 黑名单）
  - 商家登录额外校验 is_merchant_whitelisted 白名单
  - code2session 真实调用走 integrations 模块（尚未写），本服务先留 _mock_wx_code2session fallback
"""
from __future__ import annotations

import secrets
import time

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BizException, ErrCode
from app.core.security import create_access_token, verify_password
from app.redis.redis_client import RedisService, get_redis
from app.repositories.user import UserRepository
from app.schemas.auth import AdminPasswordLoginIn, LoginOut, WxLoginIn

# Redis session key
_SESSION_KEY = "auth:session:{token}"

# 进程内 token 黑名单：Redis 不可用时的降级方案（单 worker 生效，重启清空）
_LOCAL_REVOKED: dict[str, float] = {}


async def _wx_code2session(code: str) -> dict:
    """
    调微信 code2session 接口换 openid + session_key + unionid。
    integrations/wx.py 实现后这里改成 await WxClient.code2session(code)。
    当前 mock：code 直接当 openid 用（以 mock_ 开头时），便于本地联调。
    """
    # 临时实现：以 mock_ 开头直接返回（便于本地无微信环境测试）
    # 真实实现（integrations 模块完成后启用）：
    #   url = f"https://api.weixin.qq.com/sns/jscode2session?appid={WX_APPID}&secret={WX_APPSECRET}&js_code={code}&grant_type=authorization_code"
    #   resp = await httpx.get(url); data = resp.json()
    #   失败抛 BizException(ErrCode.BAD_REQUEST, "code2session 失败")
    return {
        "openid": code if not code.startswith("mock_") else code,
        "session_key": secrets.token_hex(16),
        "unionid": None,
    }


class AuthService:
    VALID_ROLES = {"buyer", "merchant", "admin"}

    @staticmethod
    async def login(
        db: AsyncSession,
        *,
        body: WxLoginIn,
        role: str,
        enforce_whitelist: bool = False,
    ) -> LoginOut:
        """
        通用登录入口。
          - role=buyer: 买家登录
          - role=merchant: 商家登录，强制 enforce_whitelist 白名单校验
          - role=admin: 管理员（暂时走同一路径，后续可能独立密码登录）
        """
        if role not in AuthService.VALID_ROLES:
            raise BizException(ErrCode.BAD_REQUEST, f"role 非法：{role}")

        # 1. code2session 换 openid
        session = await _wx_code2session(body.code)
        openid = session.get("openid")
        if not openid:
            raise BizException(ErrCode.BAD_REQUEST, "微信登录失败：未取到 openid")

        # 2. 查 / 建 user
        user = await UserRepository.get_by_openid(db, openid)
        if user is None:
            # 新用户：第一次登录时 role 按前端请求；商家白名单默认 false
            user = await UserRepository.create(
                db,
                openid=openid,
                unionid=session.get("unionid"),
                session_key=session.get("session_key"),
                role=role,
                nickname=body.nickname,
                avatar_url=body.avatar_url,
            )
        else:
            # 老用户：把最新 session_key 回写（微信要求每次 code2session 都更新）
            await UserRepository.update(
                db,
                user.id,
                session_key=session.get("session_key"),
                unionid=session.get("unionid") or user.unionid,
                nickname=body.nickname if body.nickname else user.nickname,
                avatar_url=body.avatar_url if body.avatar_url else user.avatar_url,
            )

        # 3. 商家必须过白名单
        if enforce_whitelist and not user.is_merchant_whitelisted:
            raise BizException(
                ErrCode.FORBIDDEN,
                "账号未被加入商家白名单，请联系管理员",
            )

        # 4. 发 JWT（payload: openid + role + user_id + unionid）
        jwt_token = create_access_token(
            sub=user.openid,
            role=user.role,
            extra={"uid": user.id, "unionid": user.unionid},
        )

        # 5. Redis 会话登记（简易 token 黑名单，登出时 DEL）
        #    Redis 不可用时降级：不阻止登录成功，仅后续登出时无法拉黑
        try:
            redis = get_redis()
            await redis.setex(
                _SESSION_KEY.format(token=jwt_token),
                settings.ACCESS_TOKEN_EXPIRE_SECONDS,
                "1",
            )
        except Exception as e:
            logger.warning(f"[auth] Redis 会话登记失败（已降级）：{e}")

        return LoginOut(
            token=jwt_token,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_SECONDS,
            id=user.id,
            openid=user.openid,
            role=user.role,
            nickname=user.nickname,
            avatar_url=user.avatar_url,
        )

    @staticmethod
    async def logout(token: str) -> None:
        """登出：Redis 删除会话键 + 进程内黑名单兜底（Redis 不可用也能失效）。"""
        _LOCAL_REVOKED[token] = time.time() + settings.ACCESS_TOKEN_EXPIRE_SECONDS
        try:
            redis = get_redis()
            await redis.delete(_SESSION_KEY.format(token=token))
        except Exception as e:
            logger.warning(f"[auth] Redis 登出会话删除失败（已降级为进程内黑名单）：{e}")

    @staticmethod
    async def is_token_active(token: str) -> bool:
        """判断 token 是否仍有效：先查进程内黑名单，再查 Redis 会话。"""
        expire_at = _LOCAL_REVOKED.get(token)
        if expire_at is not None:
            if expire_at > time.time():
                return False
            _LOCAL_REVOKED.pop(token, None)

        try:
            redis = get_redis()
            return bool(await redis.exists(_SESSION_KEY.format(token=token)))
        except Exception:
            # Redis 不可用：无本地黑名单记录即视为有效（降级放行）
            return True

    # ---------- PC 后台管理员账号密码登录 ----------

    @staticmethod
    async def admin_password_login(
        db: AsyncSession,
        *,
        body: AdminPasswordLoginIn,
    ) -> LoginOut:
        """
        PC 管理后台管理员账号密码登录。
          1. 按 username 查 user
          2. 校验 user.role == 'admin'（非 admin 不允许账号密码登录）
          3. bcrypt 验密码
          4. 发 JWT + Redis 会话登记
        """
        user = await UserRepository.get_by_username(db, body.username)
        if user is None:
            # 用户名不存在：统一返回"用户名或密码错误"，不暴露具体原因
            raise BizException(ErrCode.BAD_REQUEST, "用户名或密码错误")

        if user.role != "admin":
            # 非 admin 角色不允许账号密码登录
            raise BizException(ErrCode.BAD_REQUEST, "用户名或密码错误")

        if not user.password_hash:
            # 该 admin 账号未设置密码（可能是通过微信 mock 创建的）
            raise BizException(ErrCode.BAD_REQUEST, "该账号未设置密码，请联系系统管理员")

        if not verify_password(body.password, user.password_hash):
            raise BizException(ErrCode.BAD_REQUEST, "用户名或密码错误")

        # 发 JWT
        jwt_token = create_access_token(
            sub=user.openid,
            role=user.role,
            extra={"uid": user.id, "unionid": user.unionid},
        )

        # Redis 会话登记（简易 token 黑名单），Redis 不可用时降级
        try:
            redis = get_redis()
            await redis.setex(
                _SESSION_KEY.format(token=jwt_token),
                settings.ACCESS_TOKEN_EXPIRE_SECONDS,
                "1",
            )
        except Exception as e:
            logger.warning(f"[auth] admin 登录 Redis 会话登记失败（已降级）：{e}")

        return LoginOut(
            token=jwt_token,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_SECONDS,
            id=user.id,
            openid=user.openid,
            role=user.role,
            nickname=user.nickname,
            avatar_url=user.avatar_url,
        )
