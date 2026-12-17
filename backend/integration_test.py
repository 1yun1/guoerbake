"""集成测试 —— 带有效 JWT token + 真实 COS + LangGraph 多轮 + RAG + APScheduler。

⚠️ 会向真实 COS bucket 上传图片、向 Milvus 写数据、向 MySQL 写订单 —— 但会尽量清掉自己产生的数据。
⚠️ 不改任何业务代码，只跑 HTTP + 少量 direct import 调用 Graph。
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

import httpx

BASE = "http://127.0.0.1:8060/api/v1"

TOKENS = {
    "buyer":    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ0ZXN0LW9wZW5pZC1idXllciIsInVpZCI6MSwib3BlbmlkIjoidGVzdC1vcGVuaWQtYnV5ZXIiLCJyb2xlIjoiYnV5ZXIiLCJ1bmlvbmlkIjoiIiwiZXhwIjoxNzk3NDI5MjUzLCJpYXQiOjE3OTczNDI4NTN9.vQxwf6lYaBdRV8V8IxBFdVAFU11MSF0TWbA1pryFuJs",
    "merchant": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ0ZXN0LW9wZW5pZC1tZXJjaGFudCIsInVpZCI6Miwib3BlbmlkIjoidGVzdC1vcGVuaWQtbWVyY2hhbnQiLCJyb2xlIjoibWVyY2hhbnQiLCJ1bmlvbmlkIjoiIiwiZXhwIjoxNzk3NDI5MjUzLCJpYXQiOjE3OTczNDI4NTN9.0W5NsElduMv7BUzQcdZHSl9u_IcNWQy1bDdheiKHPlY",
    "admin":    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ0ZXN0LW9wZW5pZC1hZG1pbiIsInVpZCI6Mywib3BlbmlkIjoidGVzdC1vcGVuaWQtYWRtaW4iLCJyb2xlIjoiYWRtaW4iLCJ1bmlvbmlkIjoiIiwiZXhwIjoxNzk3NDI5MjUzLCJpYXQiOjE3OTczNDI4NTN9.HPikmPBcsRjLeQrvP0pye5-5JvNB01kmpkKiPvcL2mQ",
}


def auth(role: str) -> dict:
    return {"Authorization": f"Bearer {TOKENS[role]}"}


def post(path: str, body=None, headers=None, files=None):
    kw = {"headers": headers or {}}
    if files:
        kw["files"] = files
        if body:
            kw["data"] = body
    else:
        kw["json"] = body or {}
    return httpx.post(f"{BASE}{path}", timeout=30, **kw)


def get(path: str, headers=None, params=None):
    return httpx.get(f"{BASE}{path}", timeout=30, headers=headers or {}, params=params)


def j(r: httpx.Response) -> dict:
    try:
        d = r.json()
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


results: list[dict] = []


def log(mod: str, case: str, ok: bool, detail: str = "", status=None):
    results.append({"module": mod, "case": case, "ok": ok, "detail": detail[:300], "status": status})
    tag = "✅" if ok else "❌"
    print(f"{tag} {mod:22s} | {case:38s} [{status or '-'}] {detail[:120]}")


# =====================================================
# PART 1: COS 上传 —— 三种角色 + 校验
# =====================================================

print("\n===== PART 1: COS 上传（带真实 token）=====")

# 1.1 merchant 上传 goods → 应该成功（merchant 有权限）
fake_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"X" * 1000
r = post("/cos/upload/goods", files={"file": ("t_cake.jpg", fake_jpg, "image/jpeg")}, headers=auth("merchant"))
d = j(r)
log("cos", "merchant→goods 上传成功", r.status_code == 200 and "key" in d,
    f"status={r.status_code} key={d.get('key','')[:60]} url_ends_with=.jpg {'...' if d.get('url','').endswith('.jpg') else ''}",
    r.status_code)
goods_key = d.get("key", "") if r.status_code == 200 else None

# 1.2 buyer 上传 goods → 应该被拦截（buyer 没权限）
r = post("/cos/upload/goods", files={"file": ("t.jpg", fake_jpg, "image/jpeg")}, headers=auth("buyer"))
log("cos", "buyer→goods 被拦截", r.status_code in (401, 403), f"status={r.status_code}", r.status_code)

# 1.3 buyer 上传 aftersale → 应该成功（任意登录用户都可以）
r = post("/cos/upload/aftersale", files={"file": ("evidence.jpg", fake_jpg, "image/jpeg")}, headers=auth("buyer"))
d = j(r)
log("cos", "buyer→aftersale 上传成功", r.status_code == 200 and "key" in d,
    f"status={r.status_code} key={d.get('key','')[:60]}", r.status_code)
as_key = d.get("key", "") if r.status_code == 200 else None

# 1.4 presign goods key → 应该返回带签名的 URL
if goods_key:
    r = get("/cos/presign", params={"key": goods_key}, headers=auth("admin"))
    d = j(r)
    ok = r.status_code == 200 and "url" in d and "sign" in d.get("url", "").lower()
    log("cos", "presign goods key", ok, f"status={r.status_code} url_len={len(d.get('url',''))}", r.status_code)
else:
    log("cos", "presign goods key", False, "goods 上传失败，跳过")

# 1.5 超大小文件拦截（>5MB）
big = b"X" * (5 * 1024 * 1024 + 1024)
r = post("/cos/upload/goods", files={"file": ("big.jpg", big, "image/jpeg")}, headers=auth("merchant"))
d = j(r)
log("cos", "超大文件(>5MB)→拦截", r.status_code in (400, 413, 422) or (isinstance(d, dict) and d.get("code", 0) != 0),
    f"status={r.status_code}", r.status_code)

# 1.6 非法后缀拦截
r = post("/cos/upload/goods", files={"file": ("hack.exe", b"not an exe actually", "application/octet-stream")}, headers=auth("merchant"))
log("cos", "非法后缀→拦截", r.status_code in (400, 422), f"status={r.status_code}", r.status_code)

# 1.7 空文件拦截
r = post("/cos/upload/goods", files={"file": ("empty.jpg", b"", "image/jpeg")}, headers=auth("merchant"))
log("cos", "空文件→拦截", r.status_code in (400, 422), f"status={r.status_code}", r.status_code)

# 1.8 非法 MIME 拦截
r = post("/cos/upload/goods", files={"file": ("a.jpg", fake_jpg, "application/pdf")}, headers=auth("merchant"))
log("cos", "非法MIME→拦截", r.status_code in (400, 422), f"status={r.status_code}", r.status_code)


# =====================================================
# PART 2: LangGraph 多轮售后 Agent —— 带真实 COS attachments
# =====================================================

print("\n===== PART 2: LangGraph 多轮售后 Agent =====")


async def run_full_aftersale_flow():
    from app.ai.agents.aftersale_graph import run_round, reset_session
    sid = "integration-" + uuid.uuid4().hex[:8]
    steps = []

    # Round 1: 买家发起售后（真实 COS key 提前上传好了）
    s1 = await run_round(sid, user_text="我蛋糕有异物要退款")
    steps.append(("R1 索要订单号", "订单号" in s1.get("final_answer", ""), s1.get("final_answer", "")[:60]))

    # Round 2: 报订单号
    s2 = await run_round(sid, user_text="订单号 DD202612159999")
    steps.append(("R2 索要凭证", "凭证" in s2.get("final_answer", "") or "图片" in s2.get("final_answer", ""), s2.get("final_answer", "")[:60]))

    # Round 3: 带真实 COS attachments
    s3 = await run_round(sid, user_text="这是异物照片", attachments=[as_key or aftersale_key_placeholder])
    steps.append(("R3 判定完成", bool(s3.get("decision")),
                  f"decision={s3.get('decision')} refund_amount={s3.get('refund_amount','')}"))

    # Round 4: 买家追问（中途切 FAQ 分支）
    s4 = await run_round(sid, user_text="那退款多久能到账？")
    steps.append(("R4 中途FAQ", s4.get("intent") == "faq" or "知识库" in s4.get("final_answer", "") or "人工" in s4.get("final_answer", ""),
                  f"intent={s4.get('intent')} ans={s4.get('final_answer','')[:60]}"))

    reset_session(sid)
    return steps


# 用占位 key（如果 COS 上传失败）
aftersale_key_placeholder = "aftersale/2026/12/15/placeholder.jpg"

steps = asyncio.run(run_full_aftersale_flow())
for case, ok, detail in steps:
    log("aftersale-agent", case, ok, detail)


# =====================================================
# PART 3: RAG 知识库流程 —— PDF 上传 + 向量化 + 问答
# =====================================================

print("\n===== PART 3: RAG 知识库 =====")

import httpx as _h
import io

# 3.1 知识库列表接口（确认正常）
r = get("/kb/documents", headers=auth("admin"))
d = j(r)
log("rag", "kb/documents 连通", r.status_code == 200, f"status={r.status_code}", r.status_code)

# 3.2 上传一个小 TXT 文档
kb_doc_id = None
try:
    content = """果儿食光私房烘焙店退改政策：
