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

print("⑤b 连续两轮同句：历史不能被弹掉（if/while 的真守卫）")
# ⑤ 的夹具只有一条历史 user，而它正是被 pop 的那条 → `if` 和 `while` 两种实现
# 都只剩 system+user，那条断言测不出区别。这里造「前两轮也是同一句话」。
sid5 = store.create_session(conn, mid, title="同名")
for _ in range(2):
    store.add_message(conn, sid5, "user", "这道题怎么做")
    store.add_message(conn, sid5, "assistant", "先看条件。")
msgs2 = chat.build_messages(conn, settings, sid5, "这道题怎么做", state_block=block)
users = [m for m in msgs2 if m["role"] == "user"]
harness.check("历史里那两轮 user 都还在（共 3 条）", len(users) == 3, str([str(m["content"])[:20] for m in users]))
harness.check("本轮在最后一条", str(users[-1]["content"]).endswith("这道题怎么做"),
              str(users[-1]["content"])[-40:])

# ⚠️ 光靠上面那条**测不出 `if` 和 `while` 的区别**：历史是 user/assistant 交替，
#    `while` 弹掉最后一条 user 之后下一条是 assistant，自然停下。
#    真正的区分场景是**历史末尾连着两条 user**——上一轮 assistant 落了空正文，
#    `_history_for_llm` 会跳过空 content；或者用户连发两条中间没有回复。
sid6h = store.create_session(conn, mid, title="连发两轮")
store.add_message(conn, sid6h, "user", "第一问")
store.add_message(conn, sid6h, "assistant", "")      # 空正文：历史里会被跳过
store.add_message(conn, sid6h, "user", "第二问")
# ⚠️ 契约：`build_messages` 假定**本轮 user 已经落库**（send_turn/stream_turn 都是这么调的）。
#    所以夹具也必须先落「第三问」，否则最后一条历史是「第二问」，被 pop 掉的是它。
store.add_message(conn, sid6h, "user", "第三问")
msgs_while = chat.build_messages(conn, settings, sid6h, "第三问", state_block=block)
users_while = [m for m in msgs_while if m["role"] == "user"]
harness.check("末尾连续两条 user 时，只弹本轮那一条（历史 2 条 + 本轮 1 条 = 3）",
              len(users_while) == 3, str([str(m["content"])[:12] for m in users_while]))
harness.check("第一问没被吞掉", any("第一问" in str(m["content"]) for m in users_while),
              str([str(m["content"])[:12] for m in users_while]))
harness.check("第二问没被吞掉", any("第二问" in str(m["content"]) for m in users_while),
              str([str(m["content"])[:12] for m in users_while]))

print("⑥ 关掉引导（= 答疑档）→ 换答疑人设，且不注入状态块")
tutor.set_enabled(conn, False)
msgs_off = chat.build_messages(conn, settings, sid, "这一轮的问题", state_block=block)
harness.check("system 是答疑人设", "答疑老师" in msgs_off[0]["content"], msgs_off[0]["content"][:60])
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

print("⑪ 真实注入：状态块真的进了模型请求")
# ⑤ 是直调 `build_messages`，⑧ 只看 meta——「状态块真的进了模型请求」此前零覆盖：
# 把 chat.py 里的 state_block 传空 / 删掉 render_state，全部断言仍然绿。
# ⚠️ 不要用 llm_call.request_json 断言：mock provider 不走 _log_call，那是空守卫。
from app.services import chat as chat_svc

captured: list[list[dict]] = []
orig_complete = chat_svc.complete


def _capture(task, msgs, *args, **kwargs):
    captured.append(msgs)
    return orig_complete(task, msgs, *args, **kwargs)


chat_svc.complete = _capture
try:
    harness.set_mock_response(
        settings, "chat",
        "【当前板块】判型\n【本步目标】先代 0\n【请执行】1. 代 0\n"
        "【合格标准】你说得出为什么\n@@TUTOR action=plan step=1",
    )
    client.post(f"/api/chat/{sid3}/turn", json={"text": "接着来", "extract": False})
finally:
    chat_svc.complete = orig_complete

harness.check("抓到了一次调用", len(captured) == 1, str(len(captured)))
cap_last_user = [m for m in captured[0] if m["role"] == "user"][-1]
cap_body = (
    cap_last_user["content"]
    if isinstance(cap_last_user["content"], str)
    else cap_last_user["content"][0]["text"]
)
harness.check("状态块在 user 正文最前", cap_body.startswith("【当前板块】"), cap_body[:60])
harness.check(
    "system 里没有状态块",
    all(
        "（第 " not in str(m.get("content", "")) and "【核查结论】" not in str(m.get("content", ""))
        for m in captured[0]
        if m["role"] == "system"
    ),
    "",
)

