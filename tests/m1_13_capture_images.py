#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T5（第二轮）：选区里的 <img> 接进抽取调用；拿不到就明确报错。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from PIL import Image
from app import db, store
from app.services import cards as cards_svc

settings.images_dir.mkdir(parents=True, exist_ok=True)
Image.new("RGB", (8, 8), "red").save(settings.images_dir / "cap-test.png")

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="划重点图片")
conn.commit()
conn.close()

calls: list[dict] = []
original = cards_svc.extract_from_turn


def fake_extract(conn, settings, session_id, **kwargs):
    calls.append(kwargs)
    return {"worth_recording": True, "cards": []}


cards_svc.extract_from_turn = fake_extract

print("① 图片地址能解析成原生多模态 part")
resp = client.post(
    "/api/capture",
    json={"session_id": session_id, "text": "这段公式", "images": ["/media/cap-test.png"]},
)
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
harness.check("抽取被调用一次", len(calls) == 1, str(len(calls)))
image_parts = (calls[0].get("image_parts") or []) if calls else []
harness.check("传入 1 个 image part", len(image_parts) == 1, str(image_parts))
harness.check("是 data URL", str((image_parts[0].get("image_url") or {}).get("url", "")).startswith("data:image/png;base64,"),
              str(image_parts)[:200])

print("② 图片找不到：400，且不调用模型")
calls.clear()
resp2 = client.post(
    "/api/capture",
    json={"session_id": session_id, "text": "这段", "images": ["/media/not-there.png"]},
)
harness.check("返回 400", resp2.status_code == 400, resp2.text[:300])
harness.check("错误说清哪张图", "not-there.png" in resp2.text, resp2.text[:300])
harness.check("没有调用抽取", len(calls) == 0, str(len(calls)))

print("③ 只有图片也能提交")
calls.clear()
resp3 = client.post(
    "/api/capture",
    json={"session_id": session_id, "text": "", "images": ["/media/cap-test.png"]},
)
harness.check("POST 200", resp3.status_code == 200, resp3.text[:300])
harness.check("transcript 说明是图片",
              "只有图片" in str((calls[0].get("messages") or [{}])[0].get("content", "")) if calls else False,
              str(calls)[:300])

print("④ 空文本 + 空图片仍然拒绝")
calls.clear()
resp4 = client.post("/api/capture", json={"session_id": session_id, "text": "", "images": []})
harness.check("400", resp4.status_code == 400, resp4.text[:300])
harness.check("没有调用抽取", len(calls) == 0, str(len(calls)))

print("⑤ 前端不再要求必须有文字")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
harness.check("划重点允许纯图片", "还没划到内容" in js and "还没划到文字" not in js)

cards_svc.extract_from_turn = original
raise SystemExit(harness.finish("T5 选区图片"))
