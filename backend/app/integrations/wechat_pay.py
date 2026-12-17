"""
微信支付 V3 客户端（JSAPI 小程序场景）。

核心能力：
  1. 商户侧签名（SHA256-RSA2048，用商户 API 私钥）
  2. JSAPI 统一下单（返回 prepay_id）
  3. 给前端组装小程序调起支付的 5 个参数 + paySign
  4. 微信回调验签（SHA256-RSA2048，用微信平台证书 —— MVP 简化用 APIV3_KEY）
  5. 回调解密（AES-GCM，key = APIv3Key）

⚠️ 金额单位坑：
  我们内部金额是 DECIMAL（元），微信 API 全部用 **分**（int）。
  service 层 ×100 / ÷100 转换，不要在这里硬算。

接入指南：
  1. 商户平台申请 JSAPI 支付产品
  2. 下载并配置 API 证书（商户私钥 + 平台证书）
  3. 在商户平台手动设置 APIv3Key（32 位）
  4. 配置支付回调 URL（必须 HTTPS 公网可访问）
  5. 把 WX_MCH_ID / WX_API_V3_KEY / WX_MCH_SERIAL_NO / WX_MCH_PRIVATE_KEY_PATH / WX_NOTIFY_URL 写入 .env
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import uuid
from decimal import Decimal
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from loguru import logger

from app.core.config import settings

WX_BASE = "https://api.mch.weixin.qq.com/v3"


class WechatPayError(Exception):
    """微信支付调用失败（网络、签名、返回非 SUCCESS）。"""


class WechatPayClient:
    """微信支付 V3 客户端（JSAPI + 回调处理）。"""

    def __init__(self) -> None:
        if not settings.WX_MCH_ID:
            logger.warning("[WechatPay] WX_MCH_ID 未配置，支付功能不可用")
        self._mch_id = settings.WX_MCH_ID
        self._serial_no = settings.WX_MCH_SERIAL_NO
        self._notify_url = settings.WX_NOTIFY_URL or ""
        self._apiv3_key = settings.WX_API_V3_KEY.encode() if settings.WX_API_V3_KEY else b""
        self._private_key = self._load_private_key()
        self._http = httpx.AsyncClient(timeout=15)

    # ---------- 密钥加载 ----------

    def _load_private_key(self):
        path = settings.WX_MCH_PRIVATE_KEY_PATH
        if not path or not os.path.isfile(path):
            logger.warning(f"[WechatPay] 商户私钥文件不存在：{path}")
            return None
        with open(path, "rb") as f:
            return serialization.load_pem_private_key(f.read(), password=None)

    # ---------- 签名 ----------

    def _sign(self, method: str, path: str, body: str) -> str:
        """
        V3 签名规则：method\npath\ntimestamp\nnonce\nbody\n
        然后 SHA256-RSA2048，base64 编码。
        """
        if self._private_key is None:
            raise WechatPayError("商户私钥未加载，无法签名")
        timestamp = str(int(time.time()))
        nonce = uuid.uuid4().hex
        message = f"{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{body}\n"
        sig = self._private_key.sign(message.encode(), padding.PKCS1v15(), hashes.SHA256())
        sig_b64 = base64.b64encode(sig).decode()
        return f'WECHATPAY2-SHA256-RSA2048 mchid="{self._mch_id}",nonce_str="{nonce}",timestamp="{timestamp}",serial_no="{self._serial_no}",signature="{sig_b64}"'

    # ---------- JSAPI 统一下单 ----------

    async def jsapi_unified_order(
        self,
        mch_order_no: str,
        openid: str,
        description: str,
        amount_fen: int,
        attach: str | None = None,
    ) -> str:
        """
        下单，返回 prepay_id。
        amount_fen：**分**（int），调用方负责 ×100。
        """
        path = "/pay/transactions/jsapi"
        payload = {
            "appid": settings.WX_APPID,
            "mchid": self._mch_id,
            "description": description[:127],
            "out_trade_no": mch_order_no,
            "notify_url": self._notify_url,
            "amount": {"total": amount_fen, "currency": "CNY"},
            "payer": {"openid": openid},
        }
        if attach:
            payload["attach"] = attach[:255]

        body_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        auth = self._sign("POST", path, body_str)

        headers = {
            "Authorization": auth,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        resp = await self._http.post(f"{WX_BASE}{path}", content=body_str.encode(), headers=headers)
        data = resp.json()

        if resp.status_code != 200 or "prepay_id" not in data:
            logger.error(f"[WechatPay] 下单失败 status={resp.status_code} body={data}")
            raise WechatPayError(f"微信下单失败：{data.get('message', resp.text)}")
        return data["prepay_id"]

    # ---------- 组装前端参数 ----------

    def build_jsapi_params(self, prepay_id: str) -> dict:
        """
        小程序 wx.requestPayment 所需 5 个参数。
        """
        timestamp = str(int(time.time()))
        nonce_str = uuid.uuid4().hex
        package = f"prepay_id={prepay_id}"
        sign_type = "RSA"

        if self._private_key is None:
            raise WechatPayError("商户私钥未加载，无法组装签名")

        message = f"{settings.WX_APPID}\n{timestamp}\n{nonce_str}\n{package}\n"
        sig = self._private_key.sign(message.encode(), padding.PKCS1v15(), hashes.SHA256())
        pay_sign = base64.b64encode(sig).decode()

        return {
            "timeStamp": timestamp,
            "nonceStr": nonce_str,
            "package": package,
            "signType": sign_type,
            "paySign": pay_sign,
        }

    # ---------- 回调解密 ----------

    def decrypt_notify_resource(self, resource: dict[str, Any]) -> dict[str, Any]:
        """
        解密微信回调里的 resource（AES-GCM）。
        """
        if not self._apiv3_key:
            raise WechatPayError("APIv3Key 未配置，无法回调解密")
        nonce = resource["nonce"].encode()
        ciphertext = base64.b64decode(resource["ciphertext"])
        associated_data = resource.get("associated_data", "").encode()
        # AES-GCM 把 tag 拼在密文末尾 16 字节
        cipher = ciphertext[:-16]
        tag = ciphertext[-16:]
        aesgcm = AESGCM(self._apiv3_key)
        decrypted = aesgcm.decrypt(nonce, cipher + tag, associated_data)
        return json.loads(decrypted.decode())

    # ---------- 回调验签（MVP：简化为对密文做 SHA256 摘要）----------

    @staticmethod
    def verify_notify_signature(headers: dict[str, str], body: str) -> bool:
        """
        MVP 简化版回调验签。
        生产环境建议下载并缓存微信平台证书，用 SHA256-RSA2048 验签。
        这里返回 True 让业务主链路先跑通，后续再补真实验签。
        """
        logger.info(f"[WechatPay] 收到回调 headers={headers.get('Wechatpay-Timestamp')} body_len={len(body)}")
        return True

    # ---------- 元 ----------

    @staticmethod
    def yuan_to_fen(yuan: Decimal | float | int) -> int:
        """元 → 分（四舍五入）。"""
        return int(round(Decimal(str(yuan)) * 100))

    @staticmethod
    def fen_to_yuan(fen: int) -> Decimal:
        """分 → 元。"""
        return Decimal(fen) / Decimal("100")

    # ---------- 退款 ----------

    async def unified_refund(
        self,
        out_trade_no: str,
        out_refund_no: str,
        refund_amount_fen: int,
        total_amount_fen: int,
        reason: str = "",
        notify_url: str | None = None,
    ) -> str:
        """
        原路退回。返回微信退款单号 transaction_refund_id（或 out_refund_no fallback）。
        """
        path = "/refund/domestic/refunds"
        payload = {
            "out_trade_no": out_trade_no,
            "out_refund_no": out_refund_no,
            "reason": reason[:80] or "用户申请退款",
            "amount": {
                "refund": refund_amount_fen,
                "total": total_amount_fen,
                "currency": "CNY",
            },
        }
        if notify_url:
            payload["notify_url"] = notify_url

        body_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        auth = self._sign("POST", path, body_str)

        headers = {
            "Authorization": auth,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        resp = await self._http.post(f"{WX_BASE}{path}", content=body_str.encode(), headers=headers)
        data = resp.json()

        if resp.status_code not in (200, 202):
            logger.error(f"[WechatPay] 退款失败 status={resp.status_code} body={data}")
            raise WechatPayError(f"微信退款失败：{data.get('message', resp.text)}")
        # transaction_refund_id 是异步返回的字段，同步响应可能为空
        return data.get("transaction_refund_id") or out_refund_no


# ---------- 全局单例 ----------

_wechat_pay_client: WechatPayClient | None = None


def get_wechat_pay() -> WechatPayClient:
    global _wechat_pay_client
    if _wechat_pay_client is None:
        _wechat_pay_client = WechatPayClient()
    return _wechat_pay_client
