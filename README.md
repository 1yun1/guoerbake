# 果儿食光智订管理系统

## 📖 项目简介

果儿食光是一套面向私房烘焙场景的线上售卖与履约系统。当前仓库包含两部分：

- **PC 管理后台（果儿食光智订管理系统）**：Vue3 + Vite + TypeScript + Element-Plus
- **业务后端 + AI 模块**：Python 3.11 + FastAPI + SQLAlchemy 2.0（异步），同一进程同时提供 `/api/v1/*` 业务接口与 AI 客服 / Agent 接口

核心链路：**商品/套餐维护 → 买家预定下单（含优惠券、定金）→ 支付 → 商家确认 / 制作 → 出餐 → 配送 / 自提取餐 → 完成 → 售后 / 退款**。

系统内嵌 **RAG 知识库 AI 客服** 与 **LangGraph 业务 Agent**，统一原则：**AI 只做检索、解析、建议，不直接改订单、不自动接单、不自动退款，全部业务写操作由商家人工终审**；命中高危敏感词时直接转人工，不再走 LLM 自动作答。

> 小程序端（Uni-App 买家/商家）为规划中内容，当前仓库未包含。

---

## ✨ 核心特性

| 能力 | 说明 |
| --- | --- |
| 🔁 动态 SKU 规格 | 规格维度 / 选项 / SKU 使用子表存储，不写死 `size`、`flavor`，后台完全按接口返回动态渲染 |
| 💰 定金锁单 | 支持定金规则，定金后台可配（`deposit_enabled` / `deposit_ratio`） |
| 🔢 手动取餐码核销 | 自提订单生成数字取餐码（如 `1217-001`），商家手动输入核销，无二维码扫码 |
| 🎫 优惠券 | 固定金额 / 百分比折扣、使用门槛、有效期、发放总量；**适用范围支持全店 / 指定分类 / 指定商品（多选）** |
| 🧮 成本核算 | 原料管理、采购记录、商品配方与配方成本、原料均价 |
| 🤖 AI 客服（RAG） | 知识库检索店铺规则 / 商品资料后回答；**命中启用中的高危敏感词自动转人工** |
| 🧠 LangGraph Agent | 咨询意图 Agent、多轮售后 StateGraph Agent（文件持久化会话 + 真实订单查询 + buyer/merchant/admin 权限隔离）、订单备注解析 Agent |
| 🛡️ 敏感词管理 | 高危/中/低三级敏感词 CRUD、启用/停用、分类筛选，直接作用于客服对话 |
| 📊 数据看板 / 统计 | 看板核心指标、趋势、热销商品、配送方式与订单状态分布、经营汇总，支持 Excel 导出 |
| 📤 导出 | 订单列表导出、统计汇总导出（xlsx） |
| 🖼️ 图片上传 | 腾讯云 COS 直传 + 预签名展示，数据库只存 COS key |
| 📦 全程幂等 | 支付、退款、核销幂等处理；下单支持 `Idempotency-Key` |

---

## 🏗️ 技术栈

### PC 管理后台

Vue3 + Vite + TypeScript + Element-Plus + ECharts + Pinia + Vue Router + Axios

### 业务后端 + AI 模块

Python 3.11 + FastAPI + SQLAlchemy 2.0（异步）+ asyncmy + alembic + redis-py + pyjwt + passlib[bcrypt] + httpx + apscheduler + loguru + LangChain + LangGraph + Milvus

### 存储与中间件

| 组件 | 说明 |
| --- | --- |
| **MySQL 8.0** | 业务数据（金额统一 `DECIMAL(10,2)`，订单逻辑作废） |
| **Milvus Lite** | 向量库（本地文件 `backend/data/milvus.db`，Collection `knowledge_chunk`，单 worker 限制） |
| **Redis** | JWT 登录会话、取餐码序号自增、订单超时 ZSet、幂等锁；**未启动时自动降级**（见「鉴权与会话」） |
| **腾讯云 COS** | 商品图片 / 售后凭证（数据库只存 key，接口返回预签名 URL） |

