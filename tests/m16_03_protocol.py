#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T3：相位状态机 + 文本协议 + 增量折叠（纯函数，不碰模型）。

相对 brief 的两处修正（见 task-3-report.md §5）：
  * ⑨ brief 原文把「无通过记录」的 advance 放在 WAIT_FEEDBACK，但 PHASE_ACTIONS
    不允该相位 advance → 拒绝理由会变成「相位不接受动作」，测不到记录检查。
    改成 VERIFY（advance 合法、但没有 verify 事件）。
  * ⑩ brief 原文的正文不含【核查结果】，claims 恒为 False，两轮后不会降级。
    改成 D6 的真实失败形态：正文写了【核查结果】但漏了 @@TUTOR 标记。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
# GC36：学科只在 create_app 里种下，⑪ 段要 get_subject("math")，所以先起一次 app。
client = harness.client(settings)

from app import db, store
from app.services import tutor

conn = db.connect(settings.db_path)
db.migrate(conn)

print("① 九相位，顺序固定")
harness.check("9 个相位",
              tutor.PHASES == ("INIT", "DIAGNOSE", "PLAN", "WAIT_FEEDBACK", "VERIFY",
                               "NEXT_STEP", "DEGRADED", "COMPLETE", "PAUSED"),
              str(tutor.PHASES))
harness.check("PAUSED 只接受 resume",
              tutor.PHASE_ACTIONS["PAUSED"] == {"resume"}, str(tutor.PHASE_ACTIONS["PAUSED"]))

print("② 解析：整行 @@TUTOR 才算，正文提到不算")
text = "先看这一步。\n@@TUTOR action=verify verdict=通过 evidence=user reason=换元那步对了但 dx 写错了"
actions = tutor.parse_actions(text)
harness.check("抽到 1 条", len(actions) == 1, str(actions))
harness.check("动作名 verify", actions and actions[0].name == "verify", str(actions))
harness.check("带空格的 reason 整段保留",
              actions and actions[0].args.get("reason") == "换元那步对了但 dx 写错了",
              str(actions[0].args if actions else None))
harness.check("正文里出现 @@TUTOR 但不在行首 → 不解析",
              tutor.parse_actions("你可以在回复末尾写 @@TUTOR action=plan") == [])
# 提示词改版后的真实形态：标记只带短参数，六段内容走正文。
short = tutor.parse_actions("@@TUTOR action=plan step=1")
harness.check("短参数行也能解析", len(short) == 1 and short[0].args.get("step") == "1", str(short))
# 词界：@@TUTORX 不是 @@TUTOR
harness.check("@@TUTORX 不算标记（词界）",
              tutor.parse_actions("@@TUTORX action=plan") == [],
              str(tutor.parse_actions("@@TUTORX action=plan")))
harness.check("@@TUTOR 后面紧跟 = 也认（@@TUTOR action= 正常写法不受影响）",
              len(tutor.parse_actions("@@TUTOR action=pause")) == 1)
# REST_KEYS 只补命中的那一个：reason 的原话不该被塞给 query。
# ⚠️ 输入里**必须真的出现 query=**，否则新旧两版行为一样，断言就是空的
#    （旧 bug：命中 reason 后，同段 rest 又被抄给了 query）。
both = tutor._parse_marker_line("@@TUTOR action=skip reason=他不懂 query= 是什么意思")
harness.check("reason 命中时，同段 rest 不许抄给 query",
              "query" not in both.args, str(both.args))
harness.check("reason 原话完整保留",
              both.args.get("reason") == "他不懂 query= 是什么意思", str(both.args))
only_q = tutor._parse_marker_line("@@TUTOR action=research query=洛必达 前提")
harness.check("query 命中时不污染 reason", "reason" not in only_q.args, str(only_q.args))
harness.check("query 原话完整保留",
              only_q.args.get("query") == "洛必达 前提", str(only_q.args))

print("③ split_markers：标记行剥掉，正文留着")
body, acts = tutor.split_markers("【核查结果】通过\n【原因】对了\n@@TUTOR action=verify verdict=通过")
harness.check("正文不含标记", "@@TUTOR" not in body, body)
harness.check("正文仍在", "【核查结果】通过" in body, body)
harness.check("动作抽出 1 条", len(acts) == 1, str(acts))
# 只剥**真标记**：以 @@TUTOR 开头但解析不出 Action 的是内容，必须留着
explain = "【请执行】1. 看下面这行\n@@TUTOR 是给用户看的说明"
keep_body, keep_acts = tutor.split_markers(explain)
harness.check("解析不出的 @@TUTOR 行当正文保留",
              "@@TUTOR 是给用户看的说明" in keep_body, keep_body)
