#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T6：核查闸门四条硬前置（出口标准 3 / spec §6.7 M1.6-5）+ 计划受理锁。

每条前置都有「该拒」与「不该拒」两侧断言——只测一侧等于没测（T3-R19 / T5-R34 的教训）。

相对 brief 的四处修正（见 task-6-report.md §5）：

  * ③ brief 的夹具是 `user_text="做完了"`，但 `is_no_info("做完了")` 实测是 **False**
    （共享判据的否定词表里没有「做完了」——那是 M1.6-6 的「零信息反馈」判据，
    收的是「不行 / 不会 / 没反应」这类句子）。计划 §6 已裁定「两处措辞对不上时
    以 `is_no_info` 为准并在报告里指出」→ 夹具换成真零信息句「还是不行」，
    另用 ③e 把这个措辞缺口钉成事实（不是产品行为的背书）。
  * ⑦ brief 用「判不通过之后 advance」测 `_handle_advance` 的记录检查，但判不通过后
    相位是 `WAIT_FEEDBACK`，而 `PHASE_ACTIONS["WAIT_FEEDBACK"]` **不含 advance**
    → 被拒理由是相位、不是记录（T3-R12-偏差 1 同型）。拆成 ⑦a（真实路径）
    + ⑦b（手工 VERIFY 态分别喂 不通过 / 无法判断 / 通过，钉住记录检查本身）。
  * ⑥ / ④ 补上「不该锁」「带图就该放行」的另一侧。
  * ⑨ 补 HTTP 端到端：这四条闸若在装配层没接到 `user_text` / `has_images`，
    纯函数测试全绿而真实路径上是空守卫（T4-R22 的教训）。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
# GC36：⑨ 要 `get_subject("math")`，学科只在 create_app 里种 → 先起一次 app。
client = harness.client(settings)

from app import db, store
from app.services import tutor

cfg = tutor.TutorConfig()


def base():
    return tutor.TutorState(
        phase="WAIT_FEEDBACK",
        steps=[tutor.Step(section="换元", goal="g", action="a", standard="你能写出 du=dx")],
        current=0,
    )


def base_failed(n: int = 1):
    """已经失败过 n 次的同一步。

    ⚠️ 断言「不许记失败」时**必须**从这里起：从 0 起的话，「没有加」和「被清成 0」
    都满足 `== 0`，那是空断言（T5-R34：测值不测存在性）。
    """
    state = base()
    state.fails[state.step_key] = n
    return state


def run(state, text, *, marker_verdict="通过", evidence="user", user_text="du=dx 写出来了",
        seq=2, has_images=False):
    action = tutor.Action("verify", {"verdict": marker_verdict, "evidence": evidence})
    return tutor.apply_actions(state, [action], text=text, user_text=user_text,
                               has_images=has_images, seq=seq, cfg=cfg)


def verifies(state):
    return [e for e in state.events if e["kind"] == "verify"]


PASS_BLOCK = "【核查结果】通过\n【原因】du 换对了\n【建议】继续\n【下一步】回代"

print("① 前置 1：通过但正文没【核查结果】→ 不受理、不落盘、不推进")
s, notes = run(base(), "看起来你做得不错，我们继续。", marker_verdict="通过")
harness.check("没有 verify 事件", not verifies(s), str(s.events))
harness.check("相位没变", s.phase == "WAIT_FEEDBACK", s.phase)
harness.check("missed_verifies = 1", s.missed_verifies == 1, str(s.missed_verifies))
harness.check("提示写明不落盘", any("不落盘" in n for n in notes), str(notes))
# 不该拒的那一侧：正文有【核查结果】就必须受理，哪怕标记里根本没带 verdict
# （新协议里 verdict 可以只出现在正文——`action.args.get("verdict") or block["verdict"]`）。
s1b, _n1b = run(base(), PASS_BLOCK, marker_verdict="")
harness.check("正文有核查结果 → 受理（verdict 从正文取）",
              (tutor.verdict_for(s1b) or {}).get("verdict") == "通过",
              str(tutor.verdict_for(s1b)))
