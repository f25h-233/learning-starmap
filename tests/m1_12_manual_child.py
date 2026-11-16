#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T4（第二轮）：手动加子节点 —— 给「压平后想补细」留的出口。"""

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
python = store.get_subject(conn, "python")
pid = int(python["id"])
chapter_id = store.insert_node(conn, mid, "第一章 极限", slug="manual-ch01", kind="chapter")
section_id = store.insert_node(conn, mid, "第一节 极限", parent_id=chapter_id, slug="manual-ch01.s01", kind="section")
leaf_id = store.insert_node(conn, mid, "洛必达法则", parent_id=section_id, slug="manual-ch01.s01.lhopital", kind="leaf")
conn.commit()

print("① 章 → 节")
resp = client.post("/api/nodes", json={"subject_id": mid, "parent_id": chapter_id, "title": "第二节 连续"})
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
node = resp.json().get("node") or {}
harness.check("kind = section", node.get("kind") == "section", str(node))
harness.check("origin = manual", node.get("origin") == "manual", str(node))
harness.check("depth = 1", int(node.get("depth", -1)) == 1, str(node))

print("② 节 → 叶子")
resp2 = client.post("/api/nodes", json={"subject_id": mid, "parent_id": section_id, "title": "夹逼准则"})
harness.check("POST 200", resp2.status_code == 200, resp2.text[:300])
node2 = resp2.json().get("node") or {}
harness.check("kind = leaf", node2.get("kind") == "leaf", str(node2))
harness.check("depth = 2", int(node2.get("depth", -1)) == 2, str(node2))

print("③ 叶子下面不许再加（最多三层）")
resp3 = client.post("/api/nodes", json={"subject_id": mid, "parent_id": leaf_id, "title": "再往下一层"})
harness.check("拒绝 400", resp3.status_code == 400, resp3.text[:300])
harness.check("提示最多三层", "最多三层" in resp3.text, resp3.text[:300])

print("④ 空标题 / 跨学科父节点")
resp4 = client.post("/api/nodes", json={"subject_id": mid, "parent_id": chapter_id, "title": "  "})
harness.check("空标题 400", resp4.status_code == 400, resp4.text[:300])
resp5 = client.post("/api/nodes", json={"subject_id": pid, "parent_id": chapter_id, "title": "错学科"})
harness.check("跨学科 404", resp5.status_code == 404, resp5.text[:300])

print("⑤ 页面入口只在章/节显示")
html_chapter = client.get(f"/node/{chapter_id}").text
html_leaf = client.get(f"/node/{leaf_id}").text
harness.check("章页面有加子节点表单", "加子节点" in html_chapter and "addChildNode" in html_chapter)
harness.check("叶子页面没有表单", "加子节点" not in html_leaf)
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
harness.check("app.js 有 addChildNode", "function addChildNode" in js)

conn.close()
raise SystemExit(harness.finish("T4 手动加子节点"))