harness.check("它也不该被算成动作", keep_acts == [], str(keep_acts))
harness.check("它还得留在【请执行】段里",
              "是给用户看的说明" in (tutor.parse_step_block(explain + "\n【合格标准】s") or {}).get("action", ""),
              str(tutor.parse_step_block(explain + "\n【合格标准】s")))

print("④ parse_step_block：缺【合格标准】就不受理")
good = "【当前板块】换元\n【本步目标】把 dx 换成 du\n【请执行】1. 令 u=x+1\n【预期结果】式子只剩 u\n【合格标准】你能写出 du=dx"
block = tutor.parse_step_block(good)
harness.check("六段都抽到了", block is not None and block["goal"] == "把 dx 换成 du", str(block))
harness.check("请反馈缺省有默认值", block and "文字" in block["feedback"], str(block and block["feedback"]))
harness.check("缺合格标准 → None",
              tutor.parse_step_block("【本步目标】x\n【请执行】y") is None)
harness.check("缺请执行 → None",
              tutor.parse_step_block("【本步目标】x\n【合格标准】y") is None)

print("⑤ norm_verdict：精确匹配 + 默认拒绝——「没通过」绝不许被判成「通过」")
for bad, want in [
    ("没通过", "不通过"), ("无法通过", "不通过"), ("未通过", "不通过"),
    ("不通过", "不通过"), ("通过", "通过"), ("通过。", "通过"),
    ("无法判断", "无法判断"), ("不确定", "无法判断"),
    ("大概可以吧", "无法判断"), ("也许通过", "无法判断"),
    ("", "无法判断"), ("not ok", "无法判断"), ("failed", "不通过"),
    # 带补充说明的：无否定词才算通过；一有否定词就降级（保守 = 安全）
    ("通过（第三步可以更简洁）", "通过"), ("通过（但第三节不确定）", "无法判断"),
    ("这一步无法通过", "不通过"),
    ("没通过，第三步符号错了", "不通过"), ("非常好，通过了", "通过"),
    ("pass", "通过"), ("ok", "通过"), ("FAIL", "不通过"),
]:
    harness.check(f"norm_verdict({bad!r}) == {want}", tutor.norm_verdict(bad) == want,
                  f"实际 {tutor.norm_verdict(bad)}")
# 子串匹配的原始 bug 在这里钉死：整台机器最不能犯的错。
harness.check("子串陷阱：'通过' 在 '没通过' 里，但不许返回「通过」",
              tutor.norm_verdict("没通过") != "通过")
harness.check("子串陷阱：'ok' 在 'not ok' 里，但不许返回「通过」",
              tutor.norm_verdict("not ok") != "通过")

print("⑥ 相位不合法被拒，且状态不变")
state = tutor.TutorState()
notes = []
state2, notes = tutor.apply_actions(
    state, [tutor.Action("verify", {"verdict": "通过"})],
    text="【核查结果】通过", user_text="做完了", has_images=False, seq=1,
)
harness.check("INIT 下 verify 被拒", state2.phase == "INIT", state2.phase)
harness.check("拒绝原因写出来了", any("不接受动作 verify" in n for n in notes), str(notes))

print("⑦ plan 建立计划，相位进 WAIT_FEEDBACK，合格标准冻结")
state3, notes3 = tutor.apply_actions(
    tutor.TutorState(), [tutor.Action("plan", {"goal": "弄懂换元"})],
    text=good, user_text="我想学换元", has_images=False, seq=2,
)
harness.check("进 WAIT_FEEDBACK", state3.phase == "WAIT_FEEDBACK", state3.phase)
harness.check("有 1 步", len(state3.steps) == 1, str(len(state3.steps)))
harness.check("goal 记下了", state3.goal == "弄懂换元", str(state3.goal))
harness.check("第 1 步 key = 换元#1", state3.step_key == "换元#1", state3.step_key)

