-- 0003_material_scanned.sql
--
-- 扫描件不是「解析失败」。它是**一份只有图像的文本材料**——
-- 原生多模态模型能直接读图，所以它的状态应该叫 scanned，而不是 failed。
--
-- SQLite 改不了 CHECK 约束，只能重建表：
-- 建新表 → 拷数据 → 删旧表 → 改名 → 重建索引。期间关外键，避免触发 node_source 的 ON DELETE。

PRAGMA foreign_keys = OFF;

CREATE TABLE material_new (
  id          INTEGER PRIMARY KEY,
  subject_id  INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  kind        TEXT NOT NULL DEFAULT 'other'
              CHECK (kind IN ('program','syllabus','textbook','course_index','notes','other')),
  title       TEXT NOT NULL,
  filename    TEXT,
  mime        TEXT,
  size_bytes  INTEGER,
  sha256      TEXT,
  -- 材料只有两种形态：有文字层（parsed）/ 只有图像（scanned）。
  -- 没有 failed——读不出文字不是材料坏了；真正的失败发生在调用模型那一刻。
  status      TEXT NOT NULL DEFAULT 'pending'
              CHECK (status IN ('pending','scanned','parsed')),
  parse_note  TEXT,
  text_path   TEXT,
  text_chars  INTEGER,
  page_count  INTEGER,                      -- PDF 总页数，读图时要用
  created_at  TEXT NOT NULL
);

INSERT INTO material_new
  (id, subject_id, kind, title, filename, mime, size_bytes, sha256,
   status, parse_note, text_path, text_chars, page_count, created_at)
SELECT
   id, subject_id, kind, title, filename, mime, size_bytes, sha256,
   CASE WHEN status = 'failed' THEN 'scanned' ELSE status END,
   parse_note, text_path, text_chars, NULL, created_at
FROM material;

DROP TABLE material;
ALTER TABLE material_new RENAME TO material;

CREATE INDEX IF NOT EXISTS ix_material_subject ON material(subject_id, kind);

PRAGMA foreign_keys = ON;
