#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T4：状态块注入、chat 接线、meta 落库（出口标准 7）。

相对 brief 的两处修正（见 task-4-report.md §5）：
  * ⑤ brief 原断言「system 里不含【当前板块】」用的是六段标签名，而
    `chat_system.md` 正文里本来就有这个标签（GC29 固定）→ 必误红。
    改成用状态块整体 + 状态块专有行（「（第 1/1 步）」「【核查结论】」）做探针，
    不变量（system 里没有状态块）不变。
  * ② brief 的 long_state 实测只有 548 字符，**根本没超 600 预算**，
    裁剪分支一次都没走到（空守卫）。补 ②b 用一条真实超预算的长跳过行，
    同时断言裁掉的确实是可裁行、关键行仍在。
"""

from __future__ import annotations

import json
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
sid = store.create_session(conn, mid, title="状态块")

cfg = tutor.TutorConfig()

print("① 出口 7：状态块 ≤600 字符，且含三段关键行")
state = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    goal="弄懂换元",
    steps=[tutor.Step(section="换元", goal="把 dx 换成 du", action="1. 令 u=x+1",
                      expected="只剩 u", feedback="文字", standard="你能写出 du=dx")],
    current=0,
)
block = tutor.render_state(state, cfg)
harness.check("短状态块 ≤ 600", len(block) <= 600, f"len={len(block)}")
for label in ("【当前板块】", "【请执行】", "【合格标准】"):
    harness.check(f"含关键行 {label}", label in block, block[:200])

print("② 超预算裁剪：长内容被裁但关键行还在")
long_state = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", goal="目标" * 20, action="动作" * 55,
                      standard="标准" * 30)],
    current=0,
    events=[{"kind": "skip", "step": "换元#1", "reason": "太长" * 100}],
    research={"换元#1": 3},
)
long_block = tutor.render_state(long_state, cfg)
harness.check("仍 ≤ 600", len(long_block) <= 600, f"len={len(long_block)}")
harness.check("【请执行】还在", "【请执行】" in long_block, long_block[:300])
harness.check("【合格标准】还在", "【合格标准】" in long_block, long_block[:300])

print("②b 真超预算：裁剪真的发生，裁掉的是可裁行")
big_state = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", goal="把 dx 换成 du", action="1. 令 u=x+1",
                      standard="你能写出 du=dx")],
    current=0,
    # ⚠️ 必须长到「裁掉 research 之后仍然超 600」，否则只裁一行就停，
    #    「skip 被裁」那条断言就是空的（第一版写 200 就是这个问题，实测 568 根本没超）。
    events=[{"kind": "skip", "step": "换元#1", "reason": "太长" * 400}],
    research={"换元#1": 3},
)
big_block = tutor.render_state(big_state, cfg)
harness.check("裁完 ≤ 600", len(big_block) <= 600, f"len={len(big_block)}")
harness.check("可裁的【跳过提醒】被裁掉", "【跳过提醒】" not in big_block, big_block[-200:])
harness.check("可裁的【检索缓存】被裁掉", "【检索缓存】" not in big_block, big_block[-200:])
harness.check("【请执行】仍在", "【请执行】" in big_block, big_block[:300])
harness.check("【合格标准】仍在", "【合格标准】" in big_block, big_block[:300])

print("②c 只裁到够用：删一行就达标时，不许继续删别的可裁行")
# brief 的裁剪循环在内层 break 之后不检查外层总量 → 会一路删下去。
# 用「总量刚过 600、删掉检索缓存就够」的尺寸钉住它（实测 pad=428 时 602 → 584）。
trim_state = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", goal="g", action="动" * 428, standard="你能写出 du=dx")],
    current=0,
    events=[{"kind": "skip", "step": "换元#1", "reason": "短"}],
    research={"换元#1": 3},
    pending_no_info_at="换元#1",
)
lines_before = tutor._state_lines(trim_state, cfg)
raw_len = len("\n".join(text for _, text in lines_before))
trim_block = tutor.render_state(trim_state, cfg)
harness.check("夹具本身超预算（否则这条断言是空的）", raw_len > 600, f"raw={raw_len}")
harness.check("裁到 ≤600", len(trim_block) <= 600, f"len={len(trim_block)}")
harness.check("【跳过提醒】没被多裁", "【跳过提醒】" in trim_block, trim_block[-200:])
harness.check("【上一轮】没被多裁", "【上一轮】" in trim_block, trim_block[-200:])
harness.check("该裁的【检索缓存】确实裁了", "【检索缓存】" not in trim_block, trim_block[-200:])

print("③ 强制出口：失败到阈值必须主动给")
forced = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="你能写出 du=dx")],
    fails={"换元#1": 3},
)
forced_block = tutor.render_state(forced, cfg)
harness.check("出现【强制出口】", "【强制出口】" in forced_block, forced_block)
harness.check("三选一写全", "跳过" in forced_block and "暂停" in forced_block and "换个目标" in forced_block)

print("④ GC30：依据描述结果，不描述意图")
harness.check("没有「本来想」这类措辞",
              "本来想" not in forced_block and "打算降" not in forced_block)

print("⑤ chat.build_messages：状态块在 user 正文最前，system 里没有")
store.add_message(conn, sid, "user", "第一句", )
msgs = chat.build_messages(conn, settings, sid, "这一轮的问题", state_block=block)
harness.check("第一条是 system", msgs[0]["role"] == "system")
# 【当前板块】是六段标签名，人设正文里本来就有；拿它探针会误红。
# 这里改用整块 + 状态块专有行（只由 render_state 产出）做探针。
harness.check("system 里不含状态块", block not in msgs[0]["content"], msgs[0]["content"][:100])
harness.check("system 里不含状态块专有行",
              "（第 1/1 步）" not in msgs[0]["content"]
              and "【核查结论】" not in msgs[0]["content"],
              msgs[0]["content"][:100])
last = msgs[-1]
harness.check("最后一条是 user", last["role"] == "user", last["role"])
body = last["content"] if isinstance(last["content"], str) else last["content"][0]["text"]
harness.check("状态块在正文最前", body.startswith("【当前板块】"), body[:60])
harness.check("问题紧随其后", "这一轮的问题" in body, body[-60:])
harness.check("历史里本轮 user 没有重复两次",
              sum(1 for m in msgs if m["role"] == "user" and "这一轮的问题" in str(m["content"])) == 1,
              str([m["role"] for m in msgs]))

print("⑥ 关掉引导 → 退回旧人设，且不注入状态块")
tutor.set_enabled(conn, False)
msgs_off = chat.build_messages(conn, settings, sid, "这一轮的问题", state_block=block)
harness.check("system 是旧人设", "陪学的老师" in msgs_off[0]["content"], msgs_off[0]["content"][:60])
harness.check("状态块不注入", "【当前板块】" not in str(msgs_off[-1]["content"]))
tutor.set_enabled(conn, True)

print("⑦ persist：verify 落 evidence，幂等")
st = tutor.TutorState(phase="VERIFY", events=[
    {"kind": "plan", "step": "A#1"},
    {"kind": "verify", "step": "A#1", "verdict": "通过", "reason": "对", "seq": 9},
])
n1 = tutor.persist(conn, st, session_id=sid)
harness.check("写了 1 条（plan 不是证据）", n1 == 1, str(n1))
rows = db.rows(conn, "SELECT kind, grade, grade_kind FROM evidence WHERE session_id = ? AND kind LIKE 'tutor_%'", (sid,))
harness.check("落成 tutor_verify", [r["kind"] for r in rows] == ["tutor_verify"], str(rows))
harness.check("通过 → grade=1 binary", rows and rows[0]["grade"] == 1.0 and rows[0]["grade_kind"] == "binary", str(rows))
n2 = tutor.persist(conn, st, session_id=sid)
harness.check("再写一次是 0（水位线挡住）", n2 == 0, str(n2))

st2 = tutor.TutorState(phase="DEGRADED", events=[
    {"kind": "verify", "step": "A#1", "verdict": "无法判断", "reason": "看不出来"},
])
tutor.persist(conn, st2, session_id=sid)
row = db.one(conn, "SELECT grade, grade_kind FROM evidence WHERE session_id = ? AND kind='tutor_verify' ORDER BY id DESC LIMIT 1", (sid,))
harness.check("GC7：无法判断 → grade IS NULL，不是 0", row["grade"] is None and row["grade_kind"] == "none", str(row))

print("⑧ 端到端（HTTP）：一轮打进去，状态落到 meta 上")
harness.set_mock_response(
    settings, "chat",
    "【当前板块】换元\n【本步目标】把 dx 换成 du\n【请执行】1. 令 u=x+1\n"
    "【预期结果】式子只剩 u\n【请反馈】文字\n【合格标准】你能写出 du=dx\n"
    "@@TUTOR action=plan step=1 goal=弄懂换元",
)
sid2 = store.create_session(conn, mid, title="E2E")
resp = client.post(f"/api/chat/{sid2}/turn", json={"text": "我想弄懂换元", "extract": False})
harness.check("HTTP 200", resp.status_code == 200, resp.text[:200])
row = store.latest_tutor_meta(conn, sid2)
harness.check("meta.tutor 落库了", row is not None, str(row))
harness.check("相位进 WAIT_FEEDBACK", (row or {}).get("tutor", {}).get("phase") == "WAIT_FEEDBACK",
              str((row or {}).get("tutor", {}).get("phase")))
saved = store.list_messages(conn, sid2)
harness.check("落库正文剥掉了标记行", all("@@TUTOR" not in (m["content"] or "") for m in saved),
              str([m["content"][-40:] for m in saved]))
harness.check("合格标准进了 steps", (row or {}).get("tutor", {}).get("steps", [{}])[0].get("standard") == "你能写出 du=dx",
              str((row or {}).get("tutor", {}).get("steps")))

print("⑧b 同一批事件不许写两遍证据（水位线在装配路径上真的生效）")
# 这是 ⑧ 之外新增的：brief 的 ⑦ 只测「同一个 state 对象连着 persist 两次」，
# 而真实路径每轮 `fold` 都从 meta 读回一个新对象——水位若在 dump 之后才推进，
# 存进 meta 的是旧值，下一轮会把握过的 verify 再写一次（实测 3 轮 = 2 行）。
sid3 = store.create_session(conn, mid, title="重复证据")
STEP = ("【当前板块】换元\n【本步目标】把 dx 换成 du\n【请执行】1. 令 u=x+1\n"
        "【合格标准】你能写出 du=dx\n")


def _turn(session_id: int, text: str, reply: str) -> None:
    harness.set_mock_response(settings, "chat", reply)
    resp = client.post(f"/api/chat/{session_id}/turn", json={"text": text, "extract": False})
    assert resp.status_code == 200, resp.text[:300]


_turn(sid3, "开始", STEP + "@@TUTOR action=plan step=1")
_turn(sid3, "做完了", "【核查结果】通过\n【原因】对\n@@TUTOR action=verify verdict=通过")
_turn(sid3, "然后呢", "接着讲下一步")
dup = db.scalar(
    conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? AND kind='tutor_verify'", (sid3,), 0
)
harness.check("三轮下来 tutor_verify 只有 1 行", dup == 1, f"实际 {dup} 行")
saved3 = store.latest_tutor_meta(conn, sid3)
harness.check("meta 里的水位等于事件总数（不是旧值）",
              (saved3 or {}).get("tutor", {}).get("persisted")
              == len((saved3 or {}).get("tutor", {}).get("events") or []),
              str((saved3 or {}).get("tutor", {}).get("persisted")))

print("⑨ 配置页可见（GC28）")
g = client.get("/api/config/tutor")
harness.check("GET 拿到四项 + invalid_keys", g.status_code == 200 and "invalid_keys" in g.json(), g.text[:200])
p = client.post("/api/config/tutor", json={"enabled": False})
harness.check("POST 能关", p.status_code == 200 and p.json()["enabled"] is False, p.text[:200])
client.post("/api/config/tutor", json={"enabled": True})

print("⑩ 零信息判据（M1.6-6）：三坑各守两侧")
for text in ("不行", "还是不行。", "不对！", "没反应", "不会", "看不懂"):
    harness.check(f"「{text}」算零信息", tutor.is_no_info(text), text)
for text in ("我算到这一步了", "报错是 NameError", "我按你说的把 dx 换成 du 了，但是化简不出来", "结果对不上，是 1/2"):
    harness.check(f"「{text[:12]}…」不算", not tutor.is_no_info(text), text)
harness.check("空串算零信息", tutor.is_no_info(""), "")
harness.check("只有标点算零信息", tutor.is_no_info("。。。"), "。。。")

waiting = tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")])
harness.check("坑二：带图不计失败",
              tutor.note_user_turn(waiting, "不行", has_images=True).fail_count() == 0, "")
s1 = tutor.note_user_turn(waiting, "还是不行")
harness.check("计 1 次 + 留待认领", s1.fail_count() == 1 and s1.pending_no_info_at == "换元#1",
              f"{s1.fails} / {s1.pending_no_info_at}")
s2 = tutor.note_user_turn(s1, "还是不行")
harness.check("坑三：连续两轮同句 = 2 次（不是 1 次，也不是 3 次）", s2.fail_count() == 2, str(s2.fails))
s3 = tutor.note_user_turn(s2, "我做出来了，du=dx")
harness.check("有效回复不计 + 待认领清掉",
              s3.fail_count() == 2 and s3.pending_no_info_at is None, f"{s3.fails} / {s3.pending_no_info_at}")
harness.check("PAUSED 下不计",
              tutor.note_user_turn(tutor.TutorState(phase="PAUSED", steps=[tutor.Step(section="a")], current=0), "不行").fails == {})
harness.check("INIT 下不计",
              tutor.note_user_turn(tutor.TutorState(), "不行").fails == {})

conn.close()
sys.exit(harness.finish("m16_04_state_block"))