changed = good.replace("【合格标准】你能写出 du=dx", "【合格标准】你能讲出为什么要令 u=x+1")
state4, notes4 = tutor.apply_actions(
    state3, [tutor.Action("plan", {})], text=changed,
    user_text="继续", has_images=False, seq=3,
)
harness.check("合格标准没被改写（计划受理锁）",
              state4.steps[0].standard == "你能写出 du=dx", state4.steps[0].standard)
harness.check("提示了锁定", any("锁定" in n for n in notes4), str(notes4))
# 新协议（提示词改版后）plan 只带 step=，goal 键根本不存在 → 必须保留现状而不是崩。
harness.check("plan 不带 goal → 保留原目标",
              state4.goal == "弄懂换元", str(state4.goal))
# 真实路径：第一轮就是 @@TUTOR action=plan step=1（没有 goal 键）。不许崩，goal 留空即可。
first, _n_first = tutor.apply_actions(
    tutor.TutorState(), tutor.parse_actions("@@TUTOR action=plan step=1"),
    text=good, user_text="我想学换元", has_images=False, seq=2,
)
harness.check("首轮 plan 只有 step= 也能建计划", first.phase == "WAIT_FEEDBACK" and len(first.steps) == 1,
              f"{first.phase}/{len(first.steps)}")
harness.check("没给目标就留空（不臆造）", first.goal is None, str(first.goal))

print("⑦b 模型原文（六段 + 末尾标记行）送进来，末段不许吃掉标记")
# T4 的装配就是 `text=result.text`（含标记）。末段若吞掉 @@TUTOR 行，合格标准会被冻结成脏值。
raw_reply = good + "\n@@TUTOR action=plan step=1"
state_raw, _n_raw = tutor.apply_actions(
    tutor.TutorState(), tutor.parse_actions(raw_reply),
    text=raw_reply, user_text="我想学换元", has_images=False, seq=2,
)
harness.check("合格标准只含正文",
              state_raw.steps[0].standard == "你能写出 du=dx", str(state_raw.steps[0].standard))
harness.check("请执行只含正文",
              state_raw.steps[0].action == "1. 令 u=x+1", str(state_raw.steps[0].action))
raw_verify = "【核查结果】通过\n【原因】du 换对了\n@@TUTOR action=verify verdict=通过"
harness.check("核查段也不带标记",
              tutor.parse_verify_block(raw_verify)["reason"] == "du 换对了",
              str(tutor.parse_verify_block(raw_verify)))

print("⑧ verify 落盘 → advance 才能推进")
state5, _ = tutor.apply_actions(
    state4, [tutor.Action("verify", {"verdict": "通过", "evidence": "user"})],
    text="【核查结果】通过\n【原因】du 换对了", user_text="我写完了 du=dx", has_images=False, seq=4,
)
harness.check("相位 VERIFY", state5.phase == "VERIFY", state5.phase)
harness.check("事件里有 verify", any(e["kind"] == "verify" for e in state5.events), str(state5.events[-1]))
harness.check("verdict_for 读得到", (tutor.verdict_for(state5) or {}).get("verdict") == "通过",
              str(tutor.verdict_for(state5)))

state6, notes6 = tutor.apply_actions(
    state5, [tutor.Action("advance", {})],
    text="【下一步】进入第 2 步", user_text="嗯", has_images=False, seq=5,
)
harness.check("只有一步 → COMPLETE", state6.phase == "COMPLETE", state6.phase)

print("⑧b 缺【核查结果】→ 不落盘、不推进、missed_verifies += 1（不算两次）")
state5b, notes5b = tutor.apply_actions(
    state4, [tutor.Action("verify", {"verdict": "通过"})],
    text="看起来你做得不错，我们继续。", user_text="做完了", has_images=False, seq=4,
)
harness.check("没有 verify 事件", not any(e["kind"] == "verify" for e in state5b.events), str(state5b.events))
harness.check("相位没推进", state5b.phase == "WAIT_FEEDBACK", state5b.phase)
harness.check("missed_verifies = 1（有标记但正文缺段，只计一次）",
              state5b.missed_verifies == 1, str(state5b.missed_verifies))
harness.check("提示写明不落盘", any("不落盘" in n for n in notes5b), str(notes5b))

