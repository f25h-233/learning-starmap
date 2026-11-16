#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T6：嵌入健康检查尊重 enabled + 假 Ollama 双路行为。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from app import db, embed

fake = harness.FakeOllama()
settings = harness.temp_settings(
    embed={
        "enabled": True,
        "base_url": fake.base_url,
        "model": "qwen3-embedding:0.6b",
        "timeout": 10,
    }
)
harness.client(settings)  # 建库（含 vec 扩展）

print("① 在线：探测与批量嵌入")
embed.reset_health_cache()
harness.check("available = True", embed.available(settings) is True)
status = embed.status(settings)
harness.check("status.available = True", status["available"] is True, str(status))
vectors = embed.embed_texts(settings, ["极限", "洛必达"])
harness.check("返回两条 8 维向量", vectors is not None and len(vectors) == 2 and len(vectors[0]) == 8, str(vectors))

print("② 存向量 + 检索")
conn = db.connect(settings.db_path)
stored = embed.store_vector(conn, settings, "message:1", vectors[0])
harness.check("store_vector 成功", stored is True)
hits = embed.search(conn, settings, "极限", k=5)
harness.check("向量检索命中 message:1", any(key == "message:1" for key, _ in hits), str(hits))

print("③ 关掉服务：退化且不抛异常")
fake.stop()
embed.reset_health_cache()
harness.check("available = False", embed.available(settings) is False)
harness.check("embed_texts 返回 None", embed.embed_texts(settings, ["极限"]) is None)
harness.check("search 返回空列表", embed.search(conn, settings, "极限", k=5) == [])

print("④ 配置 enabled=false 时即使服务在线也不可用")
fake2 = harness.FakeOllama()
settings2 = harness.temp_settings(
    embed={"enabled": False, "base_url": fake2.base_url, "model": "qwen3-embedding:0.6b"}
)
embed.reset_health_cache()
harness.check("enabled=false → available False", embed.available(settings2) is False)
harness.check("status.enabled = False", embed.status(settings2)["enabled"] is False)

print("⑤ 端口开着但模型没 pull：available 必须是 False")
fake3 = harness.FakeOllama(models=[])
settings3 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake3.base_url, "model": "qwen3-embedding:0.6b"}
)
embed.reset_health_cache()
harness.check("没有模型 → False", embed.available(settings3) is False)
harness.check("embed_texts 返回 None", embed.embed_texts(settings3, ["极限"]) is None)
fake3.stop()

print("⑥ 同名不同 tag：不能被前缀匹配糊弄")
fake4 = harness.FakeOllama(models=["qwen3-embedding:8b"])
settings4 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake4.base_url, "model": "qwen3-embedding:0.6b"}
)
embed.reset_health_cache()
harness.check(":8b 不算 :0.6b 已 pull", embed.available(settings4) is False)
fake4.stop()

print("⑦ 配置不写 tag 时才允许基名匹配")
fake5 = harness.FakeOllama(models=["qwen3-embedding:0.6b"])
settings5 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake5.base_url, "model": "qwen3-embedding"}
)
embed.reset_health_cache()
harness.check("不写 tag → True", embed.available(settings5) is True)
fake5.stop()
fake2.stop()
conn.close()

raise SystemExit(harness.finish("T6 嵌入健康检查"))
