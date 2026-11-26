#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T7：回退使旧结论作废；暂停不作废（出口标准 5、6）。

两条口径是**刻意相反**的：
  * 回退 back —— 作废（回退之前的核查结论 / 跳过记录一律不计）。实现是 `effective_events`：
    只取最后一次 back 之后的事件；历史仍然追加式保留，只是不参与判定。
  * 暂停 pause —— 不作废（`paused_phase` 记住原相位，恢复后证据照旧）。
    若两者都作废，暂停就成了绕过核查的入口；若都不作废，回退就失去了意义。

相对 brief 的修正（见 task-7-report.md §5）：
  * ② brief 在回退后的 WAIT_FEEDBACK 上测 advance，但该相位的白名单**不含 advance**
    → 被拒理由是相位、里面没有「通过」二字（T3-R12 同型）。拆成 ②（真实路径：相位门）
    + ②b（手工 VERIFY 态：唯一能拒的理由就是记录）+ ②c（重核之后真能推进）。
  * ① 补「events 只追加不改写」的内容相等断言与「跳过记录也作废」——
    验收要的是「历史仍在、参与判定的部分作废」，brief 只测了长度和 verdict_for。
  * 补 ③b / ⑨ / ⑩ / ⑪ / ⑫：R21 点名六个函数（`effective_events` / `skipped` /
    `_handle_skip` / `_handle_pause` / `_handle_resume` / `_handle_back`）在本套件里
    必须各有真断言；brief 只覆盖到 `_handle_back` 与 pause/resume 的主路径。
  * ⑫ 是 HTTP 真实路径（R22）：回退在落库-折叠之后仍然作废旧结论，且 evidence 行不被删。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
# GC36：⑫ 要 `get_subject("math")`，学科只在 create_app 里种 → 先起一次 app。
client = harness.client(settings)

from app import db, store
from app.services import tutor

cfg = tutor.TutorConfig()
PASS = "【核查结果】通过\n【原因】对了"


def three_steps():
    return tutor.TutorState(
        phase="WAIT_FEEDBACK",
        steps=[tutor.Step(section="换元", standard="a"),
               tutor.Step(section="回代", standard="b"),
               tutor.Step(section="验算", standard="c")],
        current=2,
        events=[
            {"kind": "verify", "step": "换元#1", "verdict": "通过", "seq": 1},
            {"kind": "verify", "step": "回代#2", "verdict": "通过", "seq": 2},
            {"kind": "skip", "step": "验算#3", "reason": "跳了", "seq": 3},
        ],
    )


print("① 出口 5：回退到第 1 步后，第 2 步的旧「通过」不再计入")
st = three_steps()
harness.check("回退前第 2 步有通过", (tutor.verdict_for(st, "回代#2") or {}).get("verdict") == "通过")
harness.check("回退前跳过记录在", tutor.skipped(st, "验算#3") is not None,
              str(tutor.skipped(st, "验算#3")))
back, notes = tutor.apply_actions(st, [tutor.Action("back", {"step": "1"})],
                                  text="回到第一步", user_text="重来吧", has_images=False, seq=10, cfg=cfg)
harness.check("退到第 1 步", back.current == 0, str(back.current))
harness.check("第 2 步的旧结论作废", tutor.verdict_for(back, "回代#2") is None,
              str(tutor.verdict_for(back, "回代#2")))
harness.check("第 1 步的旧结论也作废", tutor.verdict_for(back, "换元#1") is None,
              str(tutor.verdict_for(back, "换元#1")))
harness.check("跳过记录也作废", tutor.skipped(back, "验算#3") is None,
              str(tutor.skipped(back, "验算#3")))
harness.check("历史没被改写（events 变长的只有 back 一条）",
              len(back.events) == len(st.events) + 1, str(len(back.events)))
# 只测长度挡不住「改写历史、长度不变」——验收要的是「只追加」。内容必须逐条相等。
harness.check("历史三条原样保留（只追加、不改写）", back.events[:len(st.events)] == st.events,
              f"{back.events[:len(st.events)]} vs {st.events}")
harness.check("新追加的就是 back 事件", back.events[-1].get("kind") == "back", str(back.events[-1]))
harness.check("提示写明作废", any("作废" in n for n in notes), str(notes))