---

## 🧩 总体架构

```
┌────────────────────────────────────────────────────────────┐
│                     PC 管理后台（Vue3 + Element-Plus）      │
└────────────────────────┬───────────────────────────────────┘
                         │ HTTP / JWT（/api/v1）
┌────────────────────────▼───────────────────────────────────┐
│           单 FastAPI 应用（业务 + AI 共用一套 Python 环境）  │
│  /api/v1/auth     登录 / 当前用户 / 登出                     │
│  /api/v1/goods|combos|categories|orders|coupons|...          │
│  /api/v1/statistics|raw-materials|users|shop-config|agreements│
│  /api/v1/kb|sensitive-words|ai/chat|agent/*                  │
└───────────┬───────────────────────────┬────────────────────┘
            │                           │
┌───────────▼──────────┐    ┌───────────▼────────────────────┐
│ MySQL（业务数据）    │    │ Milvus Lite（知识库向量）        │
│ Redis（会话/序号/锁）│    │ COS（图片/附件）                 │
└──────────────────────┘    └────────────────────────────────┘
```

---

## 📁 目录结构

```
guoerbake/
├── backend/                      # 业务后端 + AI 模块（单份 requirements.txt）
│   ├── app/
│   │   ├── api/                  # 路由层（统一挂 /api/v1 前缀）
│   │   ├── core/                 # 配置、JWT、异常、日志、鉴权依赖
│   │   ├── models/               # SQLAlchemy 模型
│   │   ├── schemas/              # Pydantic 出入参
│   │   ├── services/             # 业务逻辑（订单状态机、优惠券、统计、AI 客服…）
│   │   ├── repositories/         # 数据访问层
│   │   ├── tasks/                # 定时任务（待支付订单超时关闭等）
│   │   ├── integrations/         # 微信 / 腾讯云 COS 客户端
│   │   ├── ai/                   # RAG + LangChain + LangGraph（agents / milvus / embedding）
│   │   ├── data/                 # 运行时数据（milvus.db、ai_sessions/*.json）
│   │   └── main.py               # 应用入口（lifespan + 事务中间件 + 路由注册）
│   ├── alembic/                  # 数据库迁移
│   ├── tests/
│   ├── requirements.txt
│   ├── .env.example
│   └── smoke_test.py / integration_test.py
│
├── frontend/                     # PC 管理后台
│   ├── src/
│   │   ├── api/                  # Axios 接口封装（goods / order / coupon / kb / sensitiveWord …）
│   │   ├── views/                # 页面（见「后台页面清单」）
│   │   ├── layouts/              # AdminLayout（侧边栏 / 顶栏 / 面包屑）
│   │   ├── components/           # 公共组件
│   │   ├── stores/               # Pinia
│   │   └── router/               # 路由与菜单配置
│   ├── vite.config.ts
│   └── package.json
│
├── docs/                         # 需求、架构、接口、测试报告
├── start.ps1 / 一键启动.bat       # 一键启动后端 + 前端
└── README.md
```

---

## 🖥️ 后台页面清单

| 菜单 | 路由 | 说明 |
| --- | --- | --- |
| 数据看板 | `/dashboard` | 核心指标卡片与概览 |
| 套餐管理 | `/combos` | 套餐 CRUD、明细商品 |
| 商品管理 | `/goods` | 商品 CRUD、动态规格、上下架、克隆 |
| 分类管理 | `/categories` | 分类 CRUD、规格模板 |
| 订单管理 | `/orders` | 订单列表/详情、接单、出餐、完成、导出 |
| 退款台账 | `/refunds` | 退款记录查询 |
| 数据统计 | `/statistics` | 时间范围趋势、热销、分布、经营汇总、导出 |
| 优惠券管理 | `/coupons` | 优惠券 CRUD、适用范围（全店 / 指定分类 / 指定商品多选） |
| 成本核算 | `/raw-materials/materials`、`/purchases`、`/recipes` | 原料、采购记录、配方管理 |
| 店铺配置 | `/shop-config` | 店铺信息、营业时间、运费、自提点、公告、定金 |
| 客服管理 | `/kb`、`/sensitive-words` | 知识库管理、敏感词管理 |

