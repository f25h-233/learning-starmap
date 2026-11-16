#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T3：消息 LIKE 检索 + snippet + 2000 条基准。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
harness.client(settings)

from app import db, store
from app.textutil import make_snippet

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
python = store.get_subject(conn, "python")
mid = int(math["id"])
pid = int(python["id"])
s1 = store.create_session(conn, mid, title="高数会话")
s2 = store.create_session(conn, pid, title="Python 会话")
conn.commit()
m1 = store.add_message(conn, s1, "user", "洛必达法则用之前要检查什么？")
store.add_message(conn, s1, "assistant", "先判型：分子分母同时趋零才是 0/0。")
m3 = store.add_message(conn, s2, "user", "Python 里的极限？不存在的。")

print("① 命中与学科过滤")
hits = store.like_search_messages(conn, "洛必达", subject_id=mid)
harness.check("高数会话命中 1 条", len(hits) == 1 and int(hits[0]["id"]) == int(m1["id"]), str(hits))
harness.check("命中行带会话标题", hits and hits[0]["session_title"] == "高数会话", str(hits[:1]))

print("② 两个字也能搜（trigram 失效的兜底）")
two = store.like_search_messages(conn, "极限", subject_id=pid)
harness.check("两字查询命中 Python 会话", any(int(r["id"]) == int(m3["id"]) for r in two), str(two))

print("③ snippet")
long_text = "甲" * 200 + "洛必达" + "乙" * 200
snippet = make_snippet(long_text, "洛必达")
harness.check("snippet 含命中词", "洛必达" in snippet, snippet)
harness.check("snippet 两侧有省略号", snippet.startswith("…") and snippet.endswith("…"), snippet)
flat = make_snippet("第一行\n第二行 极限", "极限")
harness.check("snippet 不含换行", "\n" not in flat, repr(flat))

print("④ LIKE 通配符按字面处理（% 和 _ 不是模式）")
pct_message = store.add_message(conn, s1, "user", "这道题正确率只有 50%")
pct_hits = store.like_search_messages(conn, "%", subject_id=mid)
harness.check(
    "查 % 只命中含字面 % 的那条",
    [int(row["id"]) for row in pct_hits] == [int(pct_message["id"])],
    str(pct_hits)[:300],
)
underscore_hits = store.like_search_messages(conn, "_", subject_id=mid)
harness.check("查 _ 不匹配任意单字", underscore_hits == [], str(underscore_hits)[:300])

print("⑤ 2000 条消息基准（O7 的数据）")
with conn:
    conn.executemany(
        "INSERT INTO message(session_id, seq, role, content, created_at) VALUES (?,?,?,?,?)",
        [
            (s1, 1000 + i, "user", f"第 {i} 条消息：极限、导数、洛必达", db.utcnow())
            for i in range(2000)
        ],
    )
started = time.perf_counter()
for _ in range(20):
    store.like_search_messages(conn, "极限", subject_id=mid, limit=20)
avg_ms = (time.perf_counter() - started) / 20 * 1000
harness.check("2000 条下 LIKE 平均 < 100ms", avg_ms < 100, f"{avg_ms:.1f}ms")
print(f"      实测：{avg_ms:.1f} ms/次")

conn.close()
raise SystemExit(harness.finish("T3 消息检索数据层"))
