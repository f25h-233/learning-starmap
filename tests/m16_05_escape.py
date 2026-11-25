#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T5：强制出口一键直达——服务端直调状态机，零模型调用。

spec §6.7.6：阈值到达时必须**主动**给出，跳过是合法出口。
这条路径不经过 LLM：我们握着编排权，不该让他先打一句话再等模型理解。

相对 brief 的补充（见 task-5-report.md §5）：
  * ⑩ 是新增的水位线守卫：brief 的装配顺序（先 dump 进 meta、再 persist）
    会让同一条 tutor_skip 在**下一次**成功出口时被写第二遍（T4 实测过的坑，
    单轮断言测不出来）。这里用「②跳过 + ⑨暂停」两次出口做回归钉。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import chat, tutor

conn = db.connect(settings.db_path)
# `client` 已在上面建过 → 表已建、学科已种（subject 只在 create_app 里 ensure_subject）
math = store.get_subject(conn, "math")
mid = int(math["id"])
cfg = tutor.TutorConfig()

STEP = ("【当前板块】判型\n【本步目标】先判型再动手\n【请执行】1. 代 0\n"
        "【预期结果】0/0\n【合格标准】你能说出为什么不能直接代\n"
        "@@TUTOR action=plan step=1 goal=弄懂洛必达")


def fresh(title: str, fails: int = 0) -> int:
    sid = store.create_session(conn, mid, title=title)
    harness.set_mock_response(settings, "chat", STEP)
    client.post(f"/api/chat/{sid}/turn", json={"text": "我想弄懂洛必达", "extract": False})
    if fails:
        state = tutor.fold(conn, sid)
        state.fails[state.step_key] = fails
        store.add_message(conn, sid, "assistant", "（测试埋点）", meta={"tutor": state.dump()})
    return sid


print("① 只能一键这三个：判定与推进一律拒绝（GC26 的红线）")
sid = fresh("出口")
for bad in ("verify", "advance", "back", "plan"):
    resp = client.post(f"/api/chat/{sid}/tutor/{bad}", json={"reason": "x"})
    harness.check(f"{bad} 被拒", resp.status_code == 400, f"{resp.status_code} {resp.text[:120]}")
harness.check("被拒时状态没动", tutor.fold(conn, sid).phase == "WAIT_FEEDBACK",
              tutor.fold(conn, sid).phase)
# 白名单必须**按动作名**拒，不能靠「参数缺了正好也报错」碰巧拒掉：
# 请求体同时带 goal 时，若动作名检查被删，verify 会掉进 retarget 分支**改掉目标**。
for bad in ("verify", "advance", "back", "plan", "resume"):
    resp = client.post(f"/api/chat/{sid}/tutor/{bad}", json={"reason": "x", "goal": "偷偷改目标"})
    harness.check(f"{bad} 带 goal 仍被拒", resp.status_code == 400, f"{resp.status_code} {resp.text[:120]}")
harness.check("白名单被绕：目标没被改", tutor.fold(conn, sid).goal == "弄懂洛必达",
              str(tutor.fold(conn, sid).goal))
harness.check("白名单被绕：没有多出 retarget 事件",
              not any(e["kind"] == "retarget" for e in tutor.fold(conn, sid).events),
              str(tutor.fold(conn, sid).events[-2:]))

print("② 跳过：零模型调用，状态机直接落盘")
harness.set_mock_response(settings, "chat", "这个回复不该被用到")
before_evidence = db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? AND kind='tutor_skip'", (sid,), 0)
resp = client.post(f"/api/chat/{sid}/tutor/skip", json={"reason": "试了三次没进展"})
harness.check("200", resp.status_code == 200, resp.text[:200])
harness.check("相位进 NEXT_STEP", resp.json()["phase"] == "NEXT_STEP", resp.json().get("phase"))
skip_row = store.latest_tutor_meta(conn, sid)
harness.check("下一轮读得到（落库了）", skip_row is not None, str(skip_row))
after_evidence = db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? AND kind='tutor_skip'", (sid,), 0)
harness.check("写了 tutor_skip 证据", after_evidence == before_evidence + 1, f"{before_evidence}→{after_evidence}")
harness.check("reason 进了账",
              "试了三次没进展" in str(store.one(conn, "SELECT detail FROM evidence WHERE session_id = ? AND kind='tutor_skip'", (sid,))),
              "")
msgs = store.list_messages(conn, sid)
harness.check("落库的那条标了 system_note（不是模型说的）",
              '"system_note": true' in (msgs[-1].get("meta_json") or ""), str(msgs[-1].get("meta_json"))[:120])

print("②b 按钮与模型**同一套相位校验**（不是第二条规则路径）")
# ② 之后相位是 NEXT_STEP，而 PHASE_ACTIONS["NEXT_STEP"] 里没有 skip。
# 若按钮另写一套规则（「跳过总是允许」），这条会绿 → 两套规则漂移的入口就开了。
again = client.post(f"/api/chat/{sid}/tutor/skip", json={"reason": "再来一次"})
harness.check("NEXT_STEP 下再跳过被拒（与模型同一张相位表）",
              again.status_code == 400, f"{again.status_code} {again.text[:120]}")
