#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-0：卡片消费止血——批量收下、本场折叠、short_title、去确认率。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import cards

conn = db.connect(settings.db_path)
subject = store.get_subject(conn, "math")
sid = int(subject["id"])

s1 = store.create_session(conn, sid, title="本场")
s2 = store.create_session(conn, sid, title="旧场")
for s in (s1, s2):
    for title in ("A", "B"):
        store.insert_card(
            conn,
            {
                "subject_id": sid,
                "session_id": s,
                "card_type": "move",
                "title": title,
                "status": "draft",
            },
        )
    store.insert_card(
        conn,
        {
            "subject_id": sid,
            "session_id": s,
            "card_type": "move",
            "title": "C",
            "status": "active",
        },
    )
conn.commit()

print("① 批量收下只作用于本场")
resp = client.post(f"/api/cards/confirm-drafts?session_id={s1}")
body = resp.json()
harness.check("HTTP 200", resp.status_code == 200, str(resp.status_code))
harness.check("confirmed = 2", body.get("confirmed") == 2, str(body))
d1 = db.scalar(conn, "SELECT COUNT(*) FROM card WHERE session_id=? AND status='draft'", (s1,), 0)
a1 = db.scalar(conn, "SELECT COUNT(*) FROM card WHERE session_id=? AND status='active'", (s1,), 0)
d2 = db.scalar(conn, "SELECT COUNT(*) FROM card WHERE session_id=? AND status='draft'", (s2,), 0)
harness.check("本场 draft 清零", d1 == 0, str(d1))
harness.check("本场 active = 3", a1 == 3, str(a1))
harness.check("旧场 draft 不动", d2 == 2, str(d2))

print("② 幂等")
resp2 = client.post(f"/api/cards/confirm-drafts?session_id={s1}")
harness.check(
    "第二次 confirmed = 0",
    resp2.json().get("confirmed") == 0,
    str(resp2.json()),
)

print("③ short_title 落库")
card = cards.sanitize_card(
    {
        "card_type": "move",
        "title": "辅助函数写完先代两个端点验零，再动笔求导",
        "trigger": "看到要造辅助函数",
        "action": "先代端点",
        "short_title": "辅助函数先验端点",
    }
)
harness.check(
    "sanitize 保留 short_title",
    card is not None and card.get("short_title") == "辅助函数先验端点",
    str(card),
)
card = card or {}
cid = store.insert_card(
    conn,
    {
        "subject_id": sid,
        "session_id": s1,
        "card_type": "move",
        "title": card.get("title", "辅助函数"),
        "short_title": card.get("short_title"),
        "status": "draft",
    },
)
conn.commit()
row = store.get_card(conn, cid)
harness.check(
    "读回 short_title",
    row is not None and row.get("short_title") == "辅助函数先验端点",
    str(row),
)

print("④ 页面：本场折叠、短句柄、去确认率")
html = client.get(f"/chat?subject=math&session_id={s1}").text
harness.check("页面有短句柄", "辅助函数先验端点" in html)
harness.check("页面有「本场」折叠", "draft-fold" in html)
harness.check("页面有「收个尾」", "buildDigest(" in html)
harness.check("侧栏不再显示确认率", "确认率" not in html)
harness.check("draft 不再用 warn 警示色", "chip warn" not in html)
cards_html = client.get("/cards?subject=math&status=draft").text
harness.check("卡库 draft 不再用 warn", "chip warn" not in cards_html)
harness.check("卡库显示短句柄", "辅助函数先验端点" in cards_html)

print("⑤ 迁移版本")
# 版本号跟着仓库里的迁移走：本套件验的是「迁移全跑完了」，不是「永远停在 9」。
# 写死数字会让每加一个迁移就莫名变红（0010 实测）。
version_max = db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0)
latest = max(int(p.name.split("_", 1)[0]) for p in (Path(__file__).resolve().parent.parent / "app" / "migrations").glob("*.sql"))
harness.check("schema_version 到最新", version_max == latest, str(version_max))

conn.close()

raise SystemExit(harness.finish("M2-0 卡片消费止血"))
