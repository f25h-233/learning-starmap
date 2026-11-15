-- 0002_search.sql — 检索层（关键词那一路）
--
-- 为什么必须 trigram：SQLite FTS5 默认分词器 unicode61 对中文完全失效，
-- `match '洛必达'` 返回空且不报错（本机 SQLite 3.50.4 实测）。
-- 代价：trigram 只索引 >= 3 个字（字符）的片段，两个字的查询命中不了。
--
-- 这两张是 external content 表：正文仍存在 card / node 里，
-- FTS 只是索引；它可随时 `INSERT INTO xxx_fts(xxx_fts) VALUES('rebuild')` 重建。

CREATE VIRTUAL TABLE IF NOT EXISTS card_fts USING fts5(
  title,
  trigger_text,
  action,
  product,
  failure,
  tags,
  content='card',
  content_rowid='id',
  tokenize='trigram'
);

CREATE TRIGGER IF NOT EXISTS card_fts_ai AFTER INSERT ON card BEGIN
  INSERT INTO card_fts(rowid, title, trigger_text, action, product, failure, tags)
  VALUES (new.id, new.title, new.trigger_text, new.action, new.product, new.failure, new.tags);
END;

CREATE TRIGGER IF NOT EXISTS card_fts_ad AFTER DELETE ON card BEGIN
  INSERT INTO card_fts(card_fts, rowid, title, trigger_text, action, product, failure, tags)
  VALUES ('delete', old.id, old.title, old.trigger_text, old.action, old.product, old.failure, old.tags);
END;

CREATE TRIGGER IF NOT EXISTS card_fts_au AFTER UPDATE ON card BEGIN
  INSERT INTO card_fts(card_fts, rowid, title, trigger_text, action, product, failure, tags)
  VALUES ('delete', old.id, old.title, old.trigger_text, old.action, old.product, old.failure, old.tags);
  INSERT INTO card_fts(rowid, title, trigger_text, action, product, failure, tags)
  VALUES (new.id, new.title, new.trigger_text, new.action, new.product, new.failure, new.tags);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS node_fts USING fts5(
  title,
  summary,
  content='node',
  content_rowid='id',
  tokenize='trigram'
);

CREATE TRIGGER IF NOT EXISTS node_fts_ai AFTER INSERT ON node BEGIN
  INSERT INTO node_fts(rowid, title, summary) VALUES (new.id, new.title, new.summary);
END;

CREATE TRIGGER IF NOT EXISTS node_fts_ad AFTER DELETE ON node BEGIN
  INSERT INTO node_fts(node_fts, rowid, title, summary) VALUES ('delete', old.id, old.title, old.summary);
END;

CREATE TRIGGER IF NOT EXISTS node_fts_au AFTER UPDATE ON node BEGIN
  INSERT INTO node_fts(node_fts, rowid, title, summary) VALUES ('delete', old.id, old.title, old.summary);
  INSERT INTO node_fts(rowid, title, summary) VALUES (new.id, new.title, new.summary);
END;