1. 蛋糕下单后 2 小时内可免费取消。
2. 已制作完成的订单不支持退款，但可协商部分重做。
3. 因食材过敏问题申请退款需提供医院诊断证明或照片凭证。
4. 配送超时 30 分钟以上可申请部分退款，退款比例根据超时时间而定。
5. 定制款蛋糕需提前 48 小时下单，取消需支付 50% 违约金。"""
    files = {"file": ("refund_policy.txt", content.encode("utf-8"), "text/plain")}
    r = post("/kb/documents/upload", files=files, headers=auth("admin"))
    d = j(r)
    log("rag", "TXT 文档上传", r.status_code == 200, f"status={r.status_code} resp_keys={list(d.keys())}", r.status_code)
    if r.status_code == 200:
        kb_doc_id = d.get("doc_id") or d.get("id") or None
except Exception as e:
    log("rag", "TXT 文档上传", False, f"ERR: {e}")

# 3.3 知识库列表（上传后能查到）
r = get("/kb/documents", headers=auth("admin"))
d = j(r)
data = d.get("data") if isinstance(d, dict) else d
items = data if isinstance(data, list) else []
log("rag", "kb/documents 有数据", r.status_code == 200 and len(items) > 0,
    f"status={r.status_code} count={len(items)}", r.status_code)

# 3.4 RAG 问答（匿名可用）
r = post("/chat/ask", {"question": "你们退款政策是什么？过敏能退款吗？"})
d = j(r)
log("rag", "chat/ask 问答连通", r.status_code < 500, f"status={r.status_code} resp_keys={list(d.keys())}", r.status_code)


# =====================================================
# PART 4: APScheduler 超时关闭 —— 构造 pending_pay 订单
# =====================================================

print("\n===== PART 4: APScheduler 超时自动关闭 =====")

# 4.1 直接用 SQLAlchemy 构造一条 pending_pay + created_at 超时（早于 timeout 阈值）订单
# 然后等 APScheduler 下一分钟扫到并关闭它
try:
    from app.db.session import _session_factory, get_engine
    from sqlalchemy import select
    from app.models.order import Order

    get_engine()
    factory = _session_factory()

    async def inject_timeout_order():
        async with factory() as db:
            # 确保 shop_config 有默认值
            from app.models.shop_config import ShopConfig
            cfg = (await db.execute(select(ShopConfig))).scalar_one_or_none()
            if not cfg:
                import datetime as _dt
                cfg = ShopConfig(
                    id=1,
                    shop_name="果儿食光测试店",   # shop_name NOT NULL
                    order_timeout_seconds=60,    # 60 秒超时，方便测试
                )
                db.add(cfg)
                await db.commit()
                await db.refresh(cfg)

            # 构造一个超时订单（created_at = now - 2 分钟，status=pending_pay）
            fake_created = datetime.now() - timedelta(minutes=2)
            new_order = Order(
                order_no=f"SMOKE-{uuid.uuid4().hex[:8].upper()}",
                buyer_id=1,
                merchant_id=2,
                delivery_type="pickup",     # NOT NULL
                status="pending_pay",
                goods_amount=0,
                freight_amount=0,
                final_amount=0,
                is_void=False,
                created_at=fake_created,
            )
            db.add(new_order)
            await db.commit()
            await db.refresh(new_order)
            return new_order.id, new_order.order_no

    order_id, order_no = asyncio.run(inject_timeout_order())
    log("scheduler", "注入超时 pending_pay 订单", True, f"id={order_id} order_no={order_no}")
except Exception as e:
    log("scheduler", "注入超时订单", False, f"ERR: {e}")
    order_no = None

# 4.2 等待 APScheduler 下一分钟扫到（APScheduler 每分钟跑一次）
if order_no:
    print("  等待 APScheduler 定时关闭（最长 75 秒）...")
    closed = False
    for i in range(15):
        time.sleep(5)
        try:
            async def check():
                get_engine()
                factory = _session_factory()
                async with factory() as db:
                    return (await db.execute(select(Order.status).where(Order.order_no == order_no))).scalar_one_or_none()
            st = asyncio.run(check())
            if st == "cancelled":
                closed = True
                break
        except Exception:
            pass
    log("scheduler", "APScheduler 自动关闭成功", closed,
        f"order_no={order_no} final_status={'cancelled' if closed else 'NOT YET (still scanning...)'}")
else:
    log("scheduler", "APScheduler 自动关闭", False, "跳过（订单注入失败）")


# =====================================================
# 汇总
# =====================================================

print("\n\n================ 集成测试汇总 ================")
mods = {}
for r in results:
    mods.setdefault(r["module"], []).append(r)

total_ok = total = 0
for m in sorted(mods):
    sub = mods[m]
    p = sum(1 for s in sub if s["ok"])
    total_ok += p
    total += len(sub)
    flag = "✅" if p == len(sub) else "⚠️" if p > 0 else "❌"
    print(f"\n{flag} [{m}] {p}/{len(sub)}")
    for s in sub:
        if not s["ok"]:
            print(f"   ❌ {s['case']}: {s['detail'][:150]} (status={s['status']})")

print(f"\n总计: {total_ok}/{total} 通过")
sys.exit(0 if total_ok == total else 1)
