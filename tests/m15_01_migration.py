#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T1：迁移 0007 —— accepted_* / 收据三表 / ui_event 重建不丢数据。"""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "app" / "migrations"

print("① 老库（v6）→ 新库（v7），ui_event 数据不丢")
legacy = harness.temp_dir() / "migs"
legacy.mkdir(parents=True, exist_ok=True)
for path in sorted(MIGRATIONS.glob("*.sql")):
    # 老库停在 v6：只拷 0006 及之前的
    if int(path.name.split("_", 1)[0]) < 7:
        shutil.copy(path, legacy)

from app import db

legacy_settings = harness.temp_settings()
conn = db.connect(legacy_settings.db_path)
ran = db.migrate(conn, legacy)
harness.check("先跑到 6", db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0) == 6, str(ran))

db.insert(conn, "ui_event", {"kind": "search", "query": "老数据", "created_at": db.utcnow()})
conn.commit()

ran = db.migrate(conn, MIGRATIONS)
harness.check("0007 跑过了", any(name.startswith("0007") for name in ran), str(ran))
# 版本号跟着仓库里的迁移走：本套件验的是 0007 不丢数据，不是「永远停在 7」
latest = max(int(p.name.split("_", 1)[0]) for p in MIGRATIONS.glob("*.sql"))
harness.check("版本到最新", db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0) == latest, str(latest))
kept = db.one(conn, "SELECT kind, query FROM ui_event WHERE query = '老数据'")
harness.check("老事件还在", kept is not None and kept["kind"] == "search", str(kept))
harness.check(
    "ui_event_old 已删",
    db.one(conn, "SELECT name FROM sqlite_master WHERE type='table' AND name='ui_event_old'") is None,
)
harness.check(
    "新索引还在",
    db.one(conn, "SELECT name FROM sqlite_master WHERE type='index' AND name='ix_ui_event_kind_time'") is not None,
)
conn.close()

print("② 新库：列与表齐了")
settings = harness.temp_settings()
client = harness.client(settings)   # create_app 会跑迁移 + 种学科
conn = db.connect(settings.db_path)
cols = {row["name"] for row in conn.execute("PRAGMA table_info(card)")}
harness.check("card.accepted_by 存在", "accepted_by" in cols, str(sorted(cols)))
harness.check("card.accepted_at 存在", "accepted_at" in cols, str(sorted(cols)))
for name in ("session_digest", "card_theme", "card_theme_link"):
    harness.check(
        f"{name} 表存在",
        db.one(conn, "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)) is not None,
    )

print("③ 新事件 kind 可写，未知 kind 仍被拒")
db.insert(conn, "ui_event", {"kind": "digest_view", "created_at": db.utcnow()})
db.insert(conn, "ui_event", {"kind": "theme_view", "created_at": db.utcnow()})
conn.commit()
harness.check(
    "digest_view / theme_view 落库",
    db.scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind IN ('digest_view','theme_view')", (), 0) == 2,
)
try:
    db.insert(conn, "ui_event", {"kind": "bogus", "created_at": db.utcnow()})
    conn.commit()
    harness.check("未知 kind 被拒", False, "没有抛 IntegrityError")
except sqlite3.IntegrityError:
    conn.rollback()
    harness.check("未知 kind 被拒", True)

from app.services import observe

harness.check("EVENT_KINDS 含 digest_view", "digest_view" in observe.EVENT_KINDS, str(observe.EVENT_KINDS))
harness.check("EVENT_KINDS 含 theme_view", "theme_view" in observe.EVENT_KINDS, str(observe.EVENT_KINDS))
harness.check(
    "回看口径没被新事件污染",
    set(observe.REVISIT_KINDS) == {"tree_view", "cards_view", "search_open"},
    str(observe.REVISIT_KINDS),
)
conn.close()

raise SystemExit(harness.finish("M1.5-T1 迁移 0007"))