harness.check("拒了就没多写证据",
              db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? AND kind='tutor_skip'", (sid,), 0)
              == before_evidence + 1,
              "")

print("③ 跳过不留原因也不报错（替他写一句实话，但要说出口）")
sid2 = fresh("空原因")
resp2 = client.post(f"/api/chat/{sid2}/tutor/skip", json={})
harness.check("200", resp2.status_code == 200, resp2.text[:200])
detail = store.one(conn, "SELECT detail FROM evidence WHERE session_id = ? AND kind='tutor_skip'", (sid2,))
harness.check("自动补了原因", "跳过" in str(detail), str(detail))

print("④ 暂停 / 继续：暂停不作废证据")
sid3 = fresh("暂停")
tutor.persist(conn, tutor.TutorState(phase="VERIFY", events=[
    {"kind": "verify", "step": "判型#1", "verdict": "通过", "seq": 99},
]), session_id=sid3)
st3 = tutor.fold(conn, sid3)
st3.events = [{"kind": "verify", "step": "判型#1", "verdict": "通过", "seq": 99}]
store.add_message(conn, sid3, "assistant", "x", meta={"tutor": st3.dump()})
p = client.post(f"/api/chat/{sid3}/tutor/pause", json={})
harness.check("暂停 200", p.status_code == 200, p.text[:200])
harness.check("相位 PAUSED", tutor.fold(conn, sid3).phase == "PAUSED", tutor.fold(conn, sid3).phase)
harness.check("暂停后证据还在",
              (tutor.verdict_for(tutor.fold(conn, sid3), "判型#1") or {}).get("verdict") == "通过",
              str(tutor.fold(conn, sid3).events))
p2 = client.post(f"/api/chat/{sid3}/tutor/skip", json={"reason": "x"})
harness.check("暂停时跳过被拒", p2.status_code == 400, p2.text[:120])
p2r = client.post(f"/api/chat/{sid3}/tutor/retarget", json={"goal": "换个目标"})
harness.check("暂停时换目标也被拒", p2r.status_code == 400, p2r.text[:120])

print("⑤ 换目标：原目标留着，回头能换回来")
sid4 = fresh("换目标")
r = client.post(f"/api/chat/{sid4}/tutor/retarget", json={"goal": "先把导数定义弄懂"})
harness.check("200", r.status_code == 200, r.text[:200])
st4 = tutor.fold(conn, sid4)
harness.check("目标改了", st4.goal == "先把导数定义弄懂", str(st4.goal))
harness.check("原目标留着", st4.original_goal == "弄懂洛必达", str(st4.original_goal))
harness.check("记了 retarget 事件", any(e["kind"] == "retarget" for e in st4.events), str(st4.events[-2:]))
empty = client.post(f"/api/chat/{sid4}/tutor/retarget", json={"goal": "  "})
harness.check("空目标 400", empty.status_code == 400, empty.text[:120])

print("⑥ 阈值：GET 说该显示，且只有服务端算得出")
sid5 = fresh("阈值", fails=3)
info = client.get(f"/api/chat/{sid5}/tutor").json()
harness.check("enabled", info.get("enabled") is True, str(info))
harness.check("at_threshold", info.get("at_threshold") is True, str(info))
harness.check("fails = 3", info.get("fails") == 3, str(info.get("fails")))
low = client.get(f"/api/chat/{fresh('没到阈值', fails=1)}/tutor").json()
harness.check("没到阈值时 at_threshold=False", low.get("at_threshold") is False, str(low))

print("⑦ 关掉引导 → 整条出口链都关")
tutor.set_enabled(conn, False)
info2 = client.get(f"/api/chat/{sid5}/tutor").json()
harness.check("enabled=False", info2.get("enabled") is False, str(info2))
blocked = client.post(f"/api/chat/{sid5}/tutor/skip", json={"reason": "x"})
harness.check("落库入口 404（引导没开）", blocked.status_code == 404, blocked.text[:120])
tutor.set_enabled(conn, True)

print("⑧ 前端有按钮、有刷新、且 hidden 有样式（本机坑：作者样式会盖掉 [hidden]）")
ROOT = Path(__file__).resolve().parent.parent
CHAT_HTML = (ROOT / "templates" / "chat.html").read_text(encoding="utf-8")
APP_JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
for action in ("skip", "pause", "retarget", "resume"):
    harness.check(f"模板有 {action} 按钮", f'data-escape="{action}"' in CHAT_HTML, "")