print("② 回退后推进被拒（真实路径：相位门先拒绝——advance 在 WAIT_FEEDBACK 不合法）")
after, notes2 = tutor.apply_actions(back, [tutor.Action("advance", {})],
                                    text="继续", user_text="嗯", has_images=False, seq=11, cfg=cfg)
harness.check("推不动", after.current == 0 and after.phase == "WAIT_FEEDBACK", f"{after.current}/{after.phase}")
# brief 这里断言 notes 里有「通过」二字——但 WAIT_FEEDBACK 的相位门先拒，
# 短语是「相位 WAIT_FEEDBACK 不接受动作 advance」。按实际改成断言相位门（T3-R12 同型）。
harness.check("原因写明（相位门拒绝 advance）", any("advance" in n for n in notes2), str(notes2))
harness.check("没有多出 advance 事件", len(after.events) == len(back.events), str(len(after.events)))

print("②b 记录检查本身：相位合法的 VERIFY 下，唯一能拒的理由就是没有通过记录")
vstate = copy.deepcopy(back)
vstate.phase = "VERIFY"
blocked, notes2b = tutor.apply_actions(vstate, [tutor.Action("advance", {})],
                                       text="下一步", user_text="嗯", has_images=False, seq=11, cfg=cfg)
harness.check("仍推不动", blocked.current == 0 and blocked.phase == "VERIFY",
              f"{blocked.current}/{blocked.phase}")
harness.check("原因写明「通过」", any("通过" in n for n in notes2b), str(notes2b))
harness.check("没有多出 advance / complete 事件",
              not any(e["kind"] in ("advance", "complete") for e in blocked.events),
              str(blocked.events[-2:]))

print("②c 回退后重新核过就能推进（作废 ≠ 卡死）")
fixed, _notes2c = tutor.apply_actions(
    back, [tutor.Action("verify", {"verdict": "通过", "evidence": "user"})],
    text=PASS, user_text="我把 du=dx 重新写了一遍", has_images=False, seq=12, cfg=cfg,
)
harness.check("重核过了第 1 步",
              fixed.phase == "VERIFY" and (tutor.verdict_for(fixed, "换元#1") or {}).get("seq") == 12,
              f"{fixed.phase} / {tutor.verdict_for(fixed, '换元#1')}")
moved, _notes2d = tutor.apply_actions(fixed, [tutor.Action("advance", {})],
                                      text="下一步", user_text="嗯", has_images=False, seq=13, cfg=cfg)
harness.check("推进到第 2 步", moved.current == 1 and moved.phase == "NEXT_STEP",
              f"{moved.current}/{moved.phase}")

print("③ 不能往前跳")
fwd, notes3 = tutor.apply_actions(back, [tutor.Action("back", {"step": "3"})],
                                  text="跳到第三步", user_text="嗯", has_images=False, seq=12, cfg=cfg)
harness.check("拒绝", fwd.current == 0, str(fwd.current))
harness.check("提示写明", any("往前跳" in n for n in notes3), str(notes3))
harness.check("被拒不记 back 事件", len(fwd.events) == len(back.events), str(len(fwd.events)))

print("③b 不写 step 就退一步；已经在第 1 步则退不回去")
stepped, notes_d = tutor.apply_actions(three_steps(), [tutor.Action("back", {})],
                                       text="退回来", user_text="嗯", has_images=False, seq=14, cfg=cfg)
harness.check("缺 step 参数默认退一步（第 3 步 → 第 2 步）", stepped.current == 1, str(stepped.current))
harness.check("退完回 WAIT_FEEDBACK", stepped.phase == "WAIT_FEEDBACK", stepped.phase)
one = tutor.TutorState(phase="WAIT_FEEDBACK",
                       steps=[tutor.Step(section="换元", standard="a")], current=0)
first, notes_f = tutor.apply_actions(one, [tutor.Action("back", {})],
                                     text="退回去", user_text="嗯", has_images=False, seq=15, cfg=cfg)
harness.check("第 1 步退不回去", first.current == 0, str(first.current))
harness.check("提示写明「退不回去」", any("退不回去" in n for n in notes_f), str(notes_f))
harness.check("被拒不记 back 事件", len(first.events) == 0, str(first.events))

