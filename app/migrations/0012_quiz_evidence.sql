-- 0012_quiz_evidence.sql
-- M3：quiz 要挂回会话（刷新/复盘要能定位），quiz_item 要能指回自己的 evidence。
-- 两处都是 ADD COLUMN，不碰 CHECK 约束，按 GC15 可以直接 ALTER。
ALTER TABLE quiz ADD COLUMN session_id INTEGER REFERENCES session(id) ON DELETE SET NULL;
ALTER TABLE quiz_item ADD COLUMN evidence_id INTEGER REFERENCES evidence(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_quiz_session ON quiz(session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_quiz_item_evidence ON quiz_item(evidence_id);
