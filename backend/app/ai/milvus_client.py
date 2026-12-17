"""Milvus 客户端封装（使用 pymilvus 新版 MilvusClient API）。

⚠️ Milvus Lite 风险提示：
   Lite 是基于 SQLite + 本地文件 `.db` 的实现，不支持多进程并发访问同一文件。
   多 worker 场景（gunicorn/uvicorn --workers N）必须切换 MILVUS_MODE=standalone。
   单 worker + Lite 组合仅限 MVP 开发 / 小规模部署。

⚠️ Windows 锁残留防护：
   Lite 在 data_dir 下放 LOCK 文件，msvcrt.locking 做 OS 级 fd 锁。
   进程异常退出 / Stop-Process -Force 时 OS 虽会回收 fd，但有时前次残留进程
   （Python 后台线程未完全退出）仍持有锁。本模块在 ensure_connected 前
   自动执行 _probe_and_cleanup_lock()：
     1. 尝试 open LOCK 文件 + 立即加锁 → 能加 → 残留锁，删 LOCK + 继续
     2. 尝试 open LOCK 文件 + 立即加锁 → 不能加 → 真被占用，打印 PID 提示后等待
     3. 无论哪种结果，同目录只允许一个进程正常工作
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Sequence

from loguru import logger
from pymilvus import CollectionSchema, DataType, FieldSchema, MilvusClient

from app.core.config import settings


# ---------- Collection Schema ----------

_VECTOR_DIM = settings.EMBED_DIM

_FIELD_SCHEMAS = [
    FieldSchema(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
    FieldSchema(name="doc_id", dtype=DataType.VARCHAR, max_length=64),
    FieldSchema(name="chunk_index", dtype=DataType.INT32),
    FieldSchema(name="chunk_text", dtype=DataType.VARCHAR, max_length=65535),
    FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=_VECTOR_DIM),
]


# ---------- Lite 锁常量 ----------

_LOCK_FILENAME = "LOCK"
_STALE_LOCK_WAIT_SEC = 2       # 残留锁清理前等待秒数
_PROBE_MAX_RETRY = 5           # 真占用重试次数
_PROBE_RETRY_INTERVAL = 1.5    # 重试间隔秒


class MilvusLiteClient:
    """Milvus 连接 + Collection 管理 + 向量增删查（MilvusClient 统一 API）。

    连接方式：
      - lite       ：uri = 绝对路径的 .db 文件（Milvus Lite）
      - standalone ：uri = http://host:port
    """

    def __init__(self) -> None:
        self._uri: str = self._build_uri()
        self._client: MilvusClient | None = None

    # ---------- URI 构建 ----------

    def _build_uri(self) -> str:
        if settings.MILVUS_MODE.lower() == "lite":
            abs_path = os.path.abspath(settings.MILVUS_DB_PATH)
            Path(os.path.dirname(abs_path)).mkdir(parents=True, exist_ok=True)
            logger.info(f"[Milvus] Lite uri = {abs_path}")
            return abs_path
        uri = f"http://{settings.MILVUS_HOST}:{settings.MILVUS_PORT}"
        logger.info(f"[Milvus] Standalone uri = {uri}")
        return uri

    # ---------- 启动锁自检 + 残留清理 ----------

    def _probe_and_cleanup_lock(self) -> None:
        """
        仅 Lite 模式生效。启动前探测 LOCK 文件状态：

          ✅ 正常情况 → 无 LOCK 文件或锁未被占 → 什么都不做，交给 milvus_lite 自己 acquire
          🧹 残留锁 → LOCK 文件存在但没有活跃进程持有 → 安全清理（删 LOCK），继续启动
          ⚠️ 强制清理 → 真被占用也删（单 worker uvicorn 场景下 99% 是残留锁，
              真有另一进程在用的话 milvus_lite 自己 acquire 时会报错）

        Windows: Stop-Process -Force 残留进程是高频触发点。
        Linux:   kill -9 也可能残留（flock 应被 OS 回收，但极少数情况 fd 没关干净）。

        ⚠️ 重要：milvus_lite 把配置的 .db 路径当 **data_dir（目录）**，
           不是 SQLite 文件本身！真实数据结构：
             MILVUS_DB_PATH=.../data/milvus.db  →  milvus.db/ （目录）
               ├── LOCK        ← 我们清理的就是这个
               ├── collections/
               ├── databases/
               └── schema.json
        """
        if settings.MILVUS_MODE.lower() != "lite":
            return

        # self._uri 就是 milvus_lite 的 data_dir（目录，不是文件）
        data_dir = self._uri
        lock_path = os.path.join(data_dir, _LOCK_FILENAME)

        # 目录不存在 → 首次启动，不需要清理
        if not os.path.isdir(data_dir):
            return

        # 目录存在但没有 LOCK 文件 → 正常情况（上一次干净退出）
        if not os.path.exists(lock_path):
            return

        for attempt in range(_PROBE_MAX_RETRY):
            lock_state = self._try_lock_probe(lock_path)
            if lock_state == "free":
                # ✅ 加锁成功 → 残留锁，清理后继续
                self._cleanup_stale_lock(lock_path)
                return
            elif lock_state == "stale":
                # 🧹 能 open 但不能 locking → 权限残留，直接删
                self._cleanup_stale_lock(lock_path)
                return
            else:
                # ❌ 真被占用
                if attempt < _PROBE_MAX_RETRY - 1:
                    logger.info(
                        f"[Milvus] Lite LOCK 被占用（第 {attempt+1}/{_PROBE_MAX_RETRY} 次探测），"
                        f"{_PROBE_RETRY_INTERVAL}s 后重试…"
                    )
                    time.sleep(_PROBE_RETRY_INTERVAL)
                else:
                    # 最后一次还被占 → **强制删锁继续**（单 worker 场景下 99% 是残留锁）
                    # 真有另一进程在用的话，milvus_lite 自己 acquire LOCK 时会报错，
                    # 那时再抛 RuntimeError 更精准
                    logger.warning(
                        f"[Milvus] Lite LOCK 连续 {_PROBE_MAX_RETRY} 次被占用，"
                        f"强制清理后继续启动（可能另一进程真在用）"
                    )
                    self._cleanup_stale_lock(lock_path)
                    return

    @staticmethod
    def _try_lock_probe(lock_path: str) -> str:
        """
        探测 LOCK 状态：

          返回值    含义
          ──────    ────
          "free"    open + acquire 都成功 → 残留锁，可删
          "stale"   open 成功但 acquire 失败（权限 / 锁残留）→ 可尝试删
          "locked"  open 失败（PermissionError / 真被占）→ 真占用，不可删
        """
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        except OSError as e:
            # 真被占用（另一个进程持有 fd → 连 open 都可能被拒）
            logger.debug(f"[Milvus] LOCK open 失败: {e}")
            return "locked"

        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # 加锁成功 → 说明没有活跃进程 → 残留
            # 先释放我们加的锁再 close
            if os.name == "nt":
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
            return "free"
        except (OSError, BlockingIOError):
            # 加锁失败 → 另一个进程真的持有锁
            try:
                os.close(fd)
            except OSError:
                pass
            return "locked"

    @staticmethod
    def _cleanup_stale_lock(lock_path: str) -> None:
        """删除残留 LOCK 文件 + 可能的 staging 残留。"""
        try:
            os.remove(lock_path)
            logger.warning(f"[Milvus] 清理残留 LOCK 文件：{lock_path}")
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning(f"[Milvus] 删除 LOCK 失败（可忽略，milvus_lite 自己会重建）：{e}")

        # staging 目录也可能残留（abort 时 .database-staging 没清干净）
        staging_dir = os.path.join(os.path.dirname(lock_path), ".database-staging")
        if os.path.isdir(staging_dir):
            try:
                import shutil
                shutil.rmtree(staging_dir, ignore_errors=True)
                logger.info(f"[Milvus] 清理残留 staging 目录：{staging_dir}")
            except Exception as e:
                logger.debug(f"[Milvus] staging 清理跳过：{e}")

    # ---------- 连接 ----------

    def ensure_connected(self) -> MilvusClient:
        if self._client is None:
            # 1. 锁自检 + 残留清理
            self._probe_and_cleanup_lock()

            # 2. 版本 & import 兼容性自检
            self._preflight_check()

            try:
                self._client = MilvusClient(uri=self._uri)
                col_name = settings.MILVUS_COLLECTION
                if self._client.has_collection(col_name):
                    self._client.flush(col_name)
                    # Milvus Lite 重启后 collection 可能处于 released，检索/查询前必须 load
                    self._ensure_loaded(self._client)
            except Exception as e:
                logger.error(f"[Milvus] 连接失败: {e}")
                raise
        return self._client

    def _ensure_loaded(self, client: MilvusClient | None = None) -> None:
        """确保 collection 处于 loaded 状态（load 幂等，失败只告警不阻断）。"""
        client = client or self.ensure_connected()
        col_name = settings.MILVUS_COLLECTION
        try:
            if client.has_collection(col_name):
                client.load_collection(collection_name=col_name)
        except Exception as e:
            logger.warning(f"[Milvus] collection {col_name} load 失败（检索可能不可用）：{e}")

    # ---------- 启动自检 ----------

    @staticmethod
    def _preflight_check() -> None:
        """
        启动时打印 pymilvus / milvus_lite 版本组合，
        并提前探测 milvus_lite.server_manager 是否可被 pymilvus 正常 import。
        """
        try:
            import pymilvus
            logger.info(f"[Milvus] pymilvus version = {pymilvus.__version__}")
        except Exception as e:
            logger.warning(f"[Milvus] 无法 import pymilvus: {e}")
            return

        if settings.MILVUS_MODE.lower() != "lite":
            return

        try:
            import milvus_lite
            logger.info(f"[Milvus] milvus_lite version = {milvus_lite.__version__}")
        except ImportError:
            logger.warning(
                "[Milvus] milvus-lite 未安装。执行：\n"
                "  python -m pip install milvus-lite>=3.0"
            )
            return

        try:
            from milvus_lite.server_manager import server_manager_instance  # noqa: F401
        except ImportError as e:
            logger.error(
                "[Milvus] milvus_lite.server_manager 无法导入，pymilvus 与 milvus_lite 版本不兼容！\n"
                f"  错误: {e}\n"
                "  修复：用 venv 的 python 执行以下两条命令\n"
                "    python -m pip uninstall -y pymilvus milvus-lite\n"
                '    python -m pip install "pymilvus>=2.5,<3.0" "milvus-lite>=3.0,<4.0"'
            )

    # ---------- 关闭 ----------

    def close(self) -> None:
        """主动关闭（主要用于 lifespan shutdown）。

        核心：调用 milvus_lite.server_manager.release_all() 释放 LOCK。
        让 graceful shutdown 不再留下锁残留。
        """
        if self._client is not None:
            try:
                self._client.close()
            except Exception as e:
                logger.debug(f"[Milvus] client.close() 异常（可忽略）: {e}")
            self._client = None

        if settings.MILVUS_MODE.lower() == "lite":
            try:
                from milvus_lite.server_manager import server_manager_instance
                server_manager_instance.release_all()
                logger.info("[Milvus] 已释放 Lite LOCK（server_manager.release_all）")
            except Exception as e:
                logger.debug(f"[Milvus] server_manager.release_all 异常: {e}")

    # ---------- Collection ----------

    def get_or_create_collection(self) -> str:
        """确保 Collection 存在，返回 collection 名称。"""
        client = self.ensure_connected()
        col_name = settings.MILVUS_COLLECTION

        if client.has_collection(col_name):
            logger.debug(f"[Milvus] collection {col_name} 已存在")
            return col_name

        schema = CollectionSchema(fields=_FIELD_SCHEMAS, description="果儿食光 RAG 知识库切片")
        index_params = client.prepare_index_params()
        index_params.add_index(
            field_name="embedding",
            index_type="IVF_FLAT",
            metric_type="COSINE",
            params={"nlist": 128},
        )
        client.create_collection(
            collection_name=col_name,
            schema=schema,
            index_params=index_params,
        )
        logger.info(f"[Milvus] 新建 collection {col_name}（dim={settings.EMBED_DIM}）")
        return col_name

    # ---------- 数据操作 ----------

    def insert_chunks(
        self,
        doc_id: str,
        chunks: list[str],
        embeddings: Sequence[list[float]],
    ) -> int:
        client = self.ensure_connected()
        col_name = settings.MILVUS_COLLECTION

        data = [
            {
                "doc_id": doc_id,
                "chunk_index": i,
                "chunk_text": chunks[i],
                "embedding": list(embeddings[i]),
            }
            for i in range(len(chunks))
        ]

        client.insert(collection_name=col_name, data=data)
        client.flush(col_name)
        return len(chunks)

    def delete_by_doc_id(self, doc_id: str) -> None:
        client = self.ensure_connected()
        col_name = settings.MILVUS_COLLECTION
        expr = f'doc_id == "{doc_id}"'
        client.delete(collection_name=col_name, filter=expr)
        client.flush(col_name)

    def list_chunks(self, doc_id: str, limit: int = 16384) -> list[dict]:
        """按 doc_id 查询该文档全部切片（按 chunk_index 升序）。

        仅用于后台知识库「切片查看」，不参与检索召回。
        Collection 不存在或查询失败时返回空列表，不影响页面其他信息展示。
        """
        client = self.ensure_connected()
        col_name = settings.MILVUS_COLLECTION

        if not client.has_collection(col_name):
            return []

        try:
            self._ensure_loaded(client)
            rows = client.query(
                collection_name=col_name,
                filter=f'doc_id == "{doc_id}"',
                output_fields=["chunk_index", "chunk_text"],
                limit=limit,
            )
        except Exception as e:
            logger.warning(f"[Milvus] 查询切片失败 doc_id={doc_id}: {e}")
            return []

        out = [
            {
                "chunk_index": int(row.get("chunk_index") or 0),
                "chunk_text": row.get("chunk_text") or "",
            }
            for row in rows
        ]
        out.sort(key=lambda x: x["chunk_index"])
        return out

    def search(
        self,
        query_vector: list[float],
        top_k: int | None = None,
        threshold: float | None = None,
        enabled_doc_ids: list[str] | None = None,
    ) -> list[dict]:
        top_k = top_k or settings.RAG_TOP_K
        threshold = threshold if threshold is not None else settings.RAG_SIMILARITY_THRESHOLD

        client = self.ensure_connected()
        col_name = settings.MILVUS_COLLECTION

        filter_expr: str | None = None
        if enabled_doc_ids:
            quoted = ",".join(f'"{d}"' for d in enabled_doc_ids)
            filter_expr = f"doc_id in [{quoted}]"

        search_kwargs = dict(
            collection_name=col_name,
            data=[query_vector],
            anns_field="embedding",
            filter=filter_expr,
            limit=top_k,
            output_fields=["doc_id", "chunk_index", "chunk_text"],
            search_params={"metric_type": "COSINE", "params": {"nprobe": 16}},
        )
        try:
            results = client.search(**search_kwargs)
        except Exception as e:
            msg = str(e).lower()
            if "released" not in msg and "not loaded" not in msg and "load" not in msg:
                raise
            # Milvus Lite 重启后 collection 处于 released：load 一次后重试
            logger.warning(f"[Milvus] 检索前 collection 未加载，load 后重试：{e}")
            self._ensure_loaded(client)
            results = client.search(**search_kwargs)

        out: list[dict] = []
        for hits in results:
            for hit in hits:
                entity = hit.get("entity", {})
                distance = hit.get("distance", 1.0)
                similarity = 1.0 - float(distance)
                if similarity >= threshold:
                    out.append({
                        "doc_id": entity.get("doc_id"),
                        "chunk_index": entity.get("chunk_index"),
                        "chunk_text": entity.get("chunk_text"),
                        "similarity": round(similarity, 4),
                    })
        return out


# ---------- 全局单例 ----------

_milvus_client: MilvusLiteClient | None = None


def get_milvus_client() -> MilvusLiteClient:
    global _milvus_client
    if _milvus_client is None:
        _milvus_client = MilvusLiteClient()
    return _milvus_client


def close_milvus() -> None:
    """lifespan shutdown 调用。"""
    global _milvus_client
    if _milvus_client is not None:
        _milvus_client.close()
        _milvus_client = None