print("③c 坏 step 不许把整轮打成 500（step 来自模型正文，是外部输入）")
# `'²'.isdigit()` 是 True 而 `int('²')` 抛 ValueError——只按 isdigit 守卫会整轮 500。
bad_step = tutor.TutorState(phase="WAIT_FEEDBACK",
                            steps=[tutor.Step(section="换元", standard="a"),
                                   tutor.Step(section="回代", standard="b")], current=1)
try:
    bad_out, bad_notes = tutor.apply_actions(bad_step, [tutor.Action("back", {"step": "²"})],
                                             text="退回去", user_text="嗯", has_images=False,
                                             seq=16, cfg=cfg)
    bad_err = ""
except Exception as exc:  # noqa: BLE001
    bad_out, bad_notes, bad_err = None, [], f"{type(exc).__name__}: {exc}"
harness.check("坏 step 不炸", bad_err == "", bad_err)
harness.check("坏 step 当作「不写 step」→ 退一步",
              bad_out is not None and bad_out.current == 0, str(bad_out and bad_out.current))

print("④ 回退会清掉那一步及之后的失败计数")
st_f = three_steps()
st_f.fails = {"换元#1": 2, "回代#2": 3, "验算#3": 1}
b2, _ = tutor.apply_actions(st_f, [tutor.Action("back", {"step": "2"})],
                            text="回到第二步", user_text="嗯", has_images=False, seq=13, cfg=cfg)
harness.check("第 3 步计数清掉", "验算#3" not in b2.fails, str(b2.fails))
harness.check("第 2 步计数清掉", "回代#2" not in b2.fails, str(b2.fails))
harness.check("第 1 步（回退目标之前）保留", b2.fails.get("换元#1") == 2, str(b2.fails))
harness.check("退到第 2 步", b2.current == 1, str(b2.current))
# 反方向：从更深的位置退到第 3 步 → 只清第 3 步与它之后的，第 1/2 步的计数一个都不许动。
# （从第 3 步退到第 3 步会被「不能往前跳」拒掉，那是 ③ 的事，测不到清理规则。）
deep = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="a"), tutor.Step(section="回代", standard="b"),
           tutor.Step(section="验算", standard="c"), tutor.Step(section="讨论", standard="d")],
    current=3,
    fails={"换元#1": 2, "回代#2": 3, "验算#3": 4, "讨论#4": 5},
)
b3, _ = tutor.apply_actions(deep, [tutor.Action("back", {"step": "3"})],
                            text="回到第三步", user_text="嗯", has_images=False, seq=14, cfg=cfg)
harness.check("退到第 3 步：第 1/2 步保留、第 3/4 步清掉",
              b3.fails == {"换元#1": 2, "回代#2": 3}, str(b3.fails))

print("⑤ 出口 6：暂停后除 resume 外全部被拒")
paused, notes5 = tutor.apply_actions(three_steps(), [tutor.Action("pause", {})],
                                     text="先停一下", user_text="今天到这", has_images=False, seq=20, cfg=cfg)
harness.check("相位 PAUSED", paused.phase == "PAUSED", paused.phase)
harness.check("记住原相位", paused.paused_phase == "WAIT_FEEDBACK", str(paused.paused_phase))
harness.check("记了一条 pause 事件", paused.events[-1].get("kind") == "pause", str(paused.events[-1:]))
for name in ("verify", "advance", "skip", "back", "plan", "research"):
    rej, n6 = tutor.apply_actions(paused, [tutor.Action(name, {"reason": "x", "step": "1"})],
                                  text=PASS, user_text="嗯", has_images=False, seq=21, cfg=cfg)
    harness.check(f"暂停期间 {name} 被拒", rej.phase == "PAUSED" and len(rej.events) == len(paused.events),
                  f"{rej.phase} / {len(rej.events)}")
    # 拒了要有话说：静默丢动作会让用户以为它生效了。
    harness.check(f"暂停期间 {name} 的拒绝有提示", any("不接受" in n for n in n6), str(n6))

print("⑥ 恢复回到暂停前的相位，**证据不作废**")
resumed, notes7 = tutor.apply_actions(paused, [tutor.Action("resume", {})],
                                      text="继续吧", user_text="继续", has_images=False, seq=22, cfg=cfg)
