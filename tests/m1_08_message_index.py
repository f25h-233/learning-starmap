#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T8：聊天消息增量索引（send + stream 两条路径）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

fake = harness.FakeOllama()
settings = harness.temp_settings(
    embed={
        "enabled": True,
        "base_url": fake.base_url,
        "model": "qwen3-embedding:0.6b",
        "timeout": 10,
    }
)
client = harness.client(settings)

from app import db, embed, store

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="增量索引")
conn.commit()
conn.close()

print("① send_turn：一问一答都进向量表")
resp = client.post(
    f"/api/chat/{session_id}/turn",
    json={"text": "洛必达法则怎么用？", "extract": False},
)
harness.check("POST turn 200", resp.status_code == 200, resp.text[:300])

conn = db.connect(settings.db_path)
messages = store.list_messages(conn, session_id)
harness.check("落库两条消息", len(messages) == 2, str(len(messages)))
ids = [int(m["id"]) for m in messages]
keys = [key for key, _ in embed.search(conn, settings, "洛必达", k=20)]
harness.check("user 消息已索引", f"message:{ids[0]}" in keys, str(keys))
harness.check("assistant 消息已索引", f"message:{ids[1]}" in keys, str(keys))

print("② stream_turn：流式路径也索引")
resp2 = client.post(
    f"/api/chat/{session_id}/stream",
    json={"text": "导数与极限的关系？", "image_paths": []},
)
harness.check("POST stream 200", resp2.status_code == 200, resp2.text[:300])
messages2 = store.list_messages(conn, session_id)
harness.check("会话共 4 条消息", len(messages2) == 4, str(len(messages2)))
last_two = [int(m["id"]) for m in messages2[-2:]]
keys2 = [key for key, _ in embed.search(conn, settings, "导数", k=20)]
harness.check("流式 user 已索引", f"message:{last_two[0]}" in keys2, str(keys2))
harness.check("流式 assistant 已索引", f"message:{last_two[1]}" in keys2, str(keys2))

print("③ 确认卡仍走原来的索引入口")
card_id = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "洛必达确认卡", "status": "draft"}
)
conn.commit()
confirm = client.post(f"/api/cards/{card_id}/confirm")
harness.check("confirm 200", confirm.status_code == 200, confirm.text[:300])
keys3 = [key for key, _ in embed.search(conn, settings, "洛必达", k=20)]
harness.check("确认后的卡可被向量检索", f"card:{card_id}" in keys3, str(keys3))

print("④ 仅向量命中：关键词路不中，向量路命中（RRF 融合真实生效）")
resp3 = client.post(
    f"/api/chat/{session_id}/turn",
    json={"text": "怎么求导？", "extract": False},
)
harness.check("POST turn 200（求导）", resp3.status_code == 200, resp3.text[:300])
messages3 = store.list_messages(conn, session_id)
last_user = [m for m in messages3 if m["role"] == "user"][-1]
keyword_hits = store.like_search_messages(conn, "导数的用法", subject_id=mid)
harness.check(
    "关键词路不中「怎么求导」",
    all(int(row["id"]) != int(last_user["id"]) for row in keyword_hits),
    str(keyword_hits)[:300],
)
api_body = client.get(
    "/api/search", params={"q": "导数的用法", "subject_id": mid}
).json()
api_ids = [int(m["id"]) for m in api_body.get("messages") or []]
harness.check(
    "向量路命中（RRF 融合生效）", int(last_user["id"]) in api_ids, str(api_body)[:300]
)

print("⑤ 空内容与纯图消息不索引")
from app.services import indexer as indexer_svc
harness.check("空字符串不索引",
              indexer_svc.index_message(conn, settings, {"id": 900001, "content": "   "}) is False)
img_msg = store.add_message(conn, session_id, "user", "", parts=[{"type": "image", "path": "/media/x.png"}])
conn.commit()
harness.check("纯图消息不索引",
              indexer_svc.index_message(conn, settings, img_msg) is False)
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys4 = {r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')} if space else set()
harness.check("没有 900001 键", "message:900001" not in keys4, str(keys4))
harness.check("没有纯图消息键", f"message:{img_msg['id']}" not in keys4, str(keys4))
conn.close()
fake.stop()

raise SystemExit(harness.finish("T8 消息增量索引"))
