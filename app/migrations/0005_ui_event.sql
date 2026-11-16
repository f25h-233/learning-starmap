-- 0005_ui_event.sql — 最小埋点：谁在什么时候看了什么（spec §17.4 的三个数）
--
-- 为什么和 evidence 分家（spec §6.4 D2）：evidence 是**评分事件**的语义，
-- 「看了一眼」不是提取；混进去会让 GC7（grade IS NULL ≠ 0）失去判据。
-- 这张表只回答「有没有回看」「有没有在十秒内找回」，不参与任何 S/D 计算。

CREATE TABLE IF NOT EXISTS ui_event (
  id         INTEGER PRIMARY KEY,
  kind       TEXT NOT NULL
             CHECK (kind IN ('tree_view','node_view','cards_view','card_view','search','search_open')),
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  session_id INTEGER REFERENCES session(id) ON DELETE SET NULL,
  message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  node_id    INTEGER REFERENCES node(id) ON DELETE SET NULL,
  card_id    INTEGER REFERENCES card(id) ON DELETE SET NULL,
  query      TEXT,                                  -- 搜索词原样；只有 search / search_open 用
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_ui_event_kind_time ON ui_event(kind, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ui_event_subject_time ON ui_event(subject_id, created_at DESC);
