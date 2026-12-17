"""
腾讯云 COS 客户端封装（私有桶）。

能力：
  1. upload_bytes / upload_fileobj   — 服务端直接上传（推荐，后端掌控权限）
  2. get_presigned_url               — 给已上传对象生成带签名的临时访问链接（私有桶必填）
  3. head_object                     — 检查对象是否存在（MD5 去重用）
  4. build_md5_key                   — 用文件 MD5 生成稳定的 COS key（天然去重）

⚠️ 安全红线：
  - SECRET_KEY 只在后端用，禁止下发给前端
  - 预签名 URL 有效期默认 3600s（1 小时），不要调太长
  - COS_CDN_DOMAIN 为空时走 bucket 默认域名，不为空时用 CDN 域名 + 签名

去重策略：
  - key 格式：{folder}/{md5[:2]}/{md5}.{ext} —— MD5 直接作为存储路径
  - 上传前 head_object 检查 key 是否已存在 → 存在直接返回，不再上传
  - 相同文件 = 相同 MD5 = 相同 key，天然去重
"""
from __future__ import annotations

import hashlib
import io
import mimetypes
import os
from datetime import timedelta
from typing import BinaryIO

from loguru import logger
from qcloud_cos import CosConfig, CosS3Client
from qcloud_cos.cos_exception import CosException

from app.core.config import settings


ALLOWED_IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "gif"}
ALLOWED_IMAGE_MIME = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024       # 5MB
DEFAULT_PRESIGN_TTL = 3600            # 1 小时


class CosUploadError(Exception):
    """COS 上传相关异常。"""


class CosClient:
    def __init__(self) -> None:
        if not settings.COS_SECRET_ID or not settings.COS_SECRET_KEY:
            logger.warning("[COS] SECRET_ID / SECRET_KEY 未配置，上传功能不可用")
            self._available = False
            return
        if not settings.COS_BUCKET or not settings.COS_REGION:
            logger.warning("[COS] BUCKET / REGION 未配置")
            self._available = False
            return

        try:
            config = CosConfig(
                Region=settings.COS_REGION,
                SecretId=settings.COS_SECRET_ID,
                SecretKey=settings.COS_SECRET_KEY,
            )
            self._client = CosS3Client(config)
            self._available = True
        except Exception as e:
            logger.error(f"[COS] 客户端初始化失败：{e}")
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    @property
    def bucket(self) -> str:
        return settings.COS_BUCKET

    # ---------- 对象存在性检查 ----------

    def head_object(self, key: str) -> bool:
        """检查 COS 上指定 key 的对象是否存在（MD5 去重核心）。"""
        if not self._available:
            return False
        try:
            self._client.head_object(Bucket=self.bucket, Key=key)
            return True
        except CosException as e:
            # 404 = 不存在，其他错误记日志但返回 False 让调用方决定是否继续
            code = getattr(e, "code", "")
            if "NoSuchResource" in str(e) or "404" in str(e) or code == "NoSuchResource":
                return False
            logger.warning(f"[COS] head_object 异常 key={key}：{e}")
            return False
        except Exception as e:
            logger.warning(f"[COS] head_object 未知异常 key={key}：{e}")
            return False

    # ---------- 上传（支持 MD5 去重） ----------

    def upload_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str | None = None,
        skip_if_exists: bool = True,
    ) -> tuple[str, bool]:
        """
        上传字节，返回 (key, 是否新上传)。

        skip_if_exists=True 时先 head_object，已存在则跳过上传直接返回 (key, False)。
        """
        if not self._available:
            raise CosUploadError("COS 未配置")

        if skip_if_exists and self.head_object(key):
            logger.debug(f"[COS] 对象已存在，跳过上传 key={key}")
            return key, False

        if content_type is None:
            content_type = mimetypes.guess_type(key)[0] or "application/octet-stream"
        try:
            self._client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
            return key, True
        except CosException as e:
            logger.error(f"[COS] put_object 失败 key={key}：{e}")
            raise CosUploadError(f"上传失败：{e}") from e

    def upload_fileobj(
        self,
        key: str,
        fileobj: BinaryIO,
        *,
        content_type: str | None = None,
        skip_if_exists: bool = True,
    ) -> tuple[str, bool]:
        """上传文件流，返回 (key, 是否新上传)。"""
        if not self._available:
            raise CosUploadError("COS 未配置")

        if skip_if_exists and self.head_object(key):
            logger.debug(f"[COS] 对象已存在，跳过上传 key={key}")
            return key, False

        if content_type is None:
            content_type = mimetypes.guess_type(key)[0] or "application/octet-stream"
        try:
            self._client.upload_fileobj(
                Bucket=self.bucket,
                Key=key,
                Fileobj=fileobj,
                ContentType=content_type,
            )
            return key, True
        except CosException as e:
            logger.error(f"[COS] upload_fileobj 失败 key={key}：{e}")
            raise CosUploadError(f"上传失败：{e}") from e

    # ---------- 签名 URL ----------

    def get_presigned_url(
        self,
        key: str,
        *,
        expire_seconds: int = DEFAULT_PRESIGN_TTL,
    ) -> str:
        """
        私有桶：给已上传的对象生成带签名的临时访问链接。

        ⚠️ qcloud_cos CosS3Client.get_presigned_url 参数名是 `Expired`，类型是 **int（秒）**。
        """
        if not self._available:
            raise CosUploadError("COS 未配置")
        try:
            resp = self._client.get_presigned_url(
                Bucket=self.bucket,
                Key=key,
                Method="GET",
                Expired=int(expire_seconds),
            )
            return resp
        except CosException as e:
            logger.error(f"[COS] get_presigned_url 失败 key={key}：{e}")
            raise CosUploadError(f"生成签名 URL 失败：{e}") from e

    def maybe_presign(self, key_or_url: str, *, expire_seconds: int = DEFAULT_PRESIGN_TTL) -> str:
        """
        智能签名：
          - COS 签名 URL 且未过期 → 原样返回
          - COS 签名 URL 但已过期 → 自动重签
          - COS key（不以 http 开头） → 自动 presign
          - 其他 http URL（CDN / 外部图床）→ 原样返回
        """
        if not key_or_url:
            return key_or_url
        if key_or_url.startswith("http://") or key_or_url.startswith("https://"):
            # 先判断是不是 COS 签名 URL
            import urllib.parse
            parsed = urllib.parse.urlparse(key_or_url)
            qs = urllib.parse.parse_qs(parsed.query)
            sign_time = qs.get("q-sign-time", [None])[0]
            if sign_time:
                # COS 签名 URL，检查是否过期
                try:
                    end_ts = int(sign_time.split(";")[1])  # 1797426163;1797429823 → 取后半
                    import time as _t
                    if _t.time() < end_ts - 60:  # 留 60s 余量
                        return key_or_url  # 未过期，直接返回
                    # 过期了 → 从签名 URL 里提取 COS key 重新签
                    cos_key = self._extract_cos_key(key_or_url)
                    if cos_key and self._available:
                        return self.get_presigned_url(cos_key, expire_seconds=expire_seconds)
                    return key_or_url  # 提取失败或 COS 不可用，原样返回（前端会显示"加载失败"）
                except Exception:
                    return key_or_url  # 解析失败直接返回
            # 非 COS 签名的 http URL → 原样返回
            return key_or_url
        # 不是 http 开头 → 当作 COS key
        if not self._available:
            return key_or_url
        try:
            return self.get_presigned_url(key_or_url, expire_seconds=expire_seconds)
        except Exception as e:
            logger.warning(f"[COS] maybe_presign 失败 key={key_or_url}：{e}")
            return key_or_url

    @staticmethod
    def _extract_cos_key(signed_url: str) -> str | None:
        """从 COS 签名 URL 中提取 object key。
        形如 https://bucket.cos.region.myqcloud.com/path/to/file.jpg?... → path/to/file.jpg
        """
        try:
            import urllib.parse
            parsed = urllib.parse.urlparse(signed_url)
            # path 以 / 开头，去掉开头的 /
            return parsed.path.lstrip("/") or None
        except Exception:
            return None