print("⑨ advance 在没有通过记录时被拒（空守卫的反方向）")
# 相位用 VERIFY：advance 在这里合法，被拒的只能是「没有通过/跳过记录」这一条。
bad_state = tutor.TutorState(phase="VERIFY", steps=[tutor.Step(section="A", standard="s")])
bad_state2, notes9 = tutor.apply_actions(
    bad_state, [tutor.Action("advance", {})],
    text="进入下一步", user_text="嗯", has_images=False, seq=6,
)
harness.check("被拒", bad_state2.phase == "VERIFY", bad_state2.phase)
harness.check("原因写了", any("通过" in n for n in notes9), str(notes9))

print("⑩ 漏标记不是错误，是本步未核查 + 连续两轮降级")
# D6 的真实失败形态：正文写了【核查结果】，但没有 @@TUTOR action=verify。
leaky = "【核查结果】通过\n【原因】他写出了 du=dx\n看起来你已经做完了，我们进入下一步吧。"
state7, notes7 = tutor.apply_actions(
    state4, [],
    text=leaky, user_text="做完了", has_images=False, seq=7,
)
harness.check("没有 verify 事件", not any(e["kind"] == "verify" for e in state7.events), str(state7.events))
harness.check("相位没被推进", state7.phase == "WAIT_FEEDBACK", state7.phase)
harness.check("只计一次（没落盘）", state7.missed_verifies == 1, str(state7.missed_verifies))
harness.check("提示点明没落盘", any("没有落盘" in n for n in notes7), str(notes7))
state8, _ = tutor.apply_actions(
    state7, [], text=leaky, user_text="嗯", has_images=False, seq=8,
)
harness.check("连续两轮 → DEGRADED", state8.phase == "DEGRADED", state8.phase)
harness.check("降级原因写明", state8.degraded_reason == "漏标记", str(state8.degraded_reason))
# 计数器不能只有「该涨」那一侧——否则把条件改成恒 False 也测不出来。
quiet, _ = tutor.apply_actions(
    state4, [], text="继续讲这一步", user_text="嗯", has_images=False, seq=9,
)
harness.check("正文没核查结果也没标记 → 不计（不在判定场景）",
              quiet.missed_verifies == 0, str(quiet.missed_verifies))

print("⑩b 有 verify 标记 → 不计漏；相位门（INIT/COMPLETE 不算「本步未核查」）")
# ⚠️ 这里断言的是**中间态**，不是终态：`_handle_verify` 成功后会把计数清 0，
# 用 WAIT_FEEDBACK + 成功 verify 去断言「等于 0」是空守卫（删掉 `not has_verify` 照样绿）。
# 所以挑一个 verify **会被相位拒掉**的相位——处理器不跑，就没有清 0 这回事。
held = tutor.TutorState(phase="NEXT_STEP", steps=[tutor.Step(section="A", standard="s")],
                        missed_verifies=1)
held2, held_notes = tutor.apply_actions(
    held, [tutor.Action("verify", {"verdict": "通过"})],
    text="【核查结果】通过\n【原因】他做出来了", user_text="du=dx", has_images=False, seq=9,
)
harness.check("有标记 → 计数不涨（1 → 1，没被清 0 也没变成 2）",
              held2.missed_verifies == 1, str(held2.missed_verifies))
harness.check("有标记 → 不出现「没有落盘」提示",
              not any("没有落盘" in n for n in held_notes), str(held_notes))
harness.check("有标记 → 不因「漏标记」降级",
              held2.degraded_reason != "漏标记", str(held2.degraded_reason))
# 同一输入、去掉标记 → 必须涨到 2 并降级。两版差值就是「has_verify 这一条真的在起作用」。
leak_held, _ = tutor.apply_actions(
    held, [], text="【核查结果】通过\n【原因】他做出来了", user_text="du=dx", has_images=False, seq=9,
)
harness.check("同一输入去掉标记 → 涨到 2 且降级（对照组）",
              leak_held.missed_verifies == 2 and leak_held.degraded_reason == "漏标记",
              f"{leak_held.missed_verifies}/{leak_held.degraded_reason}")
# 相位门：INIT / COMPLETE 还没有（或已经结束）某一步在跑，不算「本步未核查」。
for gate_phase in ("INIT", "COMPLETE"):
    gated, _ = tutor.apply_actions(
        tutor.TutorState(phase=gate_phase), [], text="【核查结果】通过",
        user_text="嗯", has_images=False, seq=9,
    )
    harness.check(f"{gate_phase} 相位不涨 missed_verifies",
                  gated.missed_verifies == 0 and gated.phase == gate_phase,
                  f"{gated.missed_verifies}/{gated.phase}")