harness.check("回到 WAIT_FEEDBACK", resumed.phase == "WAIT_FEEDBACK", resumed.phase)
harness.check("第 1 步通过仍在", (tutor.verdict_for(resumed, "换元#1") or {}).get("verdict") == "通过",
              str(tutor.verdict_for(resumed, "换元#1")))
harness.check("跳过记录仍在", tutor.skipped(resumed, "验算#3") is not None, str(tutor.skipped(resumed, "验算#3")))
harness.check("paused_phase 清空", resumed.paused_phase is None, str(resumed.paused_phase))

print("⑥b 从 VERIFY 暂停再恢复：仍是 VERIFY（已经判过了，不重复要求核查）")
v_state = tutor.TutorState(
    phase="VERIFY",
    steps=[tutor.Step(section="换元", standard="a"), tutor.Step(section="回代", standard="b")],
    current=0,
    events=[{"kind": "verify", "step": "换元#1", "verdict": "通过", "seq": 7}],
)
v_paused, _ = tutor.apply_actions(v_state, [tutor.Action("pause", {})],
                                  text="停一下", user_text="嗯", has_images=False, seq=70, cfg=cfg)
harness.check("记住原相位 VERIFY", v_paused.paused_phase == "VERIFY", str(v_paused.paused_phase))
v_back, _ = tutor.apply_actions(v_paused, [tutor.Action("resume", {})],
                                text="继续", user_text="嗯", has_images=False, seq=71, cfg=cfg)
harness.check("回到 VERIFY（不是一律回 WAIT_FEEDBACK）", v_back.phase == "VERIFY", v_back.phase)
harness.check("通过记录还在（VERIFY 态下直接可推进）",
              (tutor.verdict_for(v_back, "换元#1") or {}).get("verdict") == "通过",
              str(tutor.verdict_for(v_back, "换元#1")))
v_moved, _ = tutor.apply_actions(v_back, [tutor.Action("advance", {})],
                                 text="下一步", user_text="嗯", has_images=False, seq=72, cfg=cfg)
harness.check("恢复后能直接推进", v_moved.current == 1 and v_moved.phase == "NEXT_STEP",
              f"{v_moved.current}/{v_moved.phase}")

print("⑦ 暂停期间不计零信息失败")
paused_try = tutor.note_user_turn(paused, "还是不行")
harness.check("PAUSED 下 note_user_turn 不动", paused_try.fails == paused.fails, str(paused_try.fails))
# 反方向：同一句话在 WAIT_FEEDBACK 下必须记一次——否则上面那条测的只是「字典本来就空」。
control = tutor.note_user_turn(three_steps(), "还是不行")
harness.check("对照（WAIT_FEEDBACK）：同一句话会记一次失败", control.fails.get("验算#3") == 1,
              str(control.fails))
harness.check("对照：记完没有写回原状态", three_steps().fails == {}, "")

print("⑧ 不在暂停时说 resume 无效")
noop, notes8 = tutor.apply_actions(tutor.TutorState(), [tutor.Action("resume", {})],
                                   text="继续", user_text="继续", has_images=False, seq=23, cfg=cfg)
harness.check("相位不变", noop.phase == "INIT", noop.phase)
harness.check("没有多出 resume 事件", not any(e["kind"] == "resume" for e in noop.events), str(noop.events))

print("⑧b 两个 handler 自己的守卫（相位表够不到它们，直接调用）")
double = copy.deepcopy(paused)
notes_double: list[str] = []
tutor._handle_pause(double, tutor.Action("pause", {}), notes=notes_double, seq=60)
harness.check("暂停中再暂停不记新事件", len(double.events) == len(paused.events),
              f"{len(double.events)} vs {len(paused.events)}")
harness.check("提示「已经在暂停中」", any("已经在暂停中" in n for n in notes_double), str(notes_double))
harness.check("相位仍是 PAUSED", double.phase == "PAUSED", double.phase)
not_paused = three_steps()
notes_np: list[str] = []
tutor._handle_resume(not_paused, tutor.Action("resume", {}), notes=notes_np, seq=61)
harness.check("没暂停时 resume 不记事件", not any(e["kind"] == "resume" for e in not_paused.events),
              str(not_paused.events))
