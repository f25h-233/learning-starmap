-- 0006_card_short_title.sql
-- 标题之上再加一层 4–10 字短句柄，只用于列表扫描；
-- 完整 claim 仍保留在 title，点击后必须能看到，不能只存句柄。

ALTER TABLE card ADD COLUMN short_title TEXT;
