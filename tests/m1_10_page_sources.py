#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T2（第二轮）：全空白页在建树前被拦下；source_page 能对回 node_source。"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from PIL import Image, ImageDraw

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import materials as materials_svc
from app.services import tree as tree_svc


def make_pdf(kinds: list[str]) -> bytes:
    images = []
    for kind in kinds:
        image = Image.new("RGB", (800, 1000), "white")
        if kind == "ink":
            draw = ImageDraw.Draw(image)
            for y in range(100, 900, 20):
                draw.rectangle([60, y, 740, y + 8], fill="black")
        images.append(image)
    buf = io.BytesIO()
    images[0].save(buf, format="PDF", save_all=True, append_images=images[1:], resolution=72)
    return buf.getvalue()


conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
settings.materials_dir.mkdir(parents=True, exist_ok=True)

print("① 全空白 PDF：模型调用 0 次")
allblank = materials_svc.save_material(conn, settings, mid, "allblank.pdf", make_pdf(["blank", "blank"]))
try:
    tree_svc.build_tree(conn, settings, mid, [int(allblank["id"])], pages="1,2")
    harness.check("全空白必须报错", False)
except ValueError as exc:
    harness.check("报错提到没有可读内容", "没有可读内容" in str(exc), str(exc))
harness.check("llm_call 仍是 0", db.scalar(conn, "SELECT COUNT(*) FROM llm_call", (), 0) == 0,
              str(db.scalar(conn, "SELECT COUNT(*) FROM llm_call", (), 0)))
harness.check("tree_build 没有记录", db.scalar(conn, "SELECT COUNT(*) FROM tree_build", (), 0) == 0,
              str(db.scalar(conn, "SELECT COUNT(*) FROM tree_build", (), 0)))

print("② 合法页：source_page 写进 node_source")
ink_pdf = materials_svc.save_material(conn, settings, mid, "ink.pdf", make_pdf(["ink", "ink"]))
mock_tree = {
    "chapters": [
        {
            "title": "第一章 极限",
            "slug": "ch01",
            "summary": "",
            "source_page": 2,
            "sections": [
                {
                    "title": "第一节 极限",
                    "slug": "s01",
                    "summary": "",
                    "leaves": [
                        {"title": "洛必达法则", "slug": "lhopital", "summary": "", "source_page": 1}
                    ],
                }
            ],
        }
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock_tree, ensure_ascii=False))
result = tree_svc.build_tree(conn, settings, mid, [int(ink_pdf["id"])], pages="1,2")
harness.check("sources_written = 2", result["sources_written"] == 2, str(result))
harness.check("sources_unmatched = 0", result["sources_unmatched"] == 0, str(result))
harness.check("sent_pages 全送", result["skipped_pages"] == [], str(result))
rows = db.rows(
    conn,
    "SELECT n.title, s.material_id, s.locator FROM node_source s JOIN node n ON n.id = s.node_id",
)
harness.check("node_source 两条", len(rows) == 2, str(rows))
by_title = {row["title"]: row for row in rows}
harness.check("章对回 p.2", by_title.get("第一章 极限", {}).get("locator") == "p.2", str(by_title))
harness.check("叶子对回 p.1", by_title.get("洛必达法则", {}).get("locator") == "p.1", str(by_title))
harness.check("material_id 正确", all(int(row["material_id"]) == int(ink_pdf["id"]) for row in rows), str(rows))

print("③ 模型编页码：不静默写，计入 unmatched")
conn.execute("DELETE FROM node_source")
conn.commit()
mock_bad = {"chapters": [{"title": "第九章 编的", "slug": "ch99", "summary": "", "source_page": 99}]}
harness.set_mock_response(settings, "tree", json.dumps(mock_bad, ensure_ascii=False))
result2 = tree_svc.build_tree(conn, settings, mid, [int(ink_pdf["id"])], pages="1,2")
harness.check("unmatched = 1", result2["sources_unmatched"] == 1, str(result2))
harness.check("written = 0", result2["sources_written"] == 0, str(result2))
harness.check("node_source 仍是空的", db.scalar(conn, "SELECT COUNT(*) FROM node_source", (), 0) == 0,
              str(db.scalar(conn, "SELECT COUNT(*) FROM node_source", (), 0)))

print("④ 提示词已经要求 source_page")
prompt = (Path(__file__).resolve().parent.parent / "app" / "prompts" / "tree.md").read_text(encoding="utf-8")
harness.check("tree.md 有 source_page", "source_page" in prompt)
harness.check("tree.md 要求实际看到的页码", "实际看到" in prompt)

print("⑤ _pick_page：只认干净页码")
harness.check('"12" → 12', tree_svc._pick_page("12") == 12, str(tree_svc._pick_page("12")))
harness.check('"p.12" → 12', tree_svc._pick_page("p.12") == 12, str(tree_svc._pick_page("p.12")))
harness.check('"第 12 页" → 12', tree_svc._pick_page("第 12 页") == 12, str(tree_svc._pick_page("第 12 页")))
harness.check("12.0 → 12", tree_svc._pick_page(12.0) == 12, str(tree_svc._pick_page(12.0)))
harness.check('"1.2" 拒绝', tree_svc._pick_page("1.2") is None, str(tree_svc._pick_page("1.2")))
harness.check('"1-2" 拒绝', tree_svc._pick_page("1-2") is None, str(tree_svc._pick_page("1-2")))
harness.check("12.5 拒绝", tree_svc._pick_page(12.5) is None, str(tree_svc._pick_page(12.5)))
harness.check('"12.0" 拒绝', tree_svc._pick_page("12.0") is None, str(tree_svc._pick_page("12.0")))

print("⑥ 碰撞回归：\"1.2\" 不能变成 p.12")
ink12 = materials_svc.save_material(conn, settings, mid, "ink12.pdf", make_pdf(["ink"] * 12))
mock_collision = {
    "chapters": [
        {"title": "第一章 撞页", "slug": "ch-collision", "summary": "", "source_page": "1.2"}
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock_collision, ensure_ascii=False))
result3 = tree_svc.build_tree(conn, settings, mid, [int(ink12["id"])], pages="1-12")
harness.check("written = 0", result3["sources_written"] == 0, str(result3))
harness.check("unmatched = 1", result3["sources_unmatched"] == 1, str(result3))
harness.check("node_source 还是空的", db.scalar(conn, "SELECT COUNT(*) FROM node_source", (), 0) == 0,
              str(db.scalar(conn, "SELECT COUNT(*) FROM node_source", (), 0)))

print("⑦ API：全空白材料返回 400")
resp = client.post(
    "/api/tree/build",
    json={"subject_id": mid, "material_ids": [int(allblank["id"])], "pages": "1,2"},
)
harness.check("HTTP 400", resp.status_code == 400, str(resp.status_code))
harness.check("detail 提到没有可读内容", "没有可读内容" in str(resp.json().get("detail")), str(resp.json()))

conn.close()
raise SystemExit(harness.finish("T2 空白页拦截与页面出处"))