harness.check("提示「当前没有暂停」", any("当前没有暂停" in n for n in notes_np), str(notes_np))
harness.check("相位不变（仍是 WAIT_FEEDBACK）", not_paused.phase == "WAIT_FEEDBACK", not_paused.phase)

print("⑨ 辅助函数：_step_index / effective_events / skipped / verdict_for")
for key, want in (("换元#1", 0), ("换元#2", 1), ("任意#10", 9), ("a#b#3", 2)):
    harness.check(f"_step_index({key!r}) == {want}", tutor._step_index(key) == want,
                  str(tutor._step_index(key)))
for key in ("换元", "", "换元#二", "换元#"):
    harness.check(f"_step_index({key!r}) == -1", tutor._step_index(key) == -1,
                  str(tutor._step_index(key)))
no_back = three_steps()
harness.check("没有 back 时 effective_events 是全部", len(tutor.effective_events(no_back)) == 3,
              str(len(tutor.effective_events(no_back))))
# 只取**最后一次** back 之后（两次 back：按第一次切就会把 seq=3 的不通过也算进来）
two_backs = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="a")],
    current=0,
    events=[
        {"kind": "verify", "step": "换元#1", "verdict": "通过", "seq": 1},
        {"kind": "back", "to": 1, "seq": 2},
        {"kind": "verify", "step": "换元#1", "verdict": "不通过", "seq": 3},
        {"kind": "back", "to": 1, "seq": 4},
        {"kind": "skip", "step": "换元#1", "reason": "x", "seq": 5},
    ],
)
harness.check("只取最后一次 back 之后",
              [e["seq"] for e in tutor.effective_events(two_backs)] == [5],
              str(tutor.effective_events(two_backs)))
harness.check("两次 back 之前的通过/不通过都不算",
              tutor.verdict_for(two_backs, "换元#1") is None, str(tutor.verdict_for(two_backs, "换元#1")))
harness.check("back 之后的跳过算",
              (tutor.skipped(two_backs, "换元#1") or {}).get("seq") == 5,
              str(tutor.skipped(two_backs, "换元#1")))

print("⑨b 上标数字不会打崩（来自模型正文 / 历史 meta）")
# `'²'.isdigit()` 是 True 而 `int('²')` 抛 ValueError。这两处的**值都是外部输入**：
#   * `_handle_plan` 的 `step` 来自模型正文（`@@TUTOR action=plan step=…`）
#   * `TutorState.load` 的 `node_id` 来自 `message.meta_json`（历史数据）
# 抛出去就是整场会话 500 —— 与 T3-R20 / T6-⑤a 同一类坏输入。
# ⚠️ 断言必须用 try/except 包着：裸写会让**整套崩在这一条**，后面几十条静默不执行
#    （T5 踩过：ASSERT FAIL 和 CRASH 是两回事）。
PLAN_TEXT = "【当前板块】x\n【本步目标】y\n【请执行】z\n【合格标准】w"
try:
    p_out, _p_notes = tutor.apply_actions(
        tutor.TutorState(), [tutor.Action("plan", {"step": "²"})],
        text=PLAN_TEXT, user_text="开始", has_images=False, seq=1, cfg=cfg,
    )
    harness.check("step=² 不崩，按默认步处理", len(p_out.steps) == 1, str(len(p_out.steps)))
except Exception as exc:  # noqa: BLE001
    harness.check("step=² 不崩，按默认步处理", False, f"{type(exc).__name__}: {exc}")
try:
    st_bad = tutor.TutorState.load({"node_id": "²", "phase": "INIT"})
    harness.check("node_id=² 不崩，落成 None", st_bad.node_id is None, str(st_bad.node_id))
except Exception as exc:  # noqa: BLE001
    harness.check("node_id=² 不崩，落成 None", False, f"{type(exc).__name__}: {exc}")
# 反方向：合法的数字字符串**仍然要认**（别用「一律 None / 一律追加」换来的假绿）。
try:
    st_ok = tutor.TutorState.load({"node_id": "7"})
    harness.check("node_id=\"7\" 仍解析成 7", st_ok.node_id == 7, str(st_ok.node_id))
