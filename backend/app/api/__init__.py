# 路由注册点：所有业务 router 在此 import，main.py 统一 include

from app.api.agent import router as agent_router
from app.api.agent_aftersale import router as agent_aftersale_router
from app.api.aftersale import router as aftersale_router
from app.api.auth import router as auth_router
from app.api.category import router as category_router
from app.api.chat import router as chat_router
from app.api.combo import router as combo_router
from app.api.coupon import router as coupon_router
from app.api.cos import router as cos_router
from app.api.export import router as export_router
from app.api.goods import router as goods_router
from app.api.kb import router as kb_router
from app.api.order import router as order_router
from app.api.payment import router as payment_router
from app.api.refund import router as refund_router
from app.api.shop_config import router as shop_config_router
from app.api.statistics import router as statistics_router
from app.api.sensitive_word import router as sensitive_word_router
from app.api.raw_material import router as raw_material_router
from app.api.user import router as user_router

# 统一挂载的父路由，前缀在 main.py 用 app.include_router() 指定
# 各子 router 内部只定义相对路径，不写 API_V1_PREFIX
__all__ = [
    "agent_router",
    "agent_aftersale_router",
    "aftersale_router",
    "auth_router",
    "category_router",
    "chat_router",
    "combo_router",
    "coupon_router",
    "cos_router",
    "export_router",
    "goods_router",
    "kb_router",
    "order_router",
    "payment_router",
    "raw_material_router",
    "refund_router",
    "sensitive_word_router",
    "shop_config_router",
    "statistics_router",
    "user_router",
]