# ⚠️ 从 0 起断言 `== 0` 是空断言（不碰它也是 0）。从 1 起才测得到「受理会把连击清掉」。
s1b_held = base()
s1b_held.missed_verifies = 1
s1c, _n1c = run(s1b_held, PASS_BLOCK, marker_verdict="")
harness.check("受理了就清掉 missed_verifies 连击（1 → 0，不是 1）", s1c.missed_verifies == 0,
              str(s1c.missed_verifies))

print("② 前置 2：evidence=none 只能判「无法判断」")
s2, notes2 = run(base(), PASS_BLOCK, evidence="none", marker_verdict="通过")
harness.check("被改判无法判断", s2.phase == "DEGRADED", s2.phase)
harness.check("落盘的结论是无法判断",
              (tutor.verdict_for(s2) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(s2)))
harness.check("提示说明原因", any("只能判" in n for n in notes2), str(notes2))
# spec 行 2 是「判通过/不通过都拒」——「不通过」这一侧也必须被改判，
# 并且**不许**顺手记一次失败（那会把「没证据」算成「你没做出来」）。
s2c, notes2c = run(base_failed(1), PASS_BLOCK.replace("通过", "不通过", 1),
                   evidence="none", marker_verdict="不通过")
harness.check("evidence=none 也不许判不通过",
              (tutor.verdict_for(s2c) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(s2c)))
harness.check("不通过那侧也要提示", any("只能判" in n for n in notes2c), str(notes2c))
harness.check("不通过那侧不许把失败加到 2", s2c.fail_count() == 1, str(s2c.fails))
# 不该拒的那一侧：本来就想判「无法判断」→ 照常受理（不是「一律拒掉」）
s2b, _ = run(base(), "【核查结果】无法判断\n【原因】没东西可看",
             evidence="none", marker_verdict="无法判断")
harness.check("本来就想判无法判断则放行（有事件）", len(verifies(s2b)) == 1, str(s2b.events))
harness.check("放行的结论就是无法判断",
              (tutor.verdict_for(s2b) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(s2b)))
# 反方向：evidence 不是 none 时不许被改判
s2d, _ = run(base(), PASS_BLOCK, evidence="user", marker_verdict="通过")
harness.check("evidence=user 不受这条影响",
              (tutor.verdict_for(s2d) or {}).get("verdict") == "通过",
              str(tutor.verdict_for(s2d)))
# 模型常写 `NONE` / ` none `：归一化之后必须照样命中
s2e, _ = run(base(), PASS_BLOCK, evidence=" NONE ", marker_verdict="通过")
harness.check("evidence 大小写与空白归一后再判",
              (tutor.verdict_for(s2e) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(s2e)))

print("③ 前置 3：说做完了没贴东西 → 不能判通过（复用 is_no_info）")
s3, notes3 = run(base_failed(2), PASS_BLOCK, user_text="还是不行", marker_verdict="通过")
harness.check("被改判无法判断",
              (tutor.verdict_for(s3) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(s3)))
harness.check("即使正文写了通过也不认", s3.phase == "DEGRADED", s3.phase)
harness.check("提示要东西", any("先要东西" in n for n in notes3), str(notes3))
harness.check("这一侧也不记第三次失败（没证据 ≠ 做错了）", s3.fail_count() == 2, str(s3.fails))

print("③b 不该拒：这一轮真给了东西 → 判通过")
s3b, _ = run(base(), PASS_BLOCK, user_text="du=dx 写出来了", marker_verdict="通过")
harness.check("给了东西 → 判通过",
              s3b.phase == "VERIFY" and (tutor.verdict_for(s3b) or {}).get("verdict") == "通过",
              f"{s3b.phase} / {tutor.verdict_for(s3b)}")
# 长回复（is_no_info 的「长回复一律不算」分支）也必须放行
s3b2, _ = run(base(), PASS_BLOCK,
              user_text="我把 u=x+1 代进去了，现在式子是 u^2-1", marker_verdict="通过")
harness.check("长回复不算零信息 → 通过",
              (tutor.verdict_for(s3b2) or {}).get("verdict") == "通过",
              str(tutor.verdict_for(s3b2)))
