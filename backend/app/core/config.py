"""
全局配置，使用 pydantic-settings 从 .env / 环境变量读取。
新增配置项统一在 Settings 类里声明，字段名与 .env 变量名一致。
"""
from functools import lru_cache
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",  # 允许 .env 存在 Settings 未声明的变量（不报错）
    )

    # ---------- 基础 ----------
    APP_NAME: str = "果儿食光智订管理系统"
    APP_ENV: str = Field(default="dev", alias="APP_ENV")  # dev / test / prod
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    # ---------- MySQL ----------
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_DB: str = "guoerbake"
    # 直接拼接成 asyncmy URL，避免额外依赖
    @property
    def DATABASE_URL(self) -> str:
        return (
            f"mysql+asyncmy://{self.MYSQL_USER}:{self.MYSQL_PASSWORD}"
            f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DB}?charset=utf8mb4"
        )
    # alembic 使用的 URL（同步 pymysql，因为 alembic 不支持 asyncmy）
    @property
    def ALEMBIC_DATABASE_URL(self) -> str:
        return (
            f"mysql+pymysql://{self.MYSQL_USER}:{self.MYSQL_PASSWORD}"
            f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DB}?charset=utf8mb4"
        )

    # ---------- Redis ----------
    REDIS_HOST: str = "127.0.0.1"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: Optional[str] = None
    REDIS_DB: int = 0
    REDIS_KEY_PREFIX: str = "guoerbake:"

    @property
    def REDIS_URL(self) -> str:
        auth = f":{self.REDIS_PASSWORD}@" if self.REDIS_PASSWORD else ""
        return f"redis://{auth}{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    # ---------- JWT ----------
    JWT_SECRET: str = "please-change-this-secret-in-production"
    JWT_ALGORITHM: str = "HS256"
    # access token 有效期（秒），默认 7 天
    ACCESS_TOKEN_EXPIRE_SECONDS: int = 7 * 24 * 60 * 60

    # ---------- 微信 ----------
    WX_APPID: str = ""
    WX_APPSECRET: str = ""
    WX_MCH_ID: str = ""
    # 支付 V3
    WX_API_V3_KEY: str = ""                              # APIv3 Key（32 位，商户平台手动设置）
    WX_MCH_SERIAL_NO: str = ""                           # 商户 API 证书序列号
    WX_MCH_PRIVATE_KEY_PATH: str = ""                    # 商户 API 私钥 .pem 路径
    WX_NOTIFY_URL: str = ""                              # 支付结果回调 URL（必须 HTTPS 公网可访问）

    # ---------- 腾讯云 COS ----------
    COS_SECRET_ID: str = ""
    COS_SECRET_KEY: str = ""
    COS_REGION: str = "ap-guangzhou"
    COS_BUCKET: str = ""
    # 访问 CDN 域名（可选，留空则用默认 https://<bucket>.cos.<region>.myqcloud.com）
    COS_CDN_DOMAIN: str = ""

    # ---------- Milvus（AI 模块使用） ----------
    # Milvus Lite（本地文件模式，MVP 推荐，单 worker 限制；多 worker 请改用 standalone）
    # 设置 MILVUS_MODE=standalone 时使用 MILVUS_HOST + MILVUS_PORT
    MILVUS_MODE: str = "lite"                  # lite / standalone
    MILVUS_DB_PATH: str = "./data/milvus.db"   # Milvus Lite 文件路径（相对 backend/ 目录）
    MILVUS_HOST: str = "127.0.0.1"             # standalone 模式用
    MILVUS_PORT: int = 19530                   # standalone 模式用
    MILVUS_COLLECTION: str = "knowledge_chunk"

    @property
    def MILVUS_URI(self) -> str:
        """Milvus 连接 URI：lite → 本地文件，standalone → TCP。"""
        if self.MILVUS_MODE.lower() == "lite":
            # 统一用 path 形式，方便跨平台
            import os
            abs_path = os.path.abspath(self.MILVUS_DB_PATH)
            return abs_path
        return f"http://{self.MILVUS_HOST}:{self.MILVUS_PORT}"

    # ---------- 第三方大模型 ----------
    LLM_BASE_URL: str = ""       # e.g. https://api.deepseek.com/v1
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_TIMEOUT: float = 30.0

    # ---------- Embedding ----------
    # online：调用第三方 API（默认阿里云百炼 text-embedding-v3，1024 维）
    # local  ：本地模型加载（暂不实现，预留分支）
    EMBED_MODE: str = "online"                 # online / local
    # 专用 Embedding 配置；留空时分别回退 LLM_BASE_URL / LLM_API_KEY / EMBED_MODEL
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_MODEL: str = ""
    # >0 时请求体携带 dimensions（百炼 text-embedding-v3 需与 EMBED_DIM 保持一致）
    EMBEDDING_DIMENSIONS: int = 0
    EMBED_MODEL: str = "deepseek-embedding-v1" # online 模式下的模型名（兼容旧配置）
    EMBED_DIM: int = 1024                      # 向量维度
    EMBED_BATCH_SIZE: int = 256                # 批量 embedding 上限（百炼建议 10）

    # ---------- RAG 检索参数 ----------
    RAG_TOP_K: int = 4                         # 召回 chunk 数
    RAG_SIMILARITY_THRESHOLD: float = 0.5      # 相似度下限
    CHUNK_SIZE: int = 800                      # 切分 chunk 最大字符数
    CHUNK_OVERLAP: int = 120                   # chunk 重叠字符数
    MAX_CONTEXT_TOKENS: int = 4000             # 拼 Prompt 的 context 上限

    # ---------- AI 客服 System Prompt ----------
    AI_SYSTEM_PROMPT: str = (
        "你是「果儿食光」私房烘焙店铺的 AI 客服助手。"
        "请严格依据提供的店铺知识库内容回答用户问题。"
        "如果知识库没有相关信息，请如实告知用户，并建议联系商家获取帮助。"
        "不要编造价格、营业时间、配送规则等未在知识库声明的内容。"
        "发现用户提及芒果/坚果/花生/蛋奶等过敏关键词，请特别提醒并确认。"
    )

    # ---------- 日志 ----------
    LOG_LEVEL: str = "INFO"
    LOG_DIR: str = "./logs"


@lru_cache
def get_settings() -> Settings:
    # lru_cache + BaseSettings：进程内单例，多次调用只解析 .env 一次
    return Settings()


settings: Settings = get_settings()
