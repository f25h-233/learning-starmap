-- 0007_consumption.sql — M1.5：自动收下、本场收据、星座、生命周期、指标
--
-- 三件事：
--   1. card 增加「这张卡是谁收下的、什么时候」——24h 撤销的判据
--   2. 新增 session_digest / card_theme / card_theme_link——消费层的组织
--   3. 重建 ui_event 以加入 digest_view / theme_view
--      （SQLite 改不了 CHECK 约束，只能重建表；老数据原样迁移，GC15 允许「新文件重建」）

ALTER TABLE card ADD COLUMN accepted_by TEXT;      -- 'auto' | 'user' | NULL（本轮之前的历史卡）
ALTER TABLE card ADD COLUMN accepted_at TEXT;

CREATE TABLE IF NOT EXISTS session_digest (
  id         INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  status     TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok','fallback')),
  items_json TEXT NOT NULL,          -- [{name, takeaway, kind:'main'|'basic', card_ids:[...]}]
  model      TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_session_digest_session ON session_digest(session_id);

CREATE TABLE IF NOT EXISTS card_theme (
  id         INTEGER PRIMARY KEY,
  subject_id INTEGER NOT NULL REFERENCES subject(id) ON DELETE CASCADE,
  name       TEXT NOT NULL,
  summary    TEXT,                   -- 一行 takeaway
  origin     TEXT NOT NULL DEFAULT 'digest' CHECK (origin IN ('digest','manual')),
  status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_card_theme_subject ON card_theme(subject_id, status);

CREATE TABLE IF NOT EXISTS card_theme_link (
  id         INTEGER PRIMARY KEY,
  theme_id   INTEGER NOT NULL REFERENCES card_theme(id) ON DELETE CASCADE,
  card_id    INTEGER NOT NULL REFERENCES card(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  UNIQUE (theme_id, card_id)
);
CREATE INDEX IF NOT EXISTS ix_card_theme_link_card ON card_theme_link(card_id);

ALTER TABLE ui_event RENAME TO ui_event_old;

CREATE TABLE ui_event (
  id         INTEGER PRIMARY KEY,
  kind       TEXT NOT NULL
             CHECK (kind IN ('tree_view','node_view','cards_view','card_view','search','search_open',
                             'digest_view','theme_view')),
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  session_id INTEGER REFERENCES session(id) ON DELETE SET NULL,
  message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  node_id    INTEGER REFERENCES node(id) ON DELETE SET NULL,
  card_id    INTEGER REFERENCES card(id) ON DELETE SET NULL,
  query      TEXT,
  created_at TEXT NOT NULL
);

INSERT INTO ui_event (id, kind, subject_id, session_id, message_id, node_id, card_id, query, created_at)
  SELECT id, kind, subject_id, session_id, message_id, node_id, card_id, query, created_at
  FROM ui_event_old;

DROP TABLE ui_event_old;

CREATE INDEX IF NOT EXISTS ix_ui_event_kind_time ON ui_event(kind, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ui_event_subject_time ON ui_event(subject_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ui_event_card ON ui_event(card_id, created_at DESC);