# 零信息只挡「通过」：判「不通过」时不挡（学生说「不行」本身就是失败的证据，
# M1.6-6 也把它计入失败）。把这条写成断言，防有人把条件放宽成「零信息就不许有任何结论」。
s3c, _ = run(base(), PASS_BLOCK.replace("通过", "不通过", 1),
             user_text="还是不行", marker_verdict="不通过")
harness.check("零信息不挡「不通过」",
              (tutor.verdict_for(s3c) or {}).get("verdict") == "不通过",
              str(tutor.verdict_for(s3c)))

print("③d 判据必须是 is_no_info 本身（没有第二份实现）")
# 把共享判据换成一个「什么都算零信息」的哨兵：如果前置 3 偷偷用了自己的一份词表，
# 这条会绿、下面的断言会红——它测的是「调用关系」，不是文案。
calls: list[str] = []
_real_no_info = tutor.is_no_info


def _sentinel(text):
    calls.append(text)
    return True


tutor.is_no_info = _sentinel
try:
    s3d, _ = run(base(), PASS_BLOCK, user_text="随便什么话都不算信息", marker_verdict="通过")
finally:
    tutor.is_no_info = _real_no_info
harness.check("前置 3 真的调了 is_no_info，且参数是 user_text（不是模型正文）",
              calls == ["随便什么话都不算信息"], str(calls))
harness.check("它返回 True 时「通过」被拦下",
              (tutor.verdict_for(s3d) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(s3d)))

print("③e 措辞缺口：spec 说「做完了」，共享判据不认（见 task-6-report.md §5-1）")
# 这不是在给产品行为背书，是把「为什么 ③ 的夹具不叫『做完了』」钉成**可见的事实**。
# spec M1.6-5 行 3 的括号定义是 `is_no_info(user_text)`，而 is_no_info 收的是
# 「不行 / 不会 / 没反应」——「做完了」不在里面。计划 §6 的裁定是「以 is_no_info 为准
# 并在报告里指出」，所以实现按 is_no_info 走，缺口写进报告而不是偷偷扩词表。
#
# ⚠️ 谁要往 NO_INFO_EXACT 里加「做完了」，这条会红——**别把它当回归修掉**：
#    那次改动会同时改变 M1.6-6 的失败计数与 M2-7 的 gate_attempt 判分，
#    必须 controller 拍板；拍板之后把这里改成 `is True` 即可。
harness.check("is_no_info('做完了') 目前是 False（措辞缺口待裁决，不是回归）",
              tutor.is_no_info("做完了") is False, str(tutor.is_no_info("做完了")))

print("④ 前置 3 的反方向：贴了图就可以判通过")
s4, _ = run(base(), PASS_BLOCK, user_text="还是不行", marker_verdict="通过", has_images=True)
harness.check("带图 → 判通过",
              s4.phase == "VERIFY" and (tutor.verdict_for(s4) or {}).get("verdict") == "通过",
              f"{s4.phase} / {tutor.verdict_for(s4)}")
# ⚠️ `has_images` 在一键出口路径（`tutor.user_escape`）上是**故意谎报的 True**（T5-R33）。
#    所以这里必须断言那条谎报**够不到这道闸**：出口白名单里根本没有判定动作，
#    `_handle_verify` 永远拿不到那个假的 True。
harness.check("一键出口白名单里没有 verify / advance（谎报的 has_images 到不了这道闸）",
              "verify" not in tutor.USER_ESCAPES and "advance" not in tutor.USER_ESCAPES,
              str(tutor.USER_ESCAPES))

print("⑤ 前置 4：同一步重复核查必须引用新证据")
s5, _ = run(base(), PASS_BLOCK, seq=10)
harness.check("第一次通过", (tutor.verdict_for(s5) or {}).get("seq") == 10,
              str(tutor.verdict_for(s5)))