print("⑪b 零信息真的接了线（note_user_turn 在真实路径上生效）")
# 删掉 send_turn / stream_turn 里那两行 note_user_turn，此前全绿。
# ⚠️ 必须用**独立会话**：sid3 在 ⑧b 之后相位是 VERIFY，而 plan 在 VERIFY 不合法，
#    ⑪ 的那次 plan 实际被拒 → `note_user_turn` 在非 WAIT_FEEDBACK 相位一律早退，
#    夹具就白搭了（第一版正是错在这里）。
sid6 = store.create_session(conn, mid, title="零信息接线")
_turn(sid6, "开始", STEP + "@@TUTOR action=plan step=1")
harness.check("夹具相位确实在 WAIT_FEEDBACK", tutor.fold(conn, sid6).phase == "WAIT_FEEDBACK",
              tutor.fold(conn, sid6).phase)
harness.set_mock_response(settings, "chat", "再想想分母是不是也趋零。")
client.post(f"/api/chat/{sid6}/turn", json={"text": "还是不行", "extract": False})
st_zero = tutor.fold(conn, sid6)
harness.check("零信息真的计了失败", st_zero.fail_count() == 1, str(st_zero.fails))

captured.clear()
chat_svc.complete = _capture
try:
    harness.set_mock_response(settings, "chat", "再试试。")
    client.post(f"/api/chat/{sid6}/turn", json={"text": "再试试", "extract": False})
finally:
    chat_svc.complete = orig_complete
cap_body2 = [m for m in captured[0] if m["role"] == "user"][-1]
cap_text2 = (
    cap_body2["content"]
    if isinstance(cap_body2["content"], str)
    else cap_body2["content"][0]["text"]
)
harness.check("下一轮状态块带出本步失败次数", "失败 1 次" in str(cap_text2), str(cap_text2)[:200])

print("⑫ stream 入口也接线了")
sid4 = store.create_session(conn, mid, title="流式")
harness.set_mock_response(
    settings, "chat",
    "【当前板块】判型\n【本步目标】x\n【请执行】y\n【合格标准】z\n@@TUTOR action=plan step=1",
)
# 只断言「落库有状态 + 剥了标记」是不够的：把 stream 的 state_block 传空，那条也绿。
# 必须抓流式入口实际发出去的 messages（`llm_stream` 才是它的真实出口）。
stream_captured: list[list[dict]] = []
orig_stream = chat_svc.llm_stream


def _capture_stream(task, msgs, *args, **kwargs):
    stream_captured.append(msgs)
    return orig_stream(task, msgs, *args, **kwargs)


chat_svc.llm_stream = _capture_stream
try:
    with client.stream(
        "POST", f"/api/chat/{sid4}/stream", json={"text": "我想学判型", "extract": False}
    ) as resp:
        harness.check("HTTP 200", resp.status_code == 200, str(resp.status_code))
        events = []
        for line in resp.iter_lines():
            line = line.strip() if isinstance(line, str) else line.decode().strip()
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
finally:
    chat_svc.llm_stream = orig_stream

kinds = [e.get("type") for e in events]
harness.check("有 user 事件", "user" in kinds, str(kinds))
harness.check("有 done 事件", "done" in kinds, str(kinds))
# 「模型说的话真的流给前端了」——此前零覆盖：删光 content/reasoning 的吐出也全绿。
# 只断言「非空」不够（实现改成吐一个空格也能过），要断言**正文里的关键句**。
_streamed = "".join(e.get("delta") or "" for e in events if e.get("type") == "content")
harness.check("content 事件把正文流出来了", _streamed.strip() != "", str(kinds))
harness.check("流出来的正文含关键句（不是随便吐了点东西）",
              "判型" in _streamed and "【请执行】y" in _streamed, _streamed[:120])
# ⚠️ 不是「events[-1] 是 done」：main.py 的 event_stream 在 done 之后还会补一个
#    `{"type": "end"}` 收尾标记（前端靠它判流结束）。所以正确语义是「done 之后只剩 end」。
harness.check("done 之后只剩 end 收尾",
              [e.get("type") for e in events][-2:] == ["done", "end"],
              str([e.get("type") for e in events]))
harness.check("done 带 tutor 字段",
              any(e.get("tutor") for e in events if e.get("type") == "done"),
              str([e for e in events if e.get("type") == "done"]))
st4 = tutor.fold(conn, sid4)
harness.check("流式路径也落了状态", st4.phase == "WAIT_FEEDBACK", st4.phase)
harness.check("流式路径也剥了标记",
              all("@@TUTOR" not in (m["content"] or "") for m in store.list_messages(conn, sid4)), "")
harness.check("流式路径抓到了发给模型的 messages", len(stream_captured) == 1, str(len(stream_captured)))
s_user = [m for m in stream_captured[0] if m["role"] == "user"][-1]
s_body = s_user["content"] if isinstance(s_user["content"], str) else s_user["content"][0]["text"]
harness.check("流式那条也带状态块", s_body.startswith("【当前板块】"), s_body[:60])

