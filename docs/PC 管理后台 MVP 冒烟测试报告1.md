# PC 管理后台 MVP 冒烟测试报告1

测试环境：后端 `127.0.0.1:8000`（运行中）+ 前端 `127.0.0.1:5173` + MySQL 3310 + Milvus Lite。全程未修改业务代码；测试产生的数据已清理。

## 总体结论：**未通过**（发现 3 个 P1 阻断问题、2 个 P2 问题）

## 分模块结果

| 模块                                                         | 结果       | 说明                                                         |
| ------------------------------------------------------------ | ---------- | ------------------------------------------------------------ |
| 鉴权与权限拦截                                               | ✅ 通过     | 匿名访问后台接口 401；买家 token 访问商家/后台接口 403；伪造 token 401；错误密码被拒；admin 登录 + `/auth/me` 身份回填正常 |
| 登录页 / 侧边栏 / 页面渲染                                   | ✅ 通过     | 浏览器实测 admin/123456 登录跳转 /dashboard；「客服管理」分组含知识库管理、敏感词管理；/sensitive-words 表格与按钮正常、无控制台报错 |
| 分类 / 商品 / 优惠券 / 敏感词 / 原料 / 采购 / 配方 / 店铺配置 / 用户白名单 | ✅ 通过     | 新增、编辑、详情回填、启停、克隆、规格维度、价格字符串、券适用范围（指定分类/指定商品、空范围与不存在 id 拦截）均正常 |
| **套餐管理编辑**                                             | ❌ **P1**   | 任意字段保存失败（详见问题 2）                               |
| 表单校验                                                     | ⚠️ 基本通过 | 必填缺失 422、非法枚举/非法 JSON 正常；**百分比 >100 后端未拦截**（P2） |
| 导出                                                         | ✅ 通过     | `/orders/export`、`/statistics/export` 均返回合法 xlsx（带日期参数） |
| 文件上传                                                     | ✅ 通过     | COS 上传 / 预签名成功；知识库手动文档、txt 上传、切片、停用成功 |
| 客服管理模块                                                 | ⚠️ 部分通过 | 高危敏感词 → 自动转人工 PASS；售后多轮鉴权 PASS；**FAQ 知识库问答 500**（P1） |
| 页面接口连通                                                 | ✅ 通过     | 看板/统计 7 个接口（需 start_date/end_date）、订单、退款、分类、商品、套餐、优惠券、原料、采购、配方（需 goods_id）、店铺配置、协议、知识库、敏感词、用户列表全部 200 |
| 前端表单（敏感词页实测）                                     | ✅ 通过     | 空值提交提示「请输入敏感词」且弹窗不关闭；新增保存后列表出现新行；删除成功 |

## 存在的问题

### P1-1 写操作在响应发出后才提交：保存后立即读取必然读到旧数据

- **证据**：连续 3 次「POST /categories → 立即 GET /categories/{id}」全部返回 `40401 分类不存在`（耗时 4~11ms），延迟 0.6s 后同一 id 查询 `code=0`；「创建套餐 → 立即 PUT」返回 `40401 套餐不存在`。
- **原因**：session.py 中 `get_db` 在 `yield` 之后才 `commit()`，而 FastAPI 在响应发出后才执行依赖清理，客户端抢先读会命中未提交数据；commit 若失败，响应已发出，连接被直接断开（客户端表现为请求无响应）。
- **影响**：保存后立刻刷新详情/列表、创建后马上编辑等场景会偶发「不存在 / 旧数据」；错误也无法可靠返回给前端。
- **复现**：`POST /api/v1/categories` 后不等待直接 `GET /api/v1/categories/{id}`。

### P1-2 图片签名就地改写 ORM，编辑即写坏数据 / 套餐保存直接失败

- **证据**：商品仅改标题后，数据库 `goods.main_image_url` 变为长度 309 的 `https://...&q-sign-time=...` 签名 URL；套餐编辑时日志明确报 `DataError(1406, "Data too long for column 'main_image_url'")`，且 `combo.main_image_url` 为 `varchar(255)`。
- **原因**：`_presign_combo` / `_presign_goods_images` 直接改写 ORM 对象属性，`update()` 复用该对象 flush 时把签名 URL 写回库。
- **影响**：商品主图 1 小时后签名过期 → 图片 404；**套餐编辑任何字段都无法保存**（UI 保存会失败）。

### P1-3 AI 客服知识库问答 500

- **证据**：`POST /api/v1/ai/chat`（普通问题）返回 `{"code":50001,"msg":"系统繁忙"}`；日志根因：`MilvusException: Collection 'knowledge_chunk' is in state 'released'; call load() before search/get/query`。
- **对照**：高危敏感词转人工正常返回 `handoff_requested: true`（不依赖向量检索）；知识库上传/切片正常。
- **影响**：客服管理模块的 RAG 问答不可用，需检索前 `load()` 或重建索引。

### P2-1 优惠券百分比未做 ≤100 后端校验

`POST /coupons {"discount_type":"percent","discount_value":"120"}` 创建成功（前端已限制 100）。下单侧会把优惠封顶/归零，但数据本身非法，建议 Service 增加上限校验。

### P2-2 登出后旧 token 仍有效

`POST /auth/logout` 返回成功，但同一 token 继续访问 `/auth/me` 返回 200；无黑名单/失效机制（前端删本地 token 后影响有限）。

### 说明（非缺陷）

- 业务异常统一「HTTP 200 + 业务码」（40001/40401），前端拦截器按 code 处理，行为一致。
- 统计接口不传 `start_date/end_date` 返回 422，属参数设计；前端已带参。
- `/merchant/orders` 在 admin 下 total=0、`/admin/orders` total=1，符合角色隔离。

## 本地验证方式

1. 保持后端 `uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1`、前端 `npm run dev` 运行。
2. 管理后台 `http://localhost:5173/login`，`admin / 123456`。
3. 逐条复现：
   - P1-1：Postman/PowerShell 先 `POST /api/v1/categories`，立刻 `GET /api/v1/categories/{返回id}` → 40401；等 1 秒再查 → 正常。
   - P1-2：商品编辑保存后执行 `SELECT main_image_url FROM goods WHERE id=?` → 变成长签名 URL；套餐编辑保存 → 页面报错，`backend/logs/error.log` 出现 `Data too long for column 'main_image_url'`。
   - P1-3：`POST /api/v1/ai/chat {"message":"你们营业时间？"}` → 50001；日志出现 `knowledge_chunk ... released`。
   - P2-1：`POST /api/v1/coupons` 用 `discount_type=percent, discount_value=120` → 创建成功。
   - P2-2：登出后拿旧 token 调 `GET /api/v1/auth/me` → 仍 200。
4. UI 常规链路可验证通过项：敏感词页新增（空值校验）→ 保存 → 列表出现 → 删除；侧边栏「客服管理」二级菜单与页面渲染。

怎么样