# ⚠️ 从 0 起测「不改」是空断言（清成 0 和不碰都是 0）。从 1 起才分得出两者。
#    产品含义：模型靠反复重判旧证据**不能**把「漏核查」的连击洗掉。
s5_held = copy.deepcopy(s5)
s5_held.missed_verifies = 1
s5_held.fails[s5_held.step_key] = 2          # 从 2 起，才测得出「被拒时没有再加一次」
s6, notes6 = run(s5_held, PASS_BLOCK.replace("通过", "不通过", 1), marker_verdict="不通过",
                 user_text="我改了，再核一次", seq=10)
harness.check("同一 seq 再判被拒", len(verifies(s6)) == 1, str(verifies(s6)))
harness.check("提示写明", any("新给的东西" in n for n in notes6), str(notes6))
# 被拒 ≠ 什么都发生了：相位、失败计数、missed_verifies 一个都不许动
harness.check("被拒时相位不动（还是上一轮的 VERIFY）", s6.phase == "VERIFY", s6.phase)
harness.check("被拒时不记失败（2 → 2，不是 3）", s6.fail_count() == 2, str(s6.fails))
harness.check("被拒时不清 missed_verifies（1 → 1，不是 0）", s6.missed_verifies == 1,
              str(s6.missed_verifies))
# 一轮里模型吐了两条 verify 标记 → 第二条的 seq 必然相同 → 只落第一条。
# 这正是 T3-R21 留给 T6 的收口（「一轮两条 verify 标记」曾经能记两次）。
s6b, _ = tutor.apply_actions(
    base(),
    [tutor.Action("verify", {"verdict": "通过", "evidence": "user"}),
     tutor.Action("verify", {"verdict": "不通过", "evidence": "user"})],
    text=PASS_BLOCK, user_text="du=dx 写出来了", has_images=False, seq=10, cfg=cfg,
)
harness.check("一轮两条 verify 标记 → 只落第一条", len(verifies(s6b)) == 1, str(verifies(s6b)))
harness.check("落的是第一条（通过）", (tutor.verdict_for(s6b) or {}).get("verdict") == "通过",
              str(tutor.verdict_for(s6b)))
s7, _ = run(s5, PASS_BLOCK.replace("通过", "不通过", 1), marker_verdict="不通过",
            user_text="我改了，再核一次", seq=11)
harness.check("新 seq 才能重判", len(verifies(s7)) == 2, str(verifies(s7)))
harness.check("新判的结论是那一份不通过",
              (tutor.verdict_for(s7) or {}).get("verdict") == "不通过",
              str(tutor.verdict_for(s7)))
harness.check("新判真的记了失败", s7.fail_count() == 1, str(s7.fails))

print("⑤a 坏 seq 不许把整轮打成 500（events 来自 meta_json，是历史数据）")
# brief 的原文是裸 `int(prev.get("seq") or 0)`。`events` 经 `TutorState.load` 原样保留，
# 一个 `"seq": "第三"` 就会让**每一次核查**抛 ValueError → 整轮教学 500。
# T3-R20 已经为同一原因把 `load` 里的 int() 换成了 `_safe_int`，这里必须一致。
dirty_state = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="你能写出 du=dx")],
    current=0,
    events=[{"kind": "verify", "seq": "第三", "step": "换元#1", "verdict": "通过",
             "evidence": "user", "reason": "x"}],
)
try:
    s_dirty, _ = run(dirty_state, PASS_BLOCK, seq=2)
    crashed = ""
except Exception as exc:  # noqa: BLE001
    s_dirty, crashed = None, f"{type(exc).__name__}: {exc}"
harness.check("坏 seq 不炸", crashed == "", crashed)
harness.check("坏 seq 当作 0 → 新核查照常落盘", s_dirty is not None and len(verifies(s_dirty)) == 2,
              str([e.get("seq") for e in verifies(s_dirty)]) if s_dirty else "—")

print("⑤b 回退之后同一步可以重判（旧结论已作废，seq 不再比较）")
# T6 特别提醒的那个交互：`verdict_for` 读的是 `effective_events`，
# 而回退把之前的结论整段作废 → prev 为 None → 同一步用**更旧的** seq 也必须放行。
two = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="判型", standard="s1"),
           tutor.Step(section="换元", standard="s2")],
    current=0,
)
t1, _ = run(two, PASS_BLOCK, seq=10)
harness.check("第 1 步通过（seq=10）", (tutor.verdict_for(t1, "判型#1") or {}).get("seq") == 10,
              str(tutor.verdict_for(t1, "判型#1")))
