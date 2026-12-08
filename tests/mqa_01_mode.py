"""M2.5：聊天档位（答疑 / 专家）。spec：2026-12-04-chat-mode-design.md。

分段与计划任务一一对应：
  ① gate.bypass 与指标口径（T1）  ② 档位接线与注入（T2）
  ③ 路由与请求体（T3）            ④ 前端档位排（T4）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, prompts, store
from app.services import chat as chat_svc
from app.services import chatmode, gate, observe
from app.services import tutor

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])


def log_gate(session_id: int, decision: str, reason: str) -> int:
    """直接写一行 gate_log（不经过 decide），用来钉指标口径。"""
    return store.insert(conn, "gate_log", {
        "session_id": session_id, "message_id": None, "problem_id": None,
        "matched_card_ids": "[]", "decision": decision, "score": 0.0,
        "reason": reason, "threshold": 0.5, "strictness": "medium",
        "phase": None, "created_at": store.utcnow(),
    })


print("① gate.bypass 返回不拦的 Decision，reason 进封闭枚举")
d = gate.bypass(conn, "qa_mode")
harness.check("不拦", d.matched is False)
harness.check("reason=qa_mode", d.reason == "qa_mode", d.reason)
harness.check("qa_mode 在 REASONS 里", "qa_mode" in gate.REASONS, str(gate.REASONS))
harness.check("没有 cards", d.cards == [], str(d.cards))
harness.check("strictness 来自真实配置（不是写死的默认）",
              d.strictness == gate.load_config(conn)[0].strictness, d.strictness)

print("①b gate_uses 不把 qa_mode 算成「闸门跑过」")
sid1 = store.create_session(conn, mid, title="指标口径")
log_gate(sid1, "block", "blocked")
log_gate(sid1, "pass", "qa_mode")
log_gate(sid1, "pass", "qa_mode")
summary = observe.summary(conn, mid)
harness.check("gate_uses 只数真判断过的行（1，不是 3）",
              summary["gate_uses"] == 1, str(summary["gate_uses"]))
harness.check("gate_blocks 仍是 1（语义不变）",
              summary["gate_blocks"] == 1, str(summary["gate_blocks"]))

sys.exit(harness.finish("mqa_01_mode"))
