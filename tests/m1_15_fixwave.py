#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""终审修复波：动态图带回服务端路径、只收 /media/ 或裸名、replace 重挂、缺料报错。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import tree as tree_svc

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])


def llm_calls() -> int:
    return int(db.scalar(conn, "SELECT COUNT(*) FROM llm_call", (), 0))


print("① replace 建树：新节点拿回原 slug，卡片重挂到新叶子")
chapter_id = store.insert_node(conn, mid, "第一章 极限", slug="ch01", kind="chapter")
section_id = store.insert_node(
    conn, mid, "第一节 洛必达", parent_id=chapter_id, slug="ch01.s01", kind="section"
)
leaf_id = store.insert_node(
    conn, mid, "洛必达法则", parent_id=section_id, slug="ch01.s01.lhopital", kind="leaf"
)
card_id = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "洛必达用法", "status": "active"}
)
store.link_card_node(conn, card_id, leaf_id, role="primary", origin="ai")
conn.commit()

mock_tree = {
    "chapters": [
        {
            "title": "第一章 极限",
            "slug": "ch01",
            "summary": "",
            "sections": [
                {
                    "title": "第一节 洛必达",
                    "slug": "s01",
                    "summary": "",
                    "leaves": [{"title": "洛必达法则", "slug": "lhopital", "summary": ""}],
                }
            ],
        }
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock_tree, ensure_ascii=False))
result = tree_svc.build_tree(conn, settings, mid, [], replace=True)
harness.check("建树成功 3 个节点", result["nodes"] == 3, str(result))

new_leaf = store.node_by_slug(conn, mid, "ch01.s01.lhopital")
harness.check("新叶子仍是原 slug（没有 -2）", new_leaf is not None, str(new_leaf))
new_id = int(new_leaf["id"]) if new_leaf else -1
harness.check("新叶子是新 id", new_leaf is not None and new_id != leaf_id, str(new_leaf))
harness.check("新叶子 active", new_leaf is not None and new_leaf["status"] == "active", str(new_leaf))

old_leaf = store.node_by_id(conn, leaf_id)
harness.check("旧叶子 retired", old_leaf is not None and old_leaf["status"] == "retired", str(old_leaf))

links = db.rows(conn, "SELECT card_id, node_id FROM card_node WHERE card_id = ?", (card_id,))
harness.check(
    "card_node 一条且指向新叶子",
    len(links) == 1 and int(links[0]["node_id"]) == new_id,
    str(links),
)

remaps = db.rows(
    conn,
    "SELECT * FROM node_remap WHERE from_node_id = ? AND to_node_id IS NOT NULL",
    (leaf_id,),
)
harness.check("node_remap 有 old→new", len(remaps) == 1, str(remaps))
if remaps:
    remap = remaps[0]
    harness.check("method = slug", remap["method"] == "slug", str(remap))
    harness.check("confirmed = 1", int(remap["confirmed"]) == 1, str(remap))
    harness.check("to_node_id = 新叶子", int(remap["to_node_id"]) == new_id, str(remap))

print("② material_ids 全不存在：ValueError + 400，模型 0 次")
llm_before = llm_calls()
try:
    tree_svc.build_tree(conn, settings, mid, [999999])
    harness.check("必须报错", False)
except ValueError as exc:
    harness.check("报错含「材料不存在」", "材料不存在" in str(exc), str(exc))
harness.check("直调后 llm_call 计数不变", llm_calls() == llm_before, str(llm_calls()))

resp_missing = client.post("/api/tree/build", json={"subject_id": mid, "material_ids": [999999]})
harness.check("API 400", resp_missing.status_code == 400, resp_missing.text[:300])
harness.check(
    "detail 含「材料不存在」",
    "材料不存在" in str(resp_missing.json().get("detail")),
    str(resp_missing.json())[:300],
)
harness.check("API 后 llm_call 计数仍不变", llm_calls() == llm_before, str(llm_calls()))

print("③ 选区图片只收 /media/<name> 或裸文件名：blob / 外链 / data 一律 400")
session_id = store.create_session(conn, mid, title="修复波")
conn.commit()
for bad in (
    "blob:http://127.0.0.1/x.png",
    "https://example.com/media/x.png",
    "data:image/png;base64,AAAA",
):
    before = llm_calls()
    resp = client.post(
        "/api/capture",
        json={"session_id": session_id, "text": "这段公式", "images": [bad]},
    )
    harness.check(f"{bad[:24]} → 400", resp.status_code == 400, resp.text[:300])
    harness.check("错误含「只接受」", "只接受" in resp.text, resp.text[:300])
    harness.check("没有调用模型", llm_calls() == before, str(llm_calls()))

print("④ 前端：动态气泡带 data-media-src；纯图消息也能起笔")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
harness.check("img 写入 data-media-src", "img.dataset.mediaSrc" in js)
harness.check(
    "extractSelection 优先取 data-media-src",
    "img.getAttribute('data-media-src') || img.getAttribute('src')" in js,
)
harness.check("appendUser 收到 imagePaths", "appendUser(text, localFiles, imagePaths)" in js)
harness.check(
    "onDown 认 .msg-images",
    "!msg.querySelector('.msg-body') && !msg.querySelector('.msg-images')" in js,
)

conn.close()
raise SystemExit(harness.finish("修复波"))