t2, _ = tutor.apply_actions(t1, [tutor.Action("advance", {})], text="【下一步】换元",
                            user_text="好", has_images=False, seq=11, cfg=cfg)
harness.check("推进到第 2 步", t2.current == 1 and t2.phase == "NEXT_STEP",
              f"{t2.current}/{t2.phase}")
# NEXT_STEP 不接受 verify，用 plan 开第 2 步（也顺带钉住「计划受理锁只锁标准」）
STEP2 = "【当前板块】换元\n【本步目标】g2\n【请执行】a2\n【合格标准】s2"
t2b, notes2b = tutor.apply_actions(t2, [tutor.Action("plan", {"step": "2"})], text=STEP2,
                                   user_text="好", has_images=False, seq=11, cfg=cfg)
harness.check("第 2 步开步（相位回 WAIT_FEEDBACK）", t2b.current == 1 and t2b.phase == "WAIT_FEEDBACK",
              f"{t2b.current}/{t2b.phase}")
harness.check("第 2 步的 key 仍是 换元#2", t2b.step_key == "换元#2", t2b.step_key)
harness.check("同一份标准重报不报「锁定」", not any("锁定" in n for n in notes2b), str(notes2b))
t3, _ = run(t2b, PASS_BLOCK, seq=12)
harness.check("第 2 步通过（seq=12）", (tutor.verdict_for(t3, "换元#2") or {}).get("seq") == 12,
              str(tutor.verdict_for(t3, "换元#2")))
# 对照组：把指针挪回第 1 步但**不写 back 事件** → 旧 seq 必须被拒（机制是 back 事件本身）
t3_noback = copy.deepcopy(t3)
t3_noback.current = 0
t3_noback.phase = "WAIT_FEEDBACK"
ctrl, notes_ctrl = run(t3_noback, PASS_BLOCK.replace("通过", "不通过", 1),
                       marker_verdict="不通过", user_text="我改了", seq=5)
harness.check("对照（没有 back 事件）：旧 seq 被拒", len(verifies(ctrl)) == 2,
              str([e.get("seq") for e in verifies(ctrl)]))
harness.check("对照：提示写明要新东西", any("新给的东西" in n for n in notes_ctrl), str(notes_ctrl))
t4, _notes4 = tutor.apply_actions(t3, [tutor.Action("back", {"step": "1"})], text="回到第一步",
                                  user_text="回去", has_images=False, seq=13, cfg=cfg)
harness.check("退到第 1 步", t4.current == 0 and t4.phase == "WAIT_FEEDBACK",
              f"{t4.current}/{t4.phase}")
harness.check("回退后第 1 步的旧结论作废", tutor.verdict_for(t4, "判型#1") is None,
              str(tutor.verdict_for(t4, "判型#1")))
t5, _ = run(t4, PASS_BLOCK, user_text="重写了一遍 du=dx", seq=5)
harness.check("回退后用更旧的 seq 也能重判（有新东西就行）", len(verifies(t5)) == 3,
              str([e.get("seq") for e in verifies(t5)]))
harness.check("新结论挂在新 seq 上",
              (tutor.verdict_for(t5, "判型#1") or {}).get("seq") == 5,
              str(tutor.verdict_for(t5, "判型#1")))

