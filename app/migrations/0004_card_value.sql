-- 0004_card_value.sql
-- 卡片凭什么被记下来，要能解释。
-- signal = 值钱信号（stuck_then_solved / error_corrected / self_derived / transferable / context_only）
-- value_score = 模型给的可记价值（0~1），只作为分档过滤的辅助，不展示成「分数」

ALTER TABLE card ADD COLUMN signal TEXT;
ALTER TABLE card ADD COLUMN value_score REAL;
ALTER TABLE card ADD COLUMN value_reason TEXT;  -- 一句话：凭什么值得记
