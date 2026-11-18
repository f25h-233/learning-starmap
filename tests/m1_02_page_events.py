#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T2：页面埋点接线 + 侧栏三个数可见。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import observe

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="观测测试")
conn.commit()
message = store.add_message(conn, session_id, "user", "洛必达怎么用？")
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "已确认卡", "status": "active"})
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "待确认卡", "status": "draft"})
node_id = store.insert_node(conn, mid, "观测测试知识点", slug="observe-test", kind="leaf")
conn.commit()
conn.close()

print("① 每次浏览都落一条事件")
client.get("/chat?subject=math")
client.get("/tree?subject=math")
client.get("/cards?subject=math")
client.get(f"/node/{node_id}?from=search&q=洛必达")
client.get("/search?subject=math&q=洛必达")
client.get(
    f"/chat?subject=math&session_id={session_id}&msg={message['id']}&from=search&q=洛必达"
)

conn = db.connect(settings.db_path)


def count(kind: str) -> int:
    return int(
        db.scalar(
            conn,
            "SELECT COUNT(*) FROM ui_event WHERE kind = ? AND subject_id = ?",
            (kind, mid),
            0,
        )
    )


harness.check("tree_view 记了 1 次", count("tree_view") == 1, str(count("tree_view")))
harness.check("cards_view 记了 1 次", count("cards_view") == 1, str(count("cards_view")))
harness.check("node_view 记了 1 次", count("node_view") == 1, str(count("node_view")))
search_row = db.one(
    conn, "SELECT query FROM ui_event WHERE kind = 'search' AND subject_id = ?", (mid,)
)
harness.check(
    "search 事件带原查询词",
    count("search") == 1 and search_row is not None and search_row["query"] == "洛必达",
    str(search_row),
)
harness.check("search_open 记了 2 次（节点 + 消息）", count("search_open") == 2, str(count("search_open")))
harness.check(
    "十秒找回 ≥ 1",
    observe.summary(conn, mid)["ten_sec_recalls"] >= 1,
    str(observe.summary(conn, mid)),
)

print("② 侧栏只保留使用信号")
chat_html = client.get("/chat?subject=math").text
harness.check("侧栏不再显示确认率", "确认率" not in chat_html, chat_html[:200])
harness.check("侧栏显示回看次数", "回看" in chat_html)
harness.check("侧栏显示十秒找回", "十秒找回" in chat_html)

print("③ 搜索结果的链接带 from/q")
# 偏差：洛必达只出现在 message 里，search_all 不搜消息；改用 fixture 里真实存在的节点标题词。
search_html = client.get("/search?subject=math&q=观测测试").text
harness.check("节点/卡片链接带 from=search", "from=search" in search_html)

print("④ 卡片链接也能直接点开，并记 search_open")
conn2 = db.connect(settings.db_path)
card_id = store.insert_card(
    conn2, {"subject_id": mid, "card_type": "move", "title": "洛必达卡片", "status": "active"}
)
conn2.commit()
conn2.close()
before_views = count("card_view")
before_opens = count("search_open")
search_cards_html = client.get("/search?subject=math&q=洛必达卡片").text
harness.check("卡片链接带 from=search", f"/card/{card_id}?from=search" in search_cards_html,
              search_cards_html[:300])
client.get(f"/card/{card_id}?from=search&q=洛必达卡片")
harness.check("card_view +1", count("card_view") == before_views + 1, str(count("card_view")))
harness.check("search_open +1", count("search_open") == before_opens + 1, str(count("search_open")))
conn.close()

raise SystemExit(harness.finish("T2 页面埋点"))