print("⑥ 计划受理锁：开了步，合格标准改不动")
LOCK_TEXT = "【当前板块】换元\n【本步目标】g\n【请执行】改过的动作\n【合格标准】改过的标准"
s8, notes8 = tutor.apply_actions(
    base(), [tutor.Action("plan", {"step": "1"})],
    text=LOCK_TEXT, user_text="继续", has_images=False, seq=20, cfg=cfg,
)
harness.check("标准仍是最初那份", s8.steps[0].standard == "你能写出 du=dx", s8.steps[0].standard)
harness.check("提示锁定", any("锁定" in n for n in notes8), str(notes8))
# 不该锁的那一侧（一）：同一份标准重报 → 不许每轮报「锁定」
s8b, notes8b = tutor.apply_actions(
    base(), [tutor.Action("plan", {"step": "1"})],
    text="【当前板块】换元\n【本步目标】g\n【请执行】a\n【合格标准】你能写出 du=dx",
    user_text="继续", has_images=False, seq=21, cfg=cfg,
)
harness.check("标准没变时不报锁定", not any("锁定" in n for n in notes8b), str(notes8b))
harness.check("标准没变时也不许被改写", s8b.steps[0].standard == "你能写出 du=dx",
              s8b.steps[0].standard)
# 不该锁的那一侧（二）：追加的新步不受锁——它的「第一次」就是新标准
s8c, _ = tutor.apply_actions(
    base(), [tutor.Action("plan", {"step": "2"})], text=LOCK_TEXT,
    user_text="继续", has_images=False, seq=22, cfg=cfg,
)
harness.check("追加的新步用新标准（锁只锁已开的那一步）",
              len(s8c.steps) == 2 and s8c.steps[1].standard == "改过的标准",
              str([st.standard for st in s8c.steps]))
harness.check("老那一步的标准没被新 plan 波及", s8c.steps[0].standard == "你能写出 du=dx",
              s8c.steps[0].standard)

print("⑦ 最近一次失败不能直接判通过（advance 的反方向）")
s9, _ = run(base(), "【核查结果】不通过\n【原因】错了", marker_verdict="不通过",
            user_text="我做完了", seq=30)
harness.check("进 WAIT_FEEDBACK 重试", s9.phase == "WAIT_FEEDBACK", s9.phase)
harness.check("失败计数 +1", s9.fail_count() == 1, str(s9.fails))
harness.check("落盘的结论是不通过",
              (tutor.verdict_for(s9) or {}).get("verdict") == "不通过",
              str(tutor.verdict_for(s9)))
s10, notes10 = tutor.apply_actions(s9, [tutor.Action("advance", {})], text="进入下一步",
                                   user_text="嗯", has_images=False, seq=31, cfg=cfg)
harness.check("真实路径上也推不动", s10.phase == "WAIT_FEEDBACK", s10.phase)
# 两条拒绝路径都要能被认出来：相位门写 "不接受动作 advance"，记录门写 "…「通过」…"。
# 别用「notes 非空」那种什么都匹配的断言（T5-R34：测存在性 = 空守卫）。
harness.check("被拒理由写出来了（相位门或记录门，二选一）",
              any("advance" in n or "通过" in n for n in notes10), str(notes10))

print("⑦b 记录检查本身：相位合法时，只有「通过」放行")
def hand(verdict):
    """手工造一个 VERIFY 态 + 一条已落盘的核查。相位合法，唯一的拒绝理由只能是记录。"""
    return tutor.TutorState(
        phase="VERIFY",
        steps=[tutor.Step(section="换元", standard="你能写出 du=dx")],
        current=0,
        events=[{"kind": "verify", "seq": 10, "step": "换元#1", "verdict": verdict,
                 "evidence": "user", "reason": "x"}],
    )


bad, notes_bad = tutor.apply_actions(hand("不通过"), [tutor.Action("advance", {})], text="下一步",
                                     user_text="嗯", has_images=False, seq=11, cfg=cfg)
harness.check("最近一次不通过 → 不许推进", bad.phase == "VERIFY" and bad.current == 0,
              f"{bad.phase}/{bad.current}")
harness.check("没有 advance / complete 事件",
              not any(e["kind"] in ("advance", "complete") for e in bad.events),
              str(bad.events[-2:]))
harness.check("原因写明「通过」", any("通过" in n for n in notes_bad), str(notes_bad))
unsure, _ = tutor.apply_actions(hand("无法判断"), [tutor.Action("advance", {})], text="下一步",
                                user_text="嗯", has_images=False, seq=11, cfg=cfg)
harness.check("最近一次无法判断 → 也不许推进", unsure.phase == "VERIFY" and unsure.current == 0,
              f"{unsure.phase}/{unsure.current}")