except Exception as exc:  # noqa: BLE001
    harness.check("node_id=\"7\" 仍解析成 7", False, f"{type(exc).__name__}: {exc}")
try:
    p_two, _ = tutor.apply_actions(
        tutor.TutorState(), [tutor.Action("plan", {"step": "1"})],
        text=PLAN_TEXT, user_text="开始", has_images=False, seq=2, cfg=cfg,
    )
    harness.check("step=1 仍按第 1 步处理", p_two.current == 0 and p_two.step_key == "x#1",
                  f"{p_two.current}/{p_two.step_key}")
except Exception as exc:  # noqa: BLE001
    harness.check("step=1 仍按第 1 步处理", False, f"{type(exc).__name__}: {exc}")

print("⑨c 页码里的上标数字不打崩材料解析")
# `pages` 是**用户输入**（'12-16' / '1,3,5'）。从 PDF 复制页码常带上标（'1-²'）：
# `'²'.isdigit()` 是 True → `int('²')` 抛 ValueError → **上传材料直接崩**。
# 签名见 materials.py:217：`parse_page_spec(spec: str | None, total: int, default_count: int = 6)`。
from app.services import materials  # noqa: E402  （放在这里：前面全是纯 tutor 的段）

try:
    got = materials.parse_page_spec("1-²", 100, 6)
    harness.check("pages=\"1-²\" 不崩", True, "")
    # 退化规则：左端合法 → start=1；右端不是十进制 → end = start + default_count - 1 = 6
    harness.check("pages=\"1-²\" 退化成 1..default_count", got == [1, 2, 3, 4, 5, 6], str(got))
except Exception as exc:  # noqa: BLE001
    harness.check("pages=\"1-²\" 不崩", False, f"{type(exc).__name__}: {exc}")
    harness.check("pages=\"1-²\" 退化成 1..default_count", False, "未执行（上一条已崩）")
try:
    got_single = materials.parse_page_spec("²", 100, 6)
    harness.check("pages=\"²\" 不崩且跳过该段", got_single == [], str(got_single))
except Exception as exc:  # noqa: BLE001
    harness.check("pages=\"²\" 不崩且跳过该段", False, f"{type(exc).__name__}: {exc}")
# 左端单独也要测：变异验证实测「只把左端打回 isdigit」会**全绿**，
# 因为前面只有 `1-²`（右端坏）与 `²`（单段坏）——**左端那条分支一次都没走到**。
# 这正是 T5-R38 的同型：夹具必须让循环/分支真的走到要验的那一处。
try:
    got_left = materials.parse_page_spec("²-4", 100, 6)
    harness.check("pages=\"²-4\" 不崩", True, "")
    # 左端不认识 → start=1；右端 4 合法 → 1..4
    harness.check("pages=\"²-4\" 退化成 1..4", got_left == [1, 2, 3, 4], str(got_left))
except Exception as exc:  # noqa: BLE001
    harness.check("pages=\"²-4\" 不崩", False, f"{type(exc).__name__}: {exc}")
    harness.check("pages=\"²-4\" 退化成 1..4", False, "未执行（上一条已崩）")
# 反方向：正常输入**必须照旧**（别用「一律返回默认」换来的假绿）
try:
    harness.check("pages=\"12-14\" 仍是 [12,13,14]",
                  materials.parse_page_spec("12-14", 100, 6) == [12, 13, 14],
                  str(materials.parse_page_spec("12-14", 100, 6)))
    harness.check("pages=\"1,3,5\" 仍是 [1,3,5]",
                  materials.parse_page_spec("1,3,5", 100, 6) == [1, 3, 5],
                  str(materials.parse_page_spec("1,3,5", 100, 6)))
    harness.check("空 pages 仍取前 default_count 页",
                  materials.parse_page_spec("", 100, 3) == [1, 2, 3],
                  str(materials.parse_page_spec("", 100, 3)))
except Exception as exc:  # noqa: BLE001
    harness.check("正常页码输入仍可用", False, f"{type(exc).__name__}: {exc}")

