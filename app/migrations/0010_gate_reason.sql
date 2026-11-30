-- M2 闸门：gate_log 补两列
--   1. reason   —— 为什么拦/为什么没拦。**不加 CHECK**：加了将来加新原因
--                  就要再来一次重建表的迁移（GC15），校验放在应用层。
--   2. strictness —— 当时用的档位名。threshold 列（0009）存的是实际生效的
--                    节点覆盖阈值；档位名给人看，数值给复盘。
--
-- 注意：不要在脚本里写 PRAGMA（db.migrate 在事务外处理，事务内的 PRAGMA 是空操作）。

ALTER TABLE gate_log ADD COLUMN reason     TEXT;
ALTER TABLE gate_log ADD COLUMN strictness TEXT;