print("⑪ 增量折叠：读最后一条带 meta.tutor 的消息，不重放历史")
math = store.get_subject(conn, "math")
mid = int(math["id"])
sid = store.create_session(conn, mid, title="折叠")
store.add_message(conn, sid, "user", "你好")
harness.check("没有 tutor 消息 → 初始态", tutor.fold(conn, sid).phase == "INIT")

m1 = store.add_message(conn, sid, "assistant", "答案一", meta={"tutor": state6.dump()})
harness.check("折到 COMPLETE", tutor.fold(conn, sid).phase == "COMPLETE")
harness.check("水位线 = 那条消息 id", tutor.fold(conn, sid).watermark == int(m1["id"]),
              str(tutor.fold(conn, sid).watermark))
harness.check("折叠只读一条（返回形态就是一条消息）",
              set(store.latest_tutor_meta(conn, sid).keys()) == {"message_id", "tutor"},
              str(store.latest_tutor_meta(conn, sid)))
# O(1) 的反证：把「重放历史」的路堵死，fold 仍然要能跑。
# 不空守卫——任何一天有人把折叠改成 list_messages 全量重折，这一条立刻炸。
_real_list = store.list_messages
store.list_messages = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("fold 不该重放历史"))
try:
    folded_once = tutor.fold(conn, sid)
    harness.check("fold 不调 list_messages（增量而非全量重折）",
                  folded_once.phase == "COMPLETE", str(folded_once.phase))
finally:
    store.list_messages = _real_list

store.add_message(conn, sid, "user", "再说一句")
harness.check("后面的 user 消息不带状态 → 仍折到最后一条 tutor 消息",
              tutor.fold(conn, sid).phase == "COMPLETE")

m2 = store.add_message(conn, sid, "assistant", "答案二", meta={"tutor": state3.dump()})
harness.check("新消息覆盖旧状态", tutor.fold(conn, sid).phase == "WAIT_FEEDBACK")
harness.check("水位线前移", tutor.fold(conn, sid).watermark == int(m2["id"]))

print("⑫ 序列化往返不变形")
round_trip = tutor.TutorState.load(state8.dump())
harness.check("phase 一致", round_trip.phase == state8.phase)
harness.check("steps 一致", [s.standard for s in round_trip.steps] == [s.standard for s in state8.steps])
harness.check("events 一致", len(round_trip.events) == len(state8.events))
harness.check("坏输入不炸", tutor.TutorState.load({"phase": "乱写", "steps": "不是列表"}).phase == "INIT")
# 字段级兜底：meta 是历史数据，一个字符串就能让整轮 500。
dirty = tutor.TutorState.load({
    "phase": "WAIT_FEEDBACK",
    "steps": [{"section": "a", "standard": "s"}],
    "current": "第三",
    "persisted": "稍后",
    "missed_verifies": None,
    "watermark": "？",
    "version": "v2",
    "fails": {"a#1": "两次"},
    "research": {"a#1": "很多次"},
})
harness.check("current 是字符串 → 回 0", dirty.current == 0, str(dirty.current))
harness.check("persisted 坏值 → 0", dirty.persisted == 0, str(dirty.persisted))
harness.check("missed_verifies None → 0", dirty.missed_verifies == 0, str(dirty.missed_verifies))
harness.check("watermark 坏值 → 0", dirty.watermark == 0, str(dirty.watermark))
harness.check("version 坏值 → 1", dirty.version == 1, str(dirty.version))
harness.check("fails 里的坏值 → 0", dirty.fails.get("a#1") == 0, str(dirty.fails))
harness.check("research 里的坏值 → 0", dirty.research.get("a#1") == 0, str(dirty.research))
harness.check("steps/phase 仍然读对（不是整体放弃）",
              dirty.phase == "WAIT_FEEDBACK" and dirty.steps[0].standard == "s", f"{dirty.phase}/{dirty.steps}")
harness.check("fails 不是 dict 也不炸",
              tutor.TutorState.load({"fails": "不是字典"}).fails == {})
harness.check("events 不是 list 也不炸",
              tutor.TutorState.load({"events": "不是列表"}).events == [])

conn.close()
sys.exit(harness.finish("m16_03_protocol"))
