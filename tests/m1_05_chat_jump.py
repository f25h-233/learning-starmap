#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T5：聊天页按 message.id 跳转定位高亮。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
s1 = store.create_session(conn, mid, title="会话一")
s2 = store.create_session(conn, mid, title="会话二")
conn.commit()
m1 = store.add_message(conn, s1, "user", "目标这一轮")
m2 = store.add_message(conn, s2, "user", "别的会话")
conn.commit()
conn.close()

print("① 跳转锚点")
html = client.get(f"/chat?subject=math&session_id={s1}&msg={m1['id']}").text
harness.check("页面含该消息的 data-message-id", f'data-message-id="{m1["id"]}"' in html)
harness.check("页面注入焦点 id", f"window.STARMAP_FOCUS_MSG = {m1['id']};" in html, html[:300])
html_plain = client.get(f"/chat?subject=math&session_id={s1}").text
harness.check("不带 msg 时焦点为 null", "window.STARMAP_FOCUS_MSG = null" in html_plain)

print("② 跨会话的 msg 不生效")
html_other = client.get(f"/chat?subject=math&session_id={s1}&msg={m2['id']}").text
harness.check("别的会话的消息 id 被忽略", "window.STARMAP_FOCUS_MSG = null" in html_other)

print("③ 前端定位与高亮")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
css = (Path(__file__).resolve().parent.parent / "static" / "app.css").read_text(encoding="utf-8")
harness.check("app.js 有 focusMessageFromQuery", "function focusMessageFromQuery" in js)
harness.check("app.js 读取 STARMAP_FOCUS_MSG", "STARMAP_FOCUS_MSG" in js)
harness.check("app.js 滚到消息并加类", "scrollIntoView" in js and "classList.add('flash')" in js)
harness.check("app.css 有 .msg.flash", ".msg.flash" in css)

print("④ 模板用 |tojson 注入焦点 id")
template = (Path(__file__).resolve().parent.parent / "templates" / "chat.html").read_text(encoding="utf-8")
harness.check("STARMAP_FOCUS_MSG 走 tojson", "focus_message_id | tojson" in template, template[-300:])

print("⑤ 流式先发用户消息 id，动态气泡可被定位")
resp = client.post(f"/api/chat/{s1}/stream", json={"text": "极限怎么算", "image_paths": []})
body = resp.text
harness.check("流式响应含 user 事件", '"type": "user"' in body and '"message_id"' in body, body[:300])
harness.check("app.js 设置动态用户气泡的 data-message-id",
              "userArticle.dataset.messageId = evt.message_id" in js, "")

raise SystemExit(harness.finish("T5 聊天跳转"))