harness.check("绑定了 bindTutorEscape", "bindTutorEscape(" in CHAT_HTML, "")
harness.check("JS 有 tutorEscape", "function tutorEscape" in APP_JS, "")
harness.check("JS 有 refreshTutorEscape", "function refreshTutorEscape" in APP_JS, "")
harness.check(".tutor-escape[hidden] 有显式样式", ".tutor-escape[hidden]" in CSS, "")
# 暂停态必须把「暂停」换成「继续」：点还在的 pause 只会 400，用户看不出能出来。
# 探针选「按 dataset.escape 与 'resume' 比较」这一句——只写死 'resume' 不够，
# 字符串出现在任何地方都能过，测不到「真的在切按钮」。
harness.check("JS 暂停态按 data.paused 切按钮",
              "data.paused" in APP_JS and "dataset.escape !== 'resume'" in APP_JS,
              "需要 paused 分支 + 按 escape 名切换")
harness.check(".btn[hidden] 也有显式样式（.btn 是 inline-block，会盖掉 [hidden]）",
              ".tutor-escape .btn[hidden]" in CSS, "")

print("⑨ 不调模型：出口路径根本不碰 llm")
# ⚠️ 不能数 llm_call 表：mock provider 不进 `_log_call`，那条断言在测试环境下恒真（空守卫）。
# 直接盯着 `chat.complete` / `llm.stream` 这两个入口。
from app.services import chat as chat_svc
import app.llm as llm_mod

hits = []
orig_complete, orig_stream = chat_svc.complete, chat_svc.llm_stream
chat_svc.complete = lambda *a, **k: hits.append("complete") or orig_complete(*a, **k)
chat_svc.llm_stream = lambda *a, **k: hits.append("stream") or orig_stream(*a, **k)
try:
    client.post(f"/api/chat/{sid}/tutor/pause", json={})
    harness.check("一键出口零模型调用", hits == [], str(hits))
finally:
    chat_svc.complete, chat_svc.llm_stream = orig_complete, orig_stream

print("⑪ 暂停 → 一键继续（否则模型一漏标记，用户永久卡在 PAUSED）")
sid_p = fresh("暂停后继续")
p = client.post(f"/api/chat/{sid_p}/tutor/pause", json={})
harness.check("先暂停", p.json().get("phase") == "PAUSED", str(p.json()))
r = client.post(f"/api/chat/{sid_p}/tutor/resume", json={})
harness.check("一键继续 200", r.status_code == 200, r.text[:200])
# `.get` 而不是 `[...]`：400 时 body 没有 phase 键，下标会让整套测试在这里崩掉，
# 后面的断言就一条都报不出来（第一轮实测就是这么被遮住的）。
harness.check("回到暂停前的相位", r.json().get("phase") == "WAIT_FEEDBACK", str(r.json()))
harness.check("继续之后判定仍不给点",
              client.post(f"/api/chat/{sid_p}/tutor/verify", json={}).status_code == 400)
harness.check("继续之后跳过恢复可用",
              client.post(f"/api/chat/{sid_p}/tutor/skip", json={"reason": "x"}).status_code == 200)
# 反方向：不在暂停时点 resume 不许把状态机推走（apply_actions 会给「当前没有暂停」）。
sid_q = fresh("没暂停时点继续")
noop = client.post(f"/api/chat/{sid_q}/tutor/resume", json={})
harness.check("没暂停时点继续 → 400，不是静默 200", noop.status_code == 400, noop.text[:120])
harness.check("没暂停时点继续，相位不动",
              tutor.fold(conn, sid_q).phase == "WAIT_FEEDBACK", tutor.fold(conn, sid_q).phase)
harness.check("没暂停时点继续，没多写证据",
              db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ?", (sid_q,), 0) == 0,
              "")
# 暂停态下 resume 之外仍然全拒（硬约束 1 不被这次放宽）：④ 已断言 skip/retarget，
# 这里补 verify / advance。
p_again = client.post(f"/api/chat/{sid_p}/tutor/pause", json={})
harness.check("再暂停", p_again.json().get("phase") == "PAUSED", str(p_again.json()))
for bad in ("verify", "advance", "back", "plan"):
    rr = client.post(f"/api/chat/{sid_p}/tutor/{bad}", json={"goal": "x"})
    harness.check(f"暂停态 {bad} 仍被拒", rr.status_code == 400, f"{rr.status_code} {rr.text[:100]}")

print("⑩ 水位线：连续两次出口不许把同一条证据写两遍（T4 的顺序守卫）")
# 新增段（brief 无）：② 跳过 + ⑨ 暂停是两次**成功**出口。若 meta 里存的是
# persist **之前**的水位，⑨ 折叠回旧水位后会把 ② 的 skip 再写一遍。
skip_rows = db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? AND kind='tutor_skip'", (sid,), 0)
harness.check("两次出口后 tutor_skip 仍只有 1 行", skip_rows == 1, f"实际 {skip_rows} 行")
last_meta = store.latest_tutor_meta(conn, sid) or {}
saved = last_meta.get("tutor") or {}
harness.check("meta 里的水位等于事件总数（不是旧值）",
              saved.get("persisted") == len(saved.get("events") or []),
              f"persisted={saved.get('persisted')} events={len(saved.get('events') or [])}")

conn.close()
sys.exit(harness.finish("m16_05_escape"))
