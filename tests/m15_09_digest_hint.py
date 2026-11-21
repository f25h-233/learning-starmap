#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-09：收个尾的三态提示——兜底 / 空场 / 真成功必须分开说。

用户报的真实问题：点「收个尾」不管结果好坏都提示「收好了」。
模型失败走 fallback 时措辞仍是「收好了（按知识点分组）」；空场干脆清空右栏还说收好了。
这一轮：generate 带出 fallback_reason、status_of 便宜读状态、右栏角标、前端三态提示。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

ROOT = Path(__file__).resolve().parent.parent
settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import digest

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

sid = store.create_session(conn, mid, title="三态提示")
c1 = store.insert_card(
    conn,
    {
        "subject_id": mid,
        "session_id": sid,
        "card_type": "move",
        "title": "看到分子分母同时趋零先判型",
        "short_title": "先判型",
        "signal": "stuck_then_solved",
    },
)
c2 = store.insert_card(
    conn,
    {
        "subject_id": mid,
        "session_id": sid,
        "card_type": "move",
        "title": "辅助函数先代端点验零",
        "short_title": "代端点",
    },
)
conn.commit()

GOOD = json.dumps(
    {
        "themes": [
            {"name": "判型在先", "takeaway": "先问端点能不能谈", "card_ids": [c1]},
            {"name": "辅助函数的用法", "takeaway": "写完先代端点验零", "card_ids": [c2]},
        ]
    },
    ensure_ascii=False,
)


def build(session_id=sid):
    return client.post(f"/api/sessions/{session_id}/digest")


def chat_html():
    return client.get(f"/chat?subject=math&session_id={sid}").text


print("① 兜底：模型失败 → status = fallback，且带出非空原因")
harness.set_mock_response(settings, "digest", "这不是 JSON")
resp = build()
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
body = resp.json()
harness.check("status = fallback", body.get("status") == "fallback", str(body)[:300])
reason = body.get("fallback_reason")
harness.check("fallback_reason 非空", bool(reason), str(reason))
harness.check(
    "fallback_reason 带异常类型名（LLMError）",
    isinstance(reason, str) and "LLMError" in reason,
    str(reason),
)

print("② ok：合法 mock → status = ok 且 fallback_reason 为 None")
harness.set_mock_response(settings, "digest", GOOD)
resp = build()
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
body = resp.json()
harness.check("status = ok", body.get("status") == "ok", str(body)[:300])
harness.check("ok 时有 items", len(body.get("items") or []) >= 1, str(body)[:200])
harness.check("ok 时 fallback_reason 是 None", body.get("fallback_reason") is None, str(body.get("fallback_reason")))

print("③ 空场：零 active 卡 → ok + items = [] + 不带原因")
empty_sid = store.create_session(conn, mid, title="空场提示")
resp = build(empty_sid)
harness.check("空场 200", resp.status_code == 200, resp.text[:200])
body = resp.json()
harness.check("空场 status = ok", body.get("status") == "ok", str(body)[:200])
harness.check("空场 items = []", body.get("items") == [], str(body)[:200])
harness.check("空场 fallback_reason 为 None", body.get("fallback_reason") is None, str(body.get("fallback_reason")))

print("④ 右栏兜底角标：fallback 显示、ok 消失（正例与负例都要）")
harness.set_mock_response(settings, "digest", "这不是 JSON")
build()
harness.check(
    "status_of 读到 fallback",
    digest.status_of(conn, sid) == "fallback",
    str(digest.status_of(conn, sid)),
)
page = chat_html()
harness.check("fallback 时聊天页出现「兜底」角标", "兜底" in page, "页面里找不到「兜底」")

harness.set_mock_response(settings, "digest", GOOD)
build()
harness.check(
    "status_of 读到 ok",
    digest.status_of(conn, sid) == "ok",
    str(digest.status_of(conn, sid)),
)
page = chat_html()
harness.check("ok 时聊天页没有「兜底」角标", "兜底" not in page, "不该出现「兜底」却出现了")
never_sid = store.create_session(conn, mid, title="没收据")
harness.check(
    "从没生成过收据的会话 status_of 是 None",
    digest.status_of(conn, never_sid) is None,
    str(digest.status_of(conn, never_sid)),
)

print("⑤ 前端三态源码守卫：buildDigest 不再无条件说「收好了」")
js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
fn_body = js.split("async function buildDigest", 1)[1].split("\n}", 1)[0]
harness.check("切出了函数体（含 setHint、长度合理）", "setHint" in fn_body and len(fn_body) > 200, str(len(fn_body)))
harness.check("含 fallback 分支", "data.status === 'fallback'" in fn_body, fn_body[:300])
harness.check(
    "含空场分支（items.length 的否定判断）",
    "!items.length" in fn_body or bool(re.search(r"!\s*items\.length", fn_body)),
    fn_body[:300],
)
harness.check("空场文案「收不了尾」", "收不了尾" in fn_body, fn_body[:300])
harness.check(
    "旧的无条件文案已删除",
    "收好了（按知识点分组）" not in fn_body,
    "仍然存在「收好了（按知识点分组）」",
)
hint_errors = re.findall(r"setHint\([^)]*,\s*true\)", fn_body)
harness.check(
    "兜底与空场都标错误态（setHint 带 true ≥ 2）",
    len(hint_errors) >= 2,
    str(hint_errors),
)

conn.close()
raise SystemExit(harness.finish("M1.5-09 收个尾三态提示"))
