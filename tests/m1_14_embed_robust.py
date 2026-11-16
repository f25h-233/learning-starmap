#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T7（第二轮）：索引僵尸态对账、陈旧向量清理、批中途失败、第二学科隔离。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from app import db, embed, store
from app.services import indexer

print("① 进程重启：running / queued 自动对账成 error")
settings = harness.temp_settings()
client = harness.client(settings)
conn = db.connect(settings.db_path)
indexer.set_progress(conn, {"status": "running", "done": 3, "failed": 0, "total": 9})
conn.close()
client2 = harness.client(settings)  # 第二次 create_app 模拟重启
state = client2.get("/api/embed/reindex").json()
harness.check("僵尸态变成 error", state.get("status") == "error", str(state))
harness.check("错误说明进程重启", "进程重启" in str(state.get("error")), str(state))
harness.check("已完成数保留", state.get("done") == 3, str(state))

print("② 陈旧向量：重建时被清掉")
fake = harness.FakeOllama()
settings2 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
client3 = harness.client(settings2)
conn = db.connect(settings2.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "洛必达卡", "status": "active"})
conn.commit()
embed.reset_health_cache()
vec = embed.embed_texts(settings2, ["极限"])[0]
embed.store_vector(conn, settings2, "message:999999", vec)  # 不存在的消息
resp = client3.post("/api/embed/reindex", params={"subject_id": mid})
harness.check("reindex 200", resp.status_code == 200, resp.text[:300])
state2 = client3.get("/api/embed/reindex").json()
harness.check("pruned ≥ 1", int(state2.get("pruned") or 0) >= 1, str(state2))
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys = [r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')] if space else []
harness.check("陈旧键已删", "message:999999" not in keys, str(keys))

print("③ 批到一半 Ollama 掉线：状态 error，已完成数如实")
fake2 = harness.FakeOllama(fail_after=1)
settings3 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake2.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
harness.client(settings3)
conn = db.connect(settings3.db_path)
math3 = store.get_subject(conn, "math")
mid3 = int(math3["id"])
s3 = store.create_session(conn, mid3)
store.add_message(conn, s3, "user", "极限与导数")
store.add_message(conn, s3, "user", "洛必达与积分")
conn.commit()
embed.reset_health_cache()
payload = indexer.reindex_all(conn, settings3, mid3, batch_size=1)
harness.check("状态 error", payload.get("status") == "error", str(payload))
harness.check("done = 1", payload.get("done") == 1, str(payload))
harness.check("failed = 0", payload.get("failed") == 0, str(payload))
fake2.stop()

print("④ 按学科重建：只索引该学科")
fake3 = harness.FakeOllama()
settings4 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake3.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
harness.client(settings4)
conn = db.connect(settings4.db_path)
math4 = store.get_subject(conn, "math")
python4 = store.get_subject(conn, "python")
mid4, pid4 = int(math4["id"]), int(python4["id"])
m_card = store.insert_card(conn, {"subject_id": mid4, "card_type": "move", "title": "数学卡", "status": "active"})
p_card = store.insert_card(conn, {"subject_id": pid4, "card_type": "move", "title": "Python卡", "status": "active"})
conn.commit()
embed.reset_health_cache()
vec4 = embed.embed_texts(settings4, ["极限"])[0]
embed.store_vector(conn, settings4, f"card:{p_card}", vec4)  # 预置 Python 向量：全库 prune 不能误删
payload4 = indexer.reindex_all(conn, settings4, mid4)
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys = {r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')} if space else set()
harness.check("数学卡被索引", f"card:{m_card}" in keys, str(keys))
harness.check("重建只索引数学（done = 1）", payload4.get("done") == 1, str(payload4))
harness.check("Python 预置向量仍在（prune 不误删）", f"card:{p_card}" in keys, str(keys))
harness.check("prune 没删任何键", payload4.get("pruned") == 0, str(payload4))
fake3.stop()

print("⑤ 前端轮询有上限")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
cap_block = re.search(r"ticks > 400\)[^{}]*\{[^{}]*clearInterval\(timer\)", js)
miss_block = re.search(r"misses >= 5\)[^{}]*\{[^{}]*clearInterval\(timer\)", js)
started_branch = re.search(r"started\.started\s*===\s*false", js)
harness.check("10 分钟上限分支体含 clearInterval", cap_block is not None)
harness.check("连续失败分支体含 clearInterval", miss_block is not None)
harness.check("有 started:false 分支", started_branch is not None)

print("⑥ 离线时材料页的重建按钮 disabled")
settings5 = harness.temp_settings(embed={"enabled": False})
client5 = harness.client(settings5)
html = client5.get("/materials", params={"subject": "math"}).text
harness.check("按钮 disabled", "重建嵌入索引</button>" in html and "disabled" in html, html[:300])

print("⑦ prune 失败不能毁掉索引结果")
fake4 = harness.FakeOllama()
settings6 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake4.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
harness.client(settings6)
conn = db.connect(settings6.db_path)
math6 = store.get_subject(conn, "math")
mid6 = int(math6["id"])
store.insert_card(conn, {"subject_id": mid6, "card_type": "move", "title": "极限卡", "status": "active"})
conn.commit()
embed.reset_health_cache()


def _explode_prune(conn, settings):
    raise RuntimeError("prune 故意炸")


original_prune = indexer.prune_stale
indexer.prune_stale = _explode_prune
try:
    payload6 = indexer.reindex_all(conn, settings6, mid6)
finally:
    indexer.prune_stale = original_prune
harness.check("prune 异常时仍 done", payload6.get("status") == "done", str(payload6))
harness.check("pruned = 0", payload6.get("pruned") == 0, str(payload6))
harness.check("done > 0", int(payload6.get("done") or 0) > 0, str(payload6))


def _explode_model(settings):
    raise RuntimeError("model 名故意炸")


original_model_name = embed.model_name
embed.model_name = _explode_model
try:
    boom_pruned = indexer.prune_stale(conn, settings6)
finally:
    embed.model_name = original_model_name
harness.check("prune 内部失败返回 0", boom_pruned == 0, str(boom_pruned))
conn.close()
fake4.stop()

raise SystemExit(harness.finish("T7 索引健壮性"))