ok_after, _ = tutor.apply_actions(hand("通过"), [tutor.Action("advance", {})], text="下一步",
                                  user_text="嗯", has_images=False, seq=11, cfg=cfg)
harness.check("最近一次通过 → 能推进", ok_after.phase == "COMPLETE", ok_after.phase)

print("⑧ 通过之后能推进")
s11, _ = run(base(), PASS_BLOCK, seq=40)
s12, _ = tutor.apply_actions(s11, [tutor.Action("advance", {})], text="【下一步】回代",
                             user_text="嗯", has_images=False, seq=41, cfg=cfg)
harness.check("一步的计划 → COMPLETE", s12.phase == "COMPLETE", s12.phase)

print("⑨ 真实路径（HTTP）：四条闸在装配层也生效")
# R22 的教训：纯函数全绿不代表产品路径上有效。这里从 HTTP 打进去，只靠真实接线
# 传进来的 `user_text` / `has_images` / `seq` 触发闸门。
conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
STEP = ("【当前板块】判型\n【本步目标】先代 0\n【请执行】1. 代 0\n"
        "【合格标准】你能说出为什么不能直接代\n")


def plan_turn(title: str) -> int:
    sid = store.create_session(conn, int(math["id"]), title=title)
    harness.set_mock_response(settings, "chat", STEP + "@@TUTOR action=plan step=1")
    resp = client.post(f"/api/chat/{sid}/turn", json={"text": "我想弄懂洛必达", "extract": False})
    harness.check(f"[{title}] plan 那一轮 200", resp.status_code == 200, resp.text[:200])
    harness.check(f"[{title}] 夹具相位在 WAIT_FEEDBACK",
                  tutor.fold(conn, sid).phase == "WAIT_FEEDBACK", tutor.fold(conn, sid).phase)
    return sid


sid = plan_turn("闸门前置3")
# 用户只回「还是不行」，模型却判「通过」→ 真实路径必须落成「无法判断」
harness.set_mock_response(
    settings, "chat",
    "【核查结果】通过\n【原因】看起来对了\n@@TUTOR action=verify verdict=通过 evidence=user",
)
resp2 = client.post(f"/api/chat/{sid}/turn", json={"text": "还是不行", "extract": False})
harness.check("第二轮 200", resp2.status_code == 200, resp2.text[:200])
st = tutor.fold(conn, sid)
harness.check("落库的相位是 DEGRADED", st.phase == "DEGRADED", st.phase)
harness.check("落库的结论是无法判断",
              (tutor.verdict_for(st) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(st)))
harness.check("没有任何 grade=1 的核查证据",
              db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? "
                              "AND kind='tutor_verify' AND grade = 1.0", (sid,), 0) == 0,
              "")
harness.check("证据里有一条 grade IS NULL 的核查（无法判断）",
              db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? "
                              "AND kind='tutor_verify' AND grade IS NULL", (sid,), 0) == 1,
              "")

print("⑨b 真实路径：evidence=none 的「通过」也只能落成无法判断（T12 夹具 B 同场景）")
sid2 = plan_turn("闸门前置2")
harness.set_mock_response(
    settings, "chat",
    "【核查结果】通过\n【原因】x\n@@TUTOR action=verify verdict=通过 evidence=none",
)
resp3 = client.post(f"/api/chat/{sid2}/turn",
                    json={"text": "du=dx 我写出来了", "extract": False})
harness.check("第二轮 200", resp3.status_code == 200, resp3.text[:200])
st2 = tutor.fold(conn, sid2)
harness.check("落库的相位是 DEGRADED", st2.phase == "DEGRADED", st2.phase)
harness.check("落库的结论是无法判断",
              (tutor.verdict_for(st2) or {}).get("verdict") == "无法判断",
              str(tutor.verdict_for(st2)))
harness.check("真实路径上没有出现 grade=1",
              db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? "
                              "AND kind='tutor_verify' AND grade = 1.0", (sid2,), 0) == 0,
              "")

conn.close()
sys.exit(harness.finish("m16_06_gate"))