print("⑫b 流式入口的 note_user_turn 也接了线")
# ⑪b 只钉住 send_turn 那侧（chat.py:135）；把 stream_turn 的 note_user_turn 删掉，
# 此前整套测试全绿——流式是真实主路径（前端默认走它），不能只靠非流式那条覆盖。
sid7 = store.create_session(conn, mid, title="流式零信息")
_turn(sid7, "开始", STEP + "@@TUTOR action=plan step=1")
harness.check("流式夹具相位在 WAIT_FEEDBACK", tutor.fold(conn, sid7).phase == "WAIT_FEEDBACK",
              tutor.fold(conn, sid7).phase)
harness.set_mock_response(settings, "chat", "再想想分母是不是也趋零。")
with client.stream(
    "POST", f"/api/chat/{sid7}/stream", json={"text": "还是不行", "extract": False}
) as _r:
    for _line in _r.iter_lines():
        pass  # 读完即可；这里只关心副作用
st7 = tutor.fold(conn, sid7)
harness.check("流式路径的零信息也计了失败", st7.fail_count() == 1, str(st7.fails))

print("⑬ 关键行守卫：关键行的标签不在可裁白名单里（真超预算才算数）")
# 这条不是「把 standard 塞进 TRIM_ORDER 看看」——那样等于把产品规则改坏去测一个
# 不存在的场景。要钉的是**结构不变量**：`_state_lines` 给关键行用的标签，
# 永远不在 TRIM_ORDER 里。①先验证夹具真的会触发裁剪，②再验证关键行标签不在白名单。
_split = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", action="动" * 400, standard="你能写出 du=dx")],
    events=[{"kind": "skip", "step": "换元#1", "reason": "很长" * 300}],
    research={"换元#1": 3},
)
_key_tags = {
    tag for tag, text in tutor._state_lines(_split, cfg)
    if text.startswith(("【当前板块】", "【本步目标】", "【请执行】", "【合格标准】", "【核查结论】"))
}
harness.check("关键行确实存在（不是空集合）", bool(_key_tags), str(_key_tags))
harness.check("关键行的标签都不在 TRIM_ORDER 里",
              not (_key_tags & set(tutor.TRIM_ORDER)), f"{_key_tags} ∩ {set(tutor.TRIM_ORDER)}")
guarded = tutor.render_state(_split, cfg)
harness.check("超预算夹具本身超了（否则下面两条是空的）",
              len("\n".join(t for _, t in tutor._state_lines(_split, cfg))) > 600, "")
harness.check("【合格标准】仍在", "【合格标准】" in guarded, guarded[:200])
harness.check("【请执行】仍在", "【请执行】" in guarded, guarded[:200])

print("⑭ persist 内部：写失败时水位不许推进")
# 调用方（chat.py）的顺序已钉住，但 persist **自己内部**的顺序此前零覆盖：
# 改成「先推进后写」整套仍然全绿 → 下一个人重构 persist 时会静默退化。
# 这里直接注入会抛错的 add_evidence，断言水位停在 0。
from app import store as store_mod

_p_state = tutor.TutorState(phase="VERIFY", events=[
    {"kind": "verify", "step": "A#1", "verdict": "通过", "seq": 1},
])
_orig_add_evidence = store_mod.add_evidence


def _boom(*_a, **_k):
    raise RuntimeError("写库失败")


store_mod.add_evidence = _boom
try:
    try:
        tutor.persist(conn, _p_state, session_id=sid, message_id=None)
        harness.check("应当抛错", False, "没抛")
    except RuntimeError:
        harness.check("抛错了", True)
finally:
    store_mod.add_evidence = _orig_add_evidence
harness.check("水位停在 0（没被推进）", _p_state.persisted == 0, str(_p_state.persisted))

# 第二条失败时：第一条已经落库，水位必须停在 1（不是 0、也不是 2）——否则第一条会被重写
_p2 = tutor.TutorState(phase="VERIFY", events=[
    {"kind": "verify", "step": "A#1", "verdict": "通过", "seq": 1},
    {"kind": "verify", "step": "A#2", "verdict": "通过", "seq": 2},
])
_calls = {"n": 0}
def _boom_second(*a, **k):
    _calls["n"] += 1
    if _calls["n"] == 2:
        raise RuntimeError("第二条失败")
    return _orig_add_evidence(*a, **k)

store_mod.add_evidence = _boom_second
try:
    try:
        tutor.persist(conn, _p2, session_id=sid, message_id=None)
    except RuntimeError:
        pass
finally:
    store_mod.add_evidence = _orig_add_evidence
harness.check("第二条失败时水位停在 1（第一条不会被重写）", _p2.persisted == 1, str(_p2.persisted))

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
