-- ============================================================
-- 阶段3：category 表加 spec_template 规格模板字段
-- 直接在数据库执行即可
-- ============================================================

ALTER TABLE `category`
  ADD COLUMN `spec_template` JSON NULL COMMENT '规格模板 JSON，结构同 goods.dimensions';