# ---------- 全局单例 ----------

_cos_client: CosClient | None = None


def get_cos_client() -> CosClient:
    global _cos_client
    if _cos_client is None:
        _cos_client = CosClient()
    return _cos_client


# ---------- 工具函数 ----------

def compute_md5(data: bytes | BinaryIO) -> str:
    """计算字节或文件流的 MD5 hex（32 位小写）。"""
    h = hashlib.md5()
    if isinstance(data, bytes):
        h.update(data)
    else:
        for chunk in iter(lambda: data.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_image_key(
    original_filename: str,
    folder: str = "images",
    *,
    md5_hex: str | None = None,
) -> str:
    """
    生成稳定的 COS 对象 key。

    去重版格式：{folder}/{md5[:2]}/{md5}.{ext}
      - 前 2 位 MD5 当目录（256 个目录，每目录平均 N/256 个文件）
      - 完整 MD5 当文件名 → 天然去重
      - 相同文件 = 相同 MD5 = 相同 key

    md5_hex 为空时退化到随机 UUID（保留兼容性），但强烈建议传入 md5。
    """
    ext = os.path.splitext(original_filename)[1].lower().lstrip(".") or "bin"
    if ext not in ALLOWED_IMAGE_EXT:
        ext = "jpg"

    if md5_hex:
        prefix = md5_hex[:2]
        return f"{folder}/{prefix}/{md5_hex}.{ext}"

    import uuid
    return f"{folder}/nohash/{uuid.uuid4().hex}.{ext}"


def validate_image(size_bytes: int, filename: str, mime_type: str | None = None) -> None:
    """
    校验图片大小 + MIME / 扩展名。失败抛 CosUploadError。

    - size 不超过 5MB
    - 扩展名在 {jpg, jpeg, png, webp, gif}
    - MIME 也命中白名单（双重校验）
    """
    if size_bytes <= 0:
        raise CosUploadError("文件为空")
    if size_bytes > MAX_IMAGE_SIZE:
        raise CosUploadError(f"图片大小超过限制（{MAX_IMAGE_SIZE // 1024 // 1024}MB）")

    ext = os.path.splitext(filename)[1].lower().lstrip(".")
    if ext and ext not in ALLOWED_IMAGE_EXT:
        raise CosUploadError(f"不支持的图片格式 .{ext}，允许：{sorted(ALLOWED_IMAGE_EXT)}")

    if mime_type and mime_type not in ALLOWED_IMAGE_MIME:
        raise CosUploadError(f"不支持的 MIME 类型 {mime_type}")
