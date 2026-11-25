-- 0009_tutor.sql — M1.6：教学法引擎需要的结构
--
-- 四件事：
--   1. gate_log 加 threshold / phase —— M2 要「记阈值」，现表只有 score
--   2. card 加 source_quote_verified —— 原话是否在本轮 transcript 里逐字对上
--   3. evidence 重建：放开 kind 到 tutor_*，**并加 node_id**（不然「判过没有」只能按学科统计，
--      一次通过就把全科的前置缺口永久抹掉）
--   4. 新增 session_receipt —— 本场学习记录（预览 → 确认 → 保存两道门）
--
-- 注意：不要在脚本里写 PRAGMA（db.migrate 在事务外处理，事务内的 PRAGMA 是空操作）。

ALTER TABLE gate_log ADD COLUMN threshold REAL;
ALTER TABLE gate_log ADD COLUMN phase    TEXT;

ALTER TABLE card ADD COLUMN source_quote_verified INTEGER;   -- NULL 没校验过 / 1 对上 / 0 对不上

-- SQLite 改不了 CHECK 约束（GC15）：重建表并原样迁移旧行
ALTER TABLE evidence RENAME TO evidence_old;

CREATE TABLE evidence (
  id         INTEGER PRIMARY KEY,
  kind       TEXT NOT NULL
             CHECK (kind IN ('gate_attempt','gate_open','quiz_answer','manual_mark','session_turn',
                             'tutor_verify','tutor_attempt','tutor_skip')),
  card_id    INTEGER REFERENCES card(id) ON DELETE CASCADE,
  problem_id INTEGER REFERENCES problem(id) ON DELETE SET NULL,
  node_id    INTEGER REFERENCES node(id) ON DELETE SET NULL,
  session_id INTEGER REFERENCES session(id) ON DELETE SET NULL,
  message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  grade      REAL,
  grade_kind TEXT NOT NULL DEFAULT 'none'
             CHECK (grade_kind IN ('binary','partial','disputed','none')),
  detail     TEXT,
  source     TEXT NOT NULL DEFAULT 'system' CHECK (source IN ('ai','user','system')),
  created_at TEXT NOT NULL
);

INSERT INTO evidence (id, kind, card_id, problem_id, session_id, message_id,
                      grade, grade_kind, detail, source, created_at)
  SELECT id, kind, card_id, problem_id, session_id, message_id,
         grade, grade_kind, detail, source, created_at
  FROM evidence_old;

DROP TABLE evidence_old;

CREATE INDEX IF NOT EXISTS ix_evidence_card ON evidence(card_id, created_at);
CREATE INDEX IF NOT EXISTS ix_evidence_session_kind ON evidence(session_id, kind, created_at);
CREATE INDEX IF NOT EXISTS ix_evidence_node ON evidence(node_id, kind, created_at);

CREATE TABLE IF NOT EXISTS session_receipt (
  id           INTEGER PRIMARY KEY,
  session_id   INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
  status       TEXT NOT NULL DEFAULT 'preview' CHECK (status IN ('preview','saved')),
  payload_json TEXT NOT NULL,
  model        TEXT,
  created_at   TEXT NOT NULL,
  saved_at     TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_session_receipt_session ON session_receipt(session_id);
