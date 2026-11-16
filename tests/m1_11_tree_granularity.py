#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T3（第二轮）：大纲粒度材料不往下硬拆 —— 条目上限 + 生成后压平。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
harness.client(settings)

from app import db, store
from app.services import materials as materials_svc
from app.services import tree as tree_svc
from app import textutil

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
settings.materials_dir.mkdir(parents=True, exist_ok=True)

print("① 条目计数")
fixture = (Path(__file__).resolve().parent / "fixtures" / "syllabus-gaoshu.md").read_text(encoding="utf-8")
harness.check("夹具数出 28 个条目", textutil.outline_entry_count(fixture) == 28,
              str(textutil.outline_entry_count(fixture)))
harness.check("空文本 0", textutil.outline_entry_count("  \n\n") == 0)
harness.check("表格分隔线不算", textutil.outline_entry_count("| --- | --- |\n| 极限 | 导数 |") == 1,
              str(textutil.outline_entry_count("| --- | --- |\n| 极限 | 导数 |")))

mini = materials_svc.save_material(conn, settings, mid, "mini-outline.md", "极限\n导数\n".encode("utf-8"))
harness.check("小材料两条目", textutil.outline_entry_count("极限\n导数\n") == 2)

print("② 叶子超过条目数：压掉叶子层，标题收进 section 别名")
mock1 = {
    "chapters": [
        {
            "title": "第一章 极限",
            "slug": "ch01",
            "summary": "",
            "sections": [
                {
                    "title": "第一节 极限",
                    "slug": "s01",
                    "summary": "",
                    "leaves": [
                        {"title": "夹逼准则", "slug": "squeeze", "summary": ""},
                        {"title": "两个重要极限", "slug": "two-limits", "summary": ""},
                        {"title": "无穷小比较", "slug": "infinitesimal", "summary": ""},
                    ],
                }
            ],
        }
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock1, ensure_ascii=False))
result = tree_svc.build_tree(conn, settings, mid, [int(mini["id"])])
harness.check("entry_cap = 2", result["entry_cap"] == 2, str(result))
harness.check("压平 1 层", result["flattened_levels"] == 1, str(result))
harness.check("压掉 3 个叶子", result["flattened_nodes"] == 3, str(result))
harness.check("生成 1 个叶子", result["leaves"] == 1, str(result))
section = store.node_by_slug(conn, mid, "ch01.s01")
harness.check("section 变成叶子", section is not None and section["kind"] == "leaf", str(section))
if section:
    aliases = store.node_aliases(conn, int(section["id"]))
    harness.check("被压的标题进别名", "夹逼准则" in aliases and "无穷小比较" in aliases, str(aliases))

print("③ 还超：压到只剩章（标题仍进别名）")
mock2 = {
    "chapters": [
        {
            "title": "第二章 连续",
            "slug": "ch02",
            "summary": "",
            "sections": [
                {"title": "第一节 连续", "slug": "s01", "summary": ""},
                {"title": "第二节 间断点", "slug": "s02", "summary": ""},
                {"title": "第三节 初等函数连续性", "slug": "s03", "summary": ""},
            ],
        }
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock2, ensure_ascii=False))
result2 = tree_svc.build_tree(conn, settings, mid, [int(mini["id"])])
harness.check("entry_cap = 2", result2["entry_cap"] == 2, str(result2))
harness.check("压平 2 层", result2["flattened_levels"] == 2, str(result2))
harness.check("生成 0 个叶子", result2["leaves"] == 0, str(result2))
chapter = store.node_by_slug(conn, mid, "ch02")
harness.check("章把 section 标题收进别名", chapter is not None and "第二节 间断点" in store.node_aliases(conn, int(chapter["id"])),
              str(store.node_aliases(conn, int(chapter["id"]))) if chapter else "")

print("④ 提示词有条目上限占位符")
template = (Path(__file__).resolve().parent.parent / "app" / "prompts" / "tree.md").read_text(encoding="utf-8")
harness.check("tree.md 有 entry_cap_note", "{{entry_cap_note}}" in template)
harness.check("render 会替换它", "上限测试" in tree_svc.prompts.render("tree", entry_cap_note="上限测试", subject_name="x", mode_note=""))

conn.close()
raise SystemExit(harness.finish("T3 树粒度收紧"))
