#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T4：消息检索服务 + 搜索页消息区 + /api/search。"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="洛必达会话")
conn.commit()
user = store.add_message(conn, session_id, "user", "洛必达法则用之前要检查什么？我老是直接套。")
store.add_message(conn, session_id, "assistant", "先判型：分子分母同时趋零才是 0/0。")
conn.commit()
conn.close()

print("① API 返回三类")
resp = client.get("/api/search", params={"q": "洛必达", "subject_id": mid})
harness.check("GET /api/search 200", resp.status_code == 200, resp.text[:300])
body = resp.json()
harness.check("有 messages 键", "messages" in body, str(body)[:200])
messages = body.get("messages") or []
harness.check("消息命中 1 条", len(messages) == 1, str(messages)[:300])
if messages:
    hit = messages[0]
    harness.check("命中 id 正确", int(hit["id"]) == int(user["id"]), str(hit))
    harness.check("带 snippet", "洛必达" in (hit.get("snippet") or ""), str(hit.get("snippet")))
    harness.check("带会话标题", hit.get("session_title") == "洛必达会话", str(hit))

print("② 两个字查询")
resp2 = client.get("/api/search", params={"q": "极限", "subject_id": mid})
harness.check("两字查询 200 且返回 messages 键", resp2.status_code == 200 and "messages" in resp2.json(), resp2.text[:200])

print("③ 搜索页消息区 + 跳转链接")
html = client.get("/search", params={"subject": "math", "q": "洛必达"}).text
harness.check("页面出现会话消息区", "会话消息" in html)
harness.check("消息链接带 msg 锚点", f"msg={user['id']}" in html, html[:300])
expected_q = quote("洛必达")
harness.check("链接里的查询词已转义", f"q={expected_q}" in html, expected_q)

print("④ 带 & 的查询词不破坏链接，且钉住命中的消息 id")
conn = db.connect(settings.db_path)
extra = store.add_message(conn, session_id, "user", "洛必达&极限 转义测试")
conn.commit()
conn.close()
html2 = client.get("/search", params={"subject": "math", "q": "洛必达&极限"}).text
escaped = quote("洛必达&极限")
harness.check("& 被转义成 %26",
              f"q={escaped}" in html2, "未找到转义后的 q")
harness.check("同一条链接里钉住消息 id",
              f"msg={extra['id']}&from=search&q={escaped}" in html2,
              html2[:500])

raise SystemExit(harness.finish("T4 消息检索服务"))