print("⑨d get_subject 不会在非十进制数字上崩（URL 查询参数可控）")
# `app/main.py:310` 的 `/chat` 路由把 **URL 查询参数** `subject: str | None` 直接交给
# `current_subject` → `store.get_subject(conn, slug)`（main.py:235）。
# 所以 `/chat?subject=²` 是**用户可控输入**：`isdigit()` 放行、下一行 `int(ref)` 抛
# ValueError → **整个页面 500**。这条与 §9 的其余五处是同一个病。
conn9 = db.connect(settings.db_path)
try:
    got = store.get_subject(conn9, "²")
    harness.check("get_subject('²') 不崩", True, "")
    # 回落语义：不是十进制数字 → 当 slug 查 → 没有这个 slug → None（不是 500，也不是第 1 个学科）
    harness.check("回落成 slug 查询（查不到就 None）", got is None, str(got))
except Exception as exc:  # noqa: BLE001
    harness.check("get_subject('²') 不崩", False, f"{type(exc).__name__}: {exc}")
    harness.check("回落成 slug 查询（查不到就 None）", False, "未执行（上一条已崩）")
# 反方向：两条正常路径**必须照旧**（别用「一律当 slug」换来的假绿）
try:
    by_slug = store.get_subject(conn9, "math")
    harness.check("get_subject('math') 仍按 slug 查到", bool(by_slug) and by_slug.get("slug") == "math",
                  str(by_slug))
    by_id = store.get_subject(conn9, int(by_slug["id"]))
    harness.check("get_subject(<int id>) 仍按 id 查到",
                  bool(by_id) and int(by_id["id"]) == int(by_slug["id"]), str(by_id))
    # 十进制**字符串**也必须按 id 查（'1' 是 slug 还是 id？沿用原语义：数字串 = id）
    by_digit = store.get_subject(conn9, "1")
    harness.check("get_subject('1') 仍按 id 查（数字串语义没变）",
                  bool(by_digit) and int(by_digit["id"]) == 1, str(by_digit))
except Exception as exc:  # noqa: BLE001
    harness.check("正常 ref 输入仍可用", False, f"{type(exc).__name__}: {exc}")
conn9.close()

print("⑩ 跳过：模型路径缺 reason 不收；有 reason 才落盘（R21 的 _handle_skip）")
skip_base = three_steps()
skip_none, notes_sn = tutor.apply_actions(skip_base, [tutor.Action("skip", {})],
                                          text="跳过吧", user_text="嗯", has_images=False, seq=80, cfg=cfg)
harness.check("缺 reason 被拒", len(skip_none.events) == len(skip_base.events),
              f"{len(skip_none.events)} vs {len(skip_base.events)}")
harness.check("提示写明缺 reason", any("reason" in n for n in notes_sn), str(notes_sn))
harness.check("相位没动", skip_none.phase == "WAIT_FEEDBACK", skip_none.phase)
skip_ok, _notes_so = tutor.apply_actions(skip_base, [tutor.Action("skip", {"reason": "这一步先放着"})],
                                         text="跳过吧", user_text="嗯", has_images=False, seq=81, cfg=cfg)
harness.check("有 reason 落盘", len(skip_ok.events) == len(skip_base.events) + 1, str(len(skip_ok.events)))
harness.check("相位 NEXT_STEP", skip_ok.phase == "NEXT_STEP", skip_ok.phase)
harness.check("skipped 取到最新那条（seq=81，不是夹具里的旧 skip）",
              (tutor.skipped(skip_ok, "验算#3") or {}).get("seq") == 81, str(tutor.skipped(skip_ok, "验算#3")))

print("⑪ 回退可以从 VERIFY / NEXT_STEP / DEGRADED 退，退完一定回 WAIT_FEEDBACK")
for phase in ("VERIFY", "NEXT_STEP", "DEGRADED"):
    s = three_steps()
    s.phase = phase
    out, _n = tutor.apply_actions(s, [tutor.Action("back", {"step": "2"})],
                                  text="退回去重做", user_text="嗯", has_images=False, seq=50, cfg=cfg)
    harness.check(f"{phase} 下能回退", out.current == 1, str(out.current))
    harness.check(f"{phase} 退完回 WAIT_FEEDBACK", out.phase == "WAIT_FEEDBACK", out.phase)
    harness.check(f"{phase} 记了一条 back", out.events[-1].get("kind") == "back", str(out.events[-1:]))
