#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T7：全量索引 + 进度 + API + 材料页入口。"""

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
node_id = store.insert_node(conn, mid, "洛必达法则", slug="reindex-test", kind="leaf")
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "洛必达卡", "status": "active"})
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "草稿卡", "status": "draft"})
session_id = store.create_session(conn, mid, title="索引会话")
store.add_message(conn, session_id, "user", "洛必达怎么用")
store.add_message(conn, session_id, "assistant", "")
conn.commit()
conn.close()

print("① 启动全量索引（后台跑完）")
resp = client.post("/api/embed/reindex", params={"subject_id": mid})
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
state = client.get("/api/embed/reindex").json()
harness.check("状态 = done", state.get("status") == "done", str(state))
# 1 张 active 卡 + 1 个节点 + 1 条非空消息 = 3
harness.check("索引 3 条（草稿卡与空消息不计）", state.get("done") == 3, str(state))
harness.check("total = 3", state.get("total") == 3, str(state))

print("② 向量表落盘")
conn = db.connect(settings.db_path)
space = db.one(conn, "SELECT * FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
harness.check("embedding_space 有行", space is not None, str(space))
if space:
    count = db.scalar(conn, f'SELECT COUNT(*) FROM "{space["table_name"]}"', (), 0)
    harness.check("向量表 3 条", count == 3, str(count))
hits = embed.search(conn, settings, "洛必达", k=10)
keys = [key for key, _ in hits]
harness.check("检索到 card / node / message 三类", any(k.startswith("card:") for k in keys) and any(k.startswith("node:") for k in keys) and any(k.startswith("message:") for k in keys), str(keys))
conn.close()

print("③ 材料页入口")
html = client.get("/materials", params={"subject": "math"}).text
harness.check("页面上有重建按钮", "重建嵌入索引" in html)
harness.check("页面显示模型名", "qwen3-embedding:0.6b" in html)

print("④ Ollama 掉线：状态置 error，不抛异常")
fake.stop()
embed.reset_health_cache()
resp2 = client.post("/api/embed/reindex", params={"subject_id": mid})
harness.check("掉线时 POST 仍 200", resp2.status_code == 200, resp2.text[:300])
state2 = client.get("/api/embed/reindex").json()
harness.check("状态 = error", state2.get("status") == "error", str(state2))
harness.check("错误信息提到 Ollama", "Ollama" in str(state2.get("error")), str(state2.get("error")))

print("⑤ 按学科重建：第二学科不进来、预置向量不被误删")
fake2 = harness.FakeOllama()
settings2 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake2.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
client2 = harness.client(settings2)
conn = db.connect(settings2.db_path)
math2 = store.get_subject(conn, "math")
python2 = store.get_subject(conn, "python")
mid2, pid2 = int(math2["id"]), int(python2["id"])
m_card2 = store.insert_card(conn, {"subject_id": mid2, "card_type": "move", "title": "数学卡", "status": "active"})
p_card2 = store.insert_card(conn, {"subject_id": pid2, "card_type": "move", "title": "Python 卡", "status": "active"})
conn.commit()
embed.reset_health_cache()
vec2 = embed.embed_texts(settings2, ["极限"])[0]
embed.store_vector(conn, settings2, f"card:{p_card2}", vec2)  # 预置 Python 向量：全库 prune 不能误删
client2.post("/api/embed/reindex", params={"subject_id": mid2})
state5 = client2.get("/api/embed/reindex").json()
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys = {r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')} if space else set()
harness.check("只索引数学（done = 1）", state5.get("done") == 1, str(state5))
harness.check("数学卡已索引", f"card:{m_card2}" in keys, str(keys))
harness.check("Python 预置向量仍在", f"card:{p_card2}" in keys, str(keys))
conn.close()
fake2.stop()

print("⑥ 离线时材料页按钮 disabled")
settings3 = harness.temp_settings(embed={"enabled": False})
client3 = harness.client(settings3)
html3 = client3.get("/materials", params={"subject": "math"}).text
harness.check("按钮带 disabled", "重建嵌入索引</button>" in html3 and "disabled" in html3, html3[:300])

raise SystemExit(harness.finish("T7 嵌入索引"))
