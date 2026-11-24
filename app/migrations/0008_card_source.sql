-- 0008_card_source.sql
-- 卡的来源原话：支撑这张卡的那句对话原文，以及这句话是谁说的。
-- 用途：区分「学生自己先想出来的」和「老师先讲的」，让「自己悟的」卡可以被核验、
-- 也可以被 UI 用金色边框单独标出来。
-- 注意：不要在脚本里写 PRAGMA（db.migrate 会在事务外处理）。

ALTER TABLE card ADD COLUMN source_quote TEXT;
ALTER TABLE card ADD COLUMN source_role TEXT;