init_state = tutor.TutorState()
init_rej, _n = tutor.apply_actions(init_state, [tutor.Action("back", {})],
                                   text="退回去", user_text="嗯", has_images=False, seq=51, cfg=cfg)
harness.check("INIT 下 back 被相位门拒（不是所有相位都能退）",
              init_rej.phase == "INIT" and len(init_rej.events) == 0,
              f"{init_rej.phase} / {len(init_rej.events)}")

print("⑫ HTTP 真实路径：模型发 back 之后，落库态里旧结论作废、证据行不删")
conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
sid = store.create_session(conn, int(math["id"]), title="回退端到端")
STEP1 = ("【当前板块】判型\n【本步目标】先代 0\n【请执行】1. 代 0\n"
         "【合格标准】你能说出为什么不能直接代\n")
STEP2 = ("【当前板块】回代\n【本步目标】把 u 代回去\n【请执行】1. 代回 u\n"
         "【合格标准】能得到原变量的式子\n")


def turn(model_text: str, user_text: str, label: str):
    harness.set_mock_response(settings, "chat", model_text)
    resp = client.post(f"/api/chat/{sid}/turn", json={"text": user_text, "extract": False})
    harness.check(f"[{label}] 200", resp.status_code == 200, resp.text[:200])
    return tutor.fold(conn, sid)


s1 = turn(STEP1 + "@@TUTOR action=plan step=1", "想弄懂洛必达怎么用", "plan1")
harness.check("[plan1] 停在第 1 步 / WAIT_FEEDBACK",
              s1.phase == "WAIT_FEEDBACK" and s1.current == 0, f"{s1.phase}/{s1.current}")
# ⚠️ 终审 F1：`plan step=2` 也是推进——第 1 步必须先有「核查」或「跳过」记录，
#    否则就是「不核查也能往前跳」。这里用 skip（不是 verify）：下面有一条断言数的是
#    `kind='tutor_verify'` 的行数，用 verify 解锁会把它变成 2。跳过同样是合法出口。
s2 = turn("这一步先跳过，直接规划第二步\n@@TUTOR action=skip reason=先看后面", "先开到第二步", "skip1")
harness.check("[skip] 跳过记下来了", tutor.skipped(s2, "判型#1") is not None,
              str(tutor.skipped(s2, "判型#1")))
s2 = turn(STEP2 + "@@TUTOR action=plan step=2", "先开到第二步", "plan2")
harness.check("[plan2] 到第 2 步（共两步）", s2.current == 1 and len(s2.steps) == 2,
              f"{s2.current}/{len(s2.steps)}")
s3 = turn("【核查结果】通过\n【原因】代回去了\n@@TUTOR action=verify verdict=通过 evidence=user",
          "我把 u=x+1 代回去了，得到 (x+1)^2-1", "verify")
harness.check("[verify] 相位 VERIFY", s3.phase == "VERIFY", s3.phase)
harness.check("[verify] 第 2 步落了通过",
              (tutor.verdict_for(s3, "回代#2") or {}).get("verdict") == "通过",
              str(tutor.verdict_for(s3, "回代#2")))
s4 = turn("好，我们退回第一步重来。\n@@TUTOR action=back step=1", "退回去重来吧", "back")
harness.check("[back] 回到第 1 步 / WAIT_FEEDBACK",
              s4.current == 0 and s4.phase == "WAIT_FEEDBACK", f"{s4.current}/{s4.phase}")
harness.check("[back] 落库态里旧结论作废", tutor.verdict_for(s4, "回代#2") is None,
              str(tutor.verdict_for(s4, "回代#2")))
harness.check("[back] 历史 events 里那条通过还在（只追加）",
              any(e.get("kind") == "verify" and e.get("step") == "回代#2" for e in s4.events),
              str([e.get("kind") for e in s4.events]))
harness.check("[back] 最后一条事件是 back", bool(s4.events) and s4.events[-1].get("kind") == "back",
              str(s4.events[-1:]))
harness.check("[back] evidence 行没有被删（历史读得到）",
              db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? "
                              "AND kind='tutor_verify'", (sid,), 0) == 1, "")
conn.close()

sys.exit(harness.finish("m16_07_back_pause"))