侧边栏菜单由 `frontend/src/router/index.ts` 的 `meta.title / icon / isGroup` 驱动，分组菜单渲染在 `layouts/AdminLayout.vue`。

---

## 🚀 快速开始

### 环境要求

| 组件 | 版本 |
| --- | --- |
| Python | 3.11+ |
| Node.js | 18+ |
| MySQL | 8.0 |
| Redis | 7+（可选，未启动时功能自动降级） |

### 1. 后端 + AI 模块

```bash
cd backend

# 1) 安装依赖（示例：conda 环境 venv_guoer 或 venv）
pip install -r requirements.txt

# 2) 配置环境变量
copy .env.example .env
# 关键项：MYSQL_HOST / MYSQL_PORT / MYSQL_USER / MYSQL_PASSWORD / MYSQL_DB
#        REDIS_HOST / REDIS_PORT / JWT_SECRET
#        MILVUS_MODE=lite / MILVUS_DB_PATH=./data/milvus.db
#        LLM_API_KEY / LLM_BASE_URL / LLM_MODEL / EMBED_*
#        COS_SECRET_ID / COS_SECRET_KEY / COS_BUCKET / COS_REGION

# 3) 初始化 / 升级表结构
alembic upgrade head

# 4) 启动（Milvus Lite 必须单 worker）
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

- Swagger：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/health
- 默认管理员：`admin / 123456`（首次登录后请自行修改）

> 一键启动（后端 + 前端，自动清理 Milvus LOCK 与 Vite 缓存）：
> `powershell -ExecutionPolicy Bypass -File start.ps1`

### 2. PC 管理后台

```bash
cd frontend
npm install
# .env 中配置 VITE_API_BASE=http://127.0.0.1:8000/api/v1
npm run dev
```

访问 http://localhost:5173/login 。

---

## 🔌 接口规范

- **统一前缀**：`/api/v1/`（健康检查除外：`/health`）
- **统一返回**：`{ code, msg, data }`
- **业务异常**：HTTP 200 + 业务码（`40001` 参数/业务错误、`40401` 不存在、`50001` 系统异常）；鉴权失败返回 HTTP 401，权限不足返回 HTTP 403
- **鉴权**：`Authorization: Bearer <jwt>`，接口层按 `buyer / merchant / admin` 校验角色
- **分页**：`page` / `page_size`
- **幂等**：下单支持 `Idempotency-Key` 请求头

### 主要接口分组

| 分组 | 路径 |
| --- | --- |
| 认证 | `POST /auth/admin-password-login`、`POST /auth/wx-login`、`POST /auth/merchant-login`、`GET /auth/me`、`POST /auth/logout` |
| 商品 / 分类 / 套餐 | `/goods`、`/categories`、`/combos`、`/public/goods`、`/public/categories` |
| 订单 / 退款 | `/orders`、`/orders/me`、`/merchant/orders/*`、`/admin/orders`、`/orders/export`、`/refunds/list` |
| 优惠券 | `GET/POST /coupons`、`GET/PUT/DELETE /coupons/{id}` |
| 统计 | `/statistics/dashboard|overview|trend|trend-periodic|hot-goods|delivery-type|status-count|operating-summary|export`（多数需 `start_date` / `end_date`） |
| 成本核算 | `/raw-materials/materials`、`/purchases`、`/recipes`、`/recipes/upsert`、`/costs/*` |
| 店铺配置 / 协议 | `/shop-config`、`/agreements` |
| 客服管理 | `GET/POST /sensitive-words`、`PUT /sensitive-words/{id}`、`PUT /sensitive-words/{id}/toggle`、`DELETE /sensitive-words/{id}`、`/kb/documents*` |
| AI 客服 | `POST /ai/chat`、`GET /ai/chat/history/{session_id}`、`POST /agent/intent`、`POST /agent/aftersale-judge`、`POST /agent/remark-parse`、`POST /agent/workflow`、`POST /agent/aftersale/chat` |
| 文件 | `POST /cos/upload/goods`、`POST /cos/upload/aftersale`、`GET /cos/presign` |

---

## 🎫 优惠券适用范围与下单校验

- `coupon.scope`：`0` 全店通用 / `1` 指定分类 / `2` 指定商品
- `coupon.scope_ids`：JSON 数组，`scope=1` 存分类 id 列表、`scope=2` 存商品 id 列表、`scope=0` 存 `[]`
- 后台新增/编辑时后端校验 id 真实存在且非空；`percent` 折扣百分比限制 `0 < value ≤ 100`（80 表示 8 折）
- 下单入参可带 `user_coupon_id`（券实例 id），后端校验：归属当前买家、未使用、券实例与模板双重有效期、模板启用 → 按范围计算「命中商品金额」→ 与 `min_amount` 比较 → 计算优惠并核销（`status=1`、`used_at`、`used_order_id`）
- 计算口径：**仅命中分类/商品的金额参与门槛判断与优惠计算**；固定金额优惠不超过命中金额，百分比优惠四舍五入到分

> 已有数据库升级需执行：
> ```sql
> ALTER TABLE coupon ADD COLUMN scope_ids JSON NULL COMMENT '适用范围 id 数组' AFTER scope;
> ```

---

## 🛡️ 鉴权与会话

- JWT 登录后写入 Redis 会话键 `auth:session:<token>`，`GET /auth/*` 等鉴权接口会校验会话是否有效
- `POST /auth/logout` 删除 Redis 会话；**Redis 未启动时降级为进程内黑名单**，旧 token 立即失效（单 worker、进程重启后清空；建议生产启动 Redis）
- 前端路由守卫按本地 token 判断，后端每个接口独立鉴权，不存在“前端隐藏即安全”

---

## 🤖 客服管理与 AI 客服

### 知识库管理（RAG）

- 文档：上传（txt/docx/md/pdf 等，解析 → 切分 → Embedding → 写入 Milvus）或手动录入
- 列表 / 详情 / 切片查看 / 启用停用 / 删除；Milvus Collection `knowledge_chunk`
- 服务启动与检索前会自动 `load_collection`，避免 Milvus Lite 重启后 collection 处于 `released` 导致问答 500

### 敏感词管理

- 字段：`word`、`category`（allergen / spicy / urgency / complaint）、`level`（high / medium / low）、`enabled`、`remark`
- 支持关键词 / 分类 / 级别 / 状态筛选，新增、编辑、删除、启用停用
- `POST /api/v1/ai/chat` 对话前匹配启用中的 `level=high` 敏感词，命中直接返回 `handoff_requested=true` 的转人工话术，跳过向量检索与 LLM

### Agent 接口

| Agent | 接口 |
| --- | --- |
| 咨询意图 | `POST /agent/intent`、`POST /agent/workflow` |
| 多轮售后 StateGraph | `POST /agent/aftersale/chat`、`GET /agent/aftersale/session/{session_id}` |
| 售后单轮判定 | `POST /agent/aftersale-judge` |
| 订单备注解析 | `POST /agent/remark-parse` |

多轮售后会话持久化在 `backend/data/ai_sessions/<session_id>.json`，每轮读写，服务重启不丢上下文。

---

## 📊 核心数据表（MySQL）

| 表 | 说明 |
| --- | --- |
| `user` | 用户（openid、username、role、商家白名单） |
| `category` / `goods` / `goods_spec_dim` / `goods_spec_option` / `goods_sku` | 分类、商品与动态规格子表 |
| `combo` / `combo_item` | 套餐与明细 |
| `order` / `order_item` / `payment` / `refund_record` | 订单（逻辑作废 `is_void`）、明细、支付、退款 |
| `pickup_code` | 取餐码（Redis INCR + 唯一索引兜底） |
| `coupon` / `user_coupon` | 优惠券模板（含 `scope`、`scope_ids`）/ 用户券实例 |
| `raw_material` / `purchase` / `goods_recipe` | 原料、采购、配方 |
| `shop_config` / `agreement` | 店铺配置 / 协议 |
| `ai_doc` | 知识库文档元信息（切片存 Milvus） |
| `sensitive_word` | 敏感词库（分类、等级、启停） |

金额字段统一 `DECIMAL(10,2)`，**禁止 float**；订单禁止物理删除。

---

## ⚠️ 关键技术约束

| # | 约束 |
| --- | --- |
| 1 | 动态规格：禁止写死 `size` / `flavor` 字段，前端按接口动态渲染 |
| 2 | 商品参数修改仅对新订单生效，历史订单不受影响 |
| 3 | 订单禁止物理删除，只允许逻辑作废 `is_void` |
| 4 | 文件上传：≤5MB，仅允许 jpg / jpeg / png / webp，服务端校验真实格式 |
| 5 | 支付、退款、核销全部幂等，防重复扣款 / 重复核销 |
| 6 | AI 只输出建议，业务写操作全部人工终审 |
| 7 | 前端角色隐藏不等于安全，后端每个接口必须鉴权 |
| 8 | 取餐码只展示数字文本，仅支持手动录入核销 |
| 9 | **Milvus Lite + AI 会话文件 = 单 worker 硬约束**（`--workers 1`） |
| 10 | 写请求事务在响应发送前提交（`main.py` 事务中间件），保证「保存后立即读取」可见 |

---

## 🧪 测试与质量

- 后端冒烟：`backend/smoke_test.py`、`backend/integration_test.py`
- 测试报告：`docs/PC 管理后台 MVP 冒烟测试报告1.md`、`docs/后端冒烟测试最终报告.md`、`docs/集成测试最终报告 —— 1218 通过.md`
- 已修复的冒烟问题：
  1. 写操作提交晚于响应 → 保存后立即读取偶发「不存在/旧数据」（已改为响应前提交）
  2. 图片预签名就地改写 ORM → 商品主图被写入临时签名 URL、套餐保存 `Data too long`（已改为只读展示，不写回库）
  3. Milvus collection `released` 导致 AI 客服 500 / 切片为空（连接与检索前自动 load）
  4. 优惠券百分比缺后端上限校验（已限制 ≤100）
  5. 登出后旧 token 仍有效（Redis 会话校验 + 进程内黑名单兜底）

---

## 📆 版本状态

| 阶段 | 内容 |
| --- | --- |
| **已完成（MVP）** | PC 后台（看板、商品/分类/套餐、订单/退款、统计与导出、优惠券含适用范围、成本核算、店铺配置）、FastAPI 业务后端、JWT 角色鉴权、COS 上传、RAG 知识库客服、高危敏感词转人工、敏感词管理页、Agent 接口、Milvus Lite |
| **规划中** | 小程序双端、AI 日报、知识库 rerank、批量改价、素材库、操作日志、多账号权限、骑手端、短信通知 |

---

## 📄 文档位置

- [功能需求文档](docs/果儿食光智订管理系统功能需求.md)
- [技术栈与架构方案](docs/果儿食光智订管理系统%20——%20技术栈与架构方案文档.md)
- [接口文档](docs/接口文档.md)
- [AI 使用说明](docs/AI_USAGE.md)
- [PC 管理后台 MVP 冒烟测试报告](docs/PC%20管理后台%20MVP%20冒烟测试报告1.md)
- [后端冒烟测试最终报告](docs/后端冒烟测试最终报告.md)
- [集成测试最终报告](docs/集成测试最终报告%20——%201218%20通过.md)
