#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T1：ui_event 迁移 + observe.record / observe.summary。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
harness.client(settings)  # create_app 会跑迁移、种两个学科

from app import db, store
from app.services import observe

conn = db.connect(settings.db_path)
subject = store.get_subject(conn, "math")
sid = int(subject["id"])

print("① 迁移")
version_max = db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0)
latest = max(int(p.name.split("_", 1)[0]) for p in (Path(__file__).resolve().parent.parent / "app" / "migrations").glob("*.sql"))
harness.check("schema_version 到最新", version_max == latest, str(version_max))
table = db.one(conn, "SELECT name FROM sqlite_master WHERE type='table' AND name='ui_event'")
harness.check("ui_event 表存在", table is not None, str(table))

print("② record 落库（记到另一个学科，避免污染下面 math 的计数）")
python = store.get_subject(conn, "python")
pid = int(python["id"])
event_id = observe.record(conn, "search", subject_id=pid, query="极限")
row = db.one(conn, "SELECT * FROM ui_event WHERE id = ?", (event_id,))
harness.check(
    "record 返回 id 且能读回",
    row is not None and row["kind"] == "search" and row["query"] == "极限",
    str(row),
)
try:
    observe.record(conn, "bogus")
    harness.check("未知事件要报错", False)
except ValueError:
    harness.check("未知事件要报错", True)

print("③ 三个数")
store.insert_card(conn, {"subject_id": sid, "card_type": "move", "title": "A", "status": "active"})
store.insert_card(conn, {"subject_id": sid, "card_type": "move", "title": "B", "status": "draft"})
conn.commit()
seeded = [
    ("search", "2026-11-16T01:00:00Z", "极限"),
    ("search_open", "2026-11-16T01:00:05Z", "极限"),
    ("search_open", "2026-11-16T01:00:30Z", "极限"),
    ("search_open", "2026-11-16T01:00:02Z", "导数"),
]
for kind, created_at, query in seeded:
    db.insert(
        conn,
        "ui_event",
        {"kind": kind, "subject_id": sid, "query": query, "created_at": created_at},
    )
conn.commit()
observe.record(conn, "tree_view", subject_id=sid)
summary = observe.summary(conn, sid)
harness.check("draft 卡不计入 active", summary["cards_active"] == 1, str(summary["cards_active"]))
harness.check("回看次数 = 1(tree) + 3(search_open)", summary["revisits"] == 4, str(summary["revisits"]))
harness.check("十秒找回只算 1 次（30 秒那次不算）", summary["ten_sec_recalls"] == 1, str(summary["ten_sec_recalls"]))
harness.check("搜索 1 次 / 点开 3 次", summary["searches"] == 1 and summary["search_opens"] == 3, str(summary))
harness.check("按学科过滤", observe.summary(conn, pid)["cards_total"] == 0)
conn.close()

raise SystemExit(harness.finish("T1 ui_event / observe"))
