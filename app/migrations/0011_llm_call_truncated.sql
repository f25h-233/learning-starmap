-- 0011_llm_call_truncated.sql — 输出被 max_tokens 腰斩时，账本要能记下来
--
-- 背景（2026-12-01 真实事故）：
--   聊天预算写死 4000，思考 token 从同一份预算里扣。真实库 message#170 / #176 的
--   正文断在半句、#178 干脆一个字没剩，而 `llm_call.status` 全写着 'ok'，
--   事后完全查不出来。修法是「截断记 `status='truncated'`」——但 0001 把枚举
--   钉死成 ('ok','error')，插入会抛 CHECK 冲突，又被 `_log_call` 的
--   `except Exception: pass` 吞掉 → 一条截断日志都不会落库。
--
-- SQLite 改不了 CHECK，只能重建表（与 0007 重建 ui_event 同一个做法，GC15 允许）。
-- llm_call 没有被任何表外键引用，重建不影响别的表。

ALTER TABLE llm_call RENAME TO llm_call_old;

CREATE TABLE llm_call (
  id            INTEGER PRIMARY KEY,
  task          TEXT NOT NULL,
  provider      TEXT,
  model         TEXT,
  status        TEXT NOT NULL CHECK (status IN ('ok','error','truncated')),
  error         TEXT,
  tokens_in     INTEGER,
  tokens_out    INTEGER,
  latency_ms    INTEGER,
  session_id    INTEGER,
  request_json  TEXT,
  response_text TEXT,
  created_at    TEXT NOT NULL
);

INSERT INTO llm_call (id, task, provider, model, status, error, tokens_in, tokens_out,
                      latency_ms, session_id, request_json, response_text, created_at)
  SELECT id, task, provider, model, status, error, tokens_in, tokens_out,
         latency_ms, session_id, request_json, response_text, created_at
  FROM llm_call_old;

DROP TABLE llm_call_old;

-- 索引随旧表一起被 DROP，重建（0007 的顺序：先 DROP 再 CREATE）
CREATE INDEX IF NOT EXISTS ix_llm_call_task ON llm_call(task, created_at DESC);
