-- 0013_llm_call_timing.sql — 把「慢在哪一段」记进账本
--
-- 背景（2026-12-13）：
--   用户反复报「连接超时」。可旧的 `latency_ms` 只有一个总数字，分不清是
--   DNS 慢、TCP 慢、TLS 慢，还是模型生成慢。odproxy 对 amr-link 的实测里
--   TLS 握手单次 0.8–3.9s，是首字慢的大头；不分段就永远只能在「感觉慢」上打转。
--
--   这两列都由 app/transport.py 的阶段计时填充：
--     connect_ms     建连（DNS+TCP+TLS）总计；连接复用时为 NULL（没建连）
--     first_delta_ms 从发请求到**第一个非空 delta** 的时间；流式才填
--   两者都可空：老记录、mock provider、复用连接的请求都没有意义可填。

ALTER TABLE llm_call ADD COLUMN connect_ms INTEGER;
ALTER TABLE llm_call ADD COLUMN first_delta_ms INTEGER;
