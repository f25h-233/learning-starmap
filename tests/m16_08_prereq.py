#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T8：前置知识分支——有缺口才拦，没父节点不猜。

两条确定性信号（`node_edge` 到 M5 才建边，M1.6 零写入）：
  1. 树的物理顺序：同父节点下 sort_order 更小的兄弟（教材编排顺序 = 前置顺序）
  2. 卡库覆盖：那个前置节点上的 active 卡 / 通过的 `tutor_verify`

相对 brief 的补充（见 task-8-report.md §5，均为**分支覆盖**，不改产品口径）：
  * ①b 三个兄弟 + 一个更近的 chapter：钉住「取最近」与 `kind IN ('leaf','section')`；
  * ①c 一个更近的 retired 兄弟：钉住 `status = 'active'`；
  * ② 一张 draft 卡 → 仍算缺口（钉住卡查询的 `c.status = 'active'`）；
  * ③ 逐条钉住判据：grade=0 / manual_mark / 别处节点 / node_id 为空 都不能抹掉缺口；
  * ⑥ 补 `state.node_id` 确实切到前置节点（设计要点 3：否则核查全记在旧节点上）；
  * ⑥b 已有 `original_goal` 时不被覆盖（brief 的 docstring 写了，测试没钉）；
  * ⑦b / ⑦c `restore_goal` 的两个守卫：目标已等于原目标不重复追加、没到 COMPLETE 不动；
  * ⑨ `_prereq_for` 的分支各一条夹具——brief 只 grep 源码里有没有「phase not in」，
    那是**代码形状断言**，钉不住行为；这里另加 role / created_at DESC 两条锚点判据。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()

from app import db, store
from app.services import tutor

client = harness.client(settings)   # 建表 + 种学科（subject 只在 create_app 里 ensure_subject）
conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

sec = store.insert_node(conn, mid, "第二节 换元积分", slug="prereq-sec", kind="section")
n1 = store.insert_node(conn, mid, "直接积分法", parent_id=sec, slug="prereq-a", kind="leaf", sort_order=1)
n2 = store.insert_node(conn, mid, "第一换元法", parent_id=sec, slug="prereq-b", kind="leaf", sort_order=2)

print("① 前面的兄弟没卡、没判过 → 有缺口")
gap = tutor.prereq_gap(conn, mid, n2)
harness.check("找到前置", gap is not None and gap["id"] == n1, str(gap))
harness.check("带标题", gap and gap["title"] == "直接积分法", str(gap))
harness.check("带 slug", gap and gap["slug"] == "prereq-a", str(gap))

print("①b 三个兄弟 + 一个更近的 chapter：取**最近的** leaf/section，跳过 chapter")
sec2 = store.insert_node(conn, mid, "第三节 分部积分", slug="prereq-sec2", kind="section")
a1 = store.insert_node(conn, mid, "凑微分", parent_id=sec2, slug="prereq-a1", kind="leaf", sort_order=1)
a2 = store.insert_node(conn, mid, "换元公式", parent_id=sec2, slug="prereq-a2", kind="leaf", sort_order=2)
store.insert_node(conn, mid, "整章粗粒度", parent_id=sec2, slug="prereq-c0", kind="chapter", sort_order=3)
c0 = int(store.scalar(conn, "SELECT id FROM node WHERE slug = 'prereq-c0' AND subject_id = ?", (mid,), 0))
a3 = store.insert_node(conn, mid, "定积分换元", parent_id=sec2, slug="prereq-a3", kind="leaf", sort_order=4)
gap_b = tutor.prereq_gap(conn, mid, a3)
harness.check("取最近的前一个兄弟（不是第一个）", gap_b is not None and gap_b["id"] == a2, str(gap_b))
harness.check("chapter 不当前置（kind 过滤）", gap_b is not None and gap_b["id"] != c0,
              f"c0={c0} {gap_b}")

print("①c 更近的兄弟已 retired → 跳过它取 active 的那个")
sec3 = store.insert_node(conn, mid, "第四节 三角换元", slug="prereq-sec3", kind="section")
d1 = store.insert_node(conn, mid, "根式代换", parent_id=sec3, slug="prereq-d1", kind="leaf", sort_order=1)
d1r = store.insert_node(conn, mid, "旧版代换", parent_id=sec3, slug="prereq-d1r", kind="leaf", sort_order=2)
d2 = store.insert_node(conn, mid, "三角代换", parent_id=sec3, slug="prereq-d2", kind="leaf", sort_order=3)
conn.execute("UPDATE node SET status = 'retired' WHERE id = ?", (d1r,))
conn.commit()
gap_c = tutor.prereq_gap(conn, mid, d2)
harness.check("retired 兄弟不当前置", gap_c is not None and gap_c["id"] == d1, str(gap_c))

print("② 前置上有 active 卡 → 不算缺口（draft 卡不算）")
cid_draft = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "草稿：先看能不能直接积",
    "trigger_text": "看到基本积分表里有", "action": "直接积", "status": "draft",
})
store.link_card_node(conn, cid_draft, n1)
harness.check("只有 draft 卡 → 仍是缺口",
              tutor.prereq_gap(conn, mid, n2) is not None, str(tutor.prereq_gap(conn, mid, n2)))
cid = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "先看能不能直接积",
    "trigger_text": "看到基本积分表里有", "action": "直接积",
})
store.link_card_node(conn, cid, n1)
harness.check("有卡 → None", tutor.prereq_gap(conn, mid, n2) is None, str(tutor.prereq_gap(conn, mid, n2)))

print("③ 前置上判过通过 → 也不算缺口（必须按节点判、按 kind 判、按 grade 判）")
conn.execute("DELETE FROM card_node WHERE card_id IN (?, ?)", (cid, cid_draft))
conn.execute("DELETE FROM card WHERE id IN (?, ?)", (cid, cid_draft))
conn.commit()
harness.check("删卡后又有缺口", tutor.prereq_gap(conn, mid, n2) is not None)
sid_ev = store.create_session(conn, mid, title="判过")
# 判「不通过」不算掌握
store.add_evidence(conn, "tutor_verify", session_id=sid_ev, node_id=n1, grade=0.0, grade_kind="binary")
harness.check("本节点判过但不通过 → 缺口仍在",
              tutor.prereq_gap(conn, mid, n2) is not None, str(tutor.prereq_gap(conn, mid, n2)))
# 别的 kind 即使 grade=1 也不是「核查通过」
store.add_evidence(conn, "manual_mark", session_id=sid_ev, node_id=n1, grade=1.0, grade_kind="binary")
harness.check("manual_mark grade=1 → 缺口仍在",
              tutor.prereq_gap(conn, mid, n2) is not None, str(tutor.prereq_gap(conn, mid, n2)))
# 先判在**别的节点**上：绝不能因为学科里有一次通过就把缺口抹掉
other = store.insert_node(conn, mid, "别的小节", slug="prereq-other", kind="leaf")
store.add_evidence(conn, "tutor_verify", session_id=sid_ev, node_id=other, grade=1.0, grade_kind="binary")
harness.check("别处判过 → 缺口仍在（按学科判就会在这里漏）",
              tutor.prereq_gap(conn, mid, n2) is not None, str(tutor.prereq_gap(conn, mid, n2)))
# ③b 节点为空的历史通过记录（0009 之前的 evidence 没有 node_id）也不能抹掉缺口：
#     「不限 node_id」的查询会把它算进来，等于一次通过抹掉全科缺口。
store.add_evidence(conn, "tutor_verify", session_id=sid_ev, node_id=None, grade=1.0, grade_kind="binary")
harness.check("node_id 为空的历史通过 → 缺口仍在",
              tutor.prereq_gap(conn, mid, n2) is not None, str(tutor.prereq_gap(conn, mid, n2)))
store.add_evidence(conn, "tutor_verify", session_id=sid_ev, node_id=n1, grade=1.0, grade_kind="binary")
harness.check("本节点判过 → None", tutor.prereq_gap(conn, mid, n2) is None, str(tutor.prereq_gap(conn, mid, n2)))

print("④ 第一个兄弟没有前置 → None")
harness.check("n1 前面没人", tutor.prereq_gap(conn, mid, n1) is None, str(tutor.prereq_gap(conn, mid, n1)))

print("⑤ 没有父节点（孤儿/收件箱）→ 不猜")
inbox = store.inbox_node(conn, mid)
harness.check("收件箱 → None", tutor.prereq_gap(conn, mid, inbox) is None, str(tutor.prereq_gap(conn, mid, inbox)))
harness.check("node_id 为空 → None", tutor.prereq_gap(conn, mid, None) is None)
# `0` 不是合法 node id（SQLite 自增从 1 起），但它是 `not node_id` 与 `is None` 唯一分得开的输入
harness.check("node_id=0 → None（守卫是 falsy 不是 is None）",
              tutor.prereq_gap(conn, mid, 0) is None, str(tutor.prereq_gap(conn, mid, 0)))
harness.check("节点不存在 → None", tutor.prereq_gap(conn, mid, 999999) is None)

print("⑥ 有缺口时 plan 会改写目标，并把原目标存起来")
conn.execute("DELETE FROM evidence WHERE session_id = ?", (sid_ev,))
conn.commit()
gap2 = tutor.prereq_gap(conn, mid, n2)
st, notes = tutor.apply_actions(
    tutor.TutorState(phase="DIAGNOSE"),
    [tutor.Action("plan", {"step": "1", "goal": "学会第一换元法"})],
    text="【当前板块】换元\n【本步目标】直接积分\n【请执行】1. 套基本积分表\n【合格标准】你能积出 ∫x dx",
    user_text="我想学第一换元法", has_images=False, seq=5, prereq=gap2,
)
harness.check("原目标存下来了", st.original_goal == "学会第一换元法", str(st.original_goal))
harness.check("提示说明前置", any("前置" in n for n in notes), str(notes))
harness.check("记录进 events", any(e["kind"] == "prereq" for e in st.events), str(st.events))
# 设计要点 3：`node_id` 必须切到前置节点。不切的话，补前置期间的 `tutor_verify`
# 全记在旧节点上，`prereq_gap` 永远读不到「这个前置判过没有」。
harness.check("state.node_id 切到前置节点", st.node_id == n1, str(st.node_id))
harness.check("prereq 事件带着节点 id", any(e.get("kind") == "prereq" and e.get("node_id") == n1
                                          for e in st.events), str(st.events))

print("⑥b 已有 original_goal 时不覆盖（retarget 存下的原目标要留着）")
st_b = tutor.TutorState(phase="DIAGNOSE", goal="学会第一换元法", original_goal="弄懂洛必达")
st_b = tutor.apply_prereq(st_b, gap2, seq=6)
harness.check("original_goal 不被覆盖", st_b.original_goal == "弄懂洛必达", str(st_b.original_goal))
harness.check("目标改成补前置", st_b.goal == "先把前置「直接积分法」补上", str(st_b.goal))
harness.check("node_id 仍切到前置", st_b.node_id == n1, str(st_b.node_id))

print("⑥c 没有前置（prereq=None）时 plan 不动目标/节点")
st_c, notes_c = tutor.apply_actions(
    tutor.TutorState(phase="DIAGNOSE", goal="原来的目标", node_id=n2),
    [tutor.Action("plan", {"step": "1", "goal": "学会第一换元法"})],
    text="【当前板块】换元\n【本步目标】先凑微分\n【请执行】1. 换 u\n【合格标准】你能写出 du",
    user_text="我想学第一换元法", has_images=False, seq=7, prereq=None,
)
harness.check("没有 prereq → 不记 prereq 事件",
              not any(e["kind"] == "prereq" for e in st_c.events), str(st_c.events))
harness.check("没有 prereq → 目标就是模型给的",
              st_c.goal == "学会第一换元法", str(st_c.goal))
harness.check("没有 prereq → original_goal 仍空", st_c.original_goal is None, str(st_c.original_goal))
harness.check("没有 prereq → node_id 不动", st_c.node_id == n2, str(st_c.node_id))

print("⑥d 产品路径：plan 改目标 → advance 到 COMPLETE → **自动**恢复（不靠调用方记得调）")
st_d, _ = tutor.apply_actions(
    tutor.TutorState(phase="DIAGNOSE"),
    [tutor.Action("plan", {"step": "1", "goal": "学会第一换元法"})],
    text="【当前板块】换元\n【本步目标】直接积分\n【请执行】1. 套基本积分表\n【合格标准】你能积出 ∫x dx",
    user_text="我想学第一换元法", has_images=False, seq=8, prereq=gap2,
)
harness.check("⑥d 前置已改目标", st_d.goal == "先把前置「直接积分法」补上", str(st_d.goal))
# 走真实的 `_handle_advance`：先判过（VERIFY 相位才允许 advance）
st_d.phase = "VERIFY"
st_d.events.append({"kind": "verify", "step": st_d.step_key, "verdict": "通过", "seq": 9})
harness.check("⑥d original_goal 还在推进前", st_d.original_goal == "学会第一换元法",
              str(st_d.original_goal))
st_d, notes_d = tutor.apply_actions(
    st_d, [tutor.Action("advance", {})], text="", user_text="", has_images=False, seq=10,
)
harness.check("⑥d advance 到 COMPLETE", st_d.phase == "COMPLETE", st_d.phase)
harness.check("⑥d **自动**恢复原目标（不靠调用方记得调 restore_goal）",
              st_d.goal == "学会第一换元法", str(st_d.goal))
harness.check("⑥d original_goal 已被清空", st_d.original_goal is None, str(st_d.original_goal))
harness.check("⑥d 记了 goal_restored", any(e["kind"] == "goal_restored" for e in st_d.events),
              str([e["kind"] for e in st_d.events]))

print("⑦g 补完前置要切回原节点（否则原节点永远攒不到「判过」）")
# 「切出去有、切回来没有」的回路断裂：`apply_prereq` 把 node_id 切到前置节点，
# 补完只把 goal 改回来、node 留在前置上 → 继续学原目标时每次 verify 都记在前置，
# 原节点永远攒不到「判过」，将来拿它当前置会**假报缺口**。
st_g = tutor.TutorState(phase="DIAGNOSE", node_id=n2, goal="弄懂第一换元法")
st_g2, _ = tutor.apply_actions(
    st_g, [tutor.Action("plan", {"step": "1", "goal": "弄懂第一换元法"})],
    text="【当前板块】x\n【本步目标】y\n【请执行】z\n【合格标准】w",
    user_text="开始", has_images=False, seq=1, prereq={"id": n1, "title": "直接积分法"},
)
harness.check("补前置期间 node_id 切到前置", st_g2.node_id == n1, str(st_g2.node_id))
harness.check("原节点被暂存", st_g2.original_node_id == n2, str(st_g2.original_node_id))

# 序列化往返（dump/load 都要带上，否则第二轮 fold 回来就丢）。
# ⚠️ 必须在 `restore_goal` **之前**取快照：它是**就地修改**的，跑完 original_node_id
#    已被清空、node_id 已切回——拿那时候的 dump 去断言等于测了个空。
_dump_before = st_g2.dump()
_back = tutor.TutorState.load(_dump_before)
harness.check("original_node_id 能 dump/load", _back.original_node_id == n2,
              str(_back.original_node_id))
harness.check("node_id 还是前置（没被新字段带坏）", _back.node_id == n1, str(_back.node_id))

st_g2.phase = "COMPLETE"
st_g3 = tutor.restore_goal(st_g2)
harness.check("补完切回原节点", st_g3.node_id == n2, str(st_g3.node_id))
harness.check("暂存清空", st_g3.original_node_id is None, str(st_g3.original_node_id))
harness.check("目标也恢复", st_g3.goal == "弄懂第一换元法", str(st_g3.goal))
# 坏输入兜底：与 node_id 同一套（'²'.isdigit() 为 True 但 int() 抛）
# ⚠️ 用 try/except 包住：`isdigit` 变异体会在这里**抛 ValueError**，不包的话
#    整个套件崩在 Traceback 上，报告里看不到是哪条断言没过。
try:
    _sup = tutor.TutorState.load({"original_node_id": "²"})
    harness.check("original_node_id='²' 不崩，落成 None", _sup.original_node_id is None,
                  str(_sup.original_node_id))
except Exception as exc:  # noqa: BLE001
    harness.check("original_node_id='²' 不崩，落成 None", False,
                  f"{type(exc).__name__}: {exc}")
harness.check("original_node_id='7' 解析成 7",
              tutor.TutorState.load({"original_node_id": "7"}).original_node_id == 7,
              str(tutor.TutorState.load({"original_node_id": "7"}).original_node_id))
# `True` 是 int 的子类：不排除的话会落成一个假的「节点 1」
try:
    _bool_orig = tutor.TutorState.load({"original_node_id": True}).original_node_id
    harness.check("original_node_id=True 不当 1", _bool_orig is None, str(_bool_orig))
except Exception as exc:  # noqa: BLE001
    harness.check("original_node_id=True 不当 1", False, f"{type(exc).__name__}: {exc}")
try:
    _bool_node = tutor.TutorState.load({"node_id": True}).node_id
    harness.check("node_id=True 仍不当 1（老守卫没被 helper 改坏）", _bool_node is None, str(_bool_node))
except Exception as exc:  # noqa: BLE001
    harness.check("node_id=True 仍不当 1（老守卫没被 helper 改坏）", False,
                  f"{type(exc).__name__}: {exc}")
# 嵌套（补前置途中又遇到一个前置）：只存第一次，回到最外层那个原节点
st_nest = tutor.TutorState(phase="DIAGNOSE", node_id=n2)
st_nest = tutor.apply_prereq(st_nest, {"id": n1, "title": "直接积分法"}, seq=2)
st_nest = tutor.apply_prereq(st_nest, {"id": other, "title": "别的小节"}, seq=3)
harness.check("嵌套不改写 original_node_id", st_nest.original_node_id == n2,
              str(st_nest.original_node_id))
harness.check("嵌套后 node_id 在最内层前置", st_nest.node_id == other, str(st_nest.node_id))
st_nest.phase = "COMPLETE"
st_nest_r = tutor.restore_goal(st_nest)
harness.check("嵌套补完也回到最外层原节点", st_nest_r.node_id == n2, str(st_nest_r.node_id))

print("⑦ 补完（COMPLETE）自动恢复原目标")
st.phase = "COMPLETE"
restored = tutor.restore_goal(st)
harness.check("目标回来", restored.goal == "学会第一换元法", str(restored.goal))
harness.check("original_goal 清空", restored.original_goal is None, str(restored.original_goal))
harness.check("记了 goal_restored", any(e["kind"] == "goal_restored" for e in restored.events),
              str(restored.events[-1:]))

print("⑦b 目标已等于原目标 → 不重复追加、不清 original_goal")
# ⚠️ 必须给一条 prereq 事件：否则 origin 判据（""）会先把它拦住，
#    这条断言就成了**空守卫**——分不清是「goal==original_goal」还是「origin 不对」。
st_same = tutor.TutorState(phase="COMPLETE", goal="弄懂洛必达", original_goal="弄懂洛必达",
                           events=[{"kind": "prereq", "at": "", "seq": 1, "node_id": 1}])
_tail_before = len(st_same.events)
tutor.restore_goal(st_same)
harness.check("不追加事件", len(st_same.events) == _tail_before, str(st_same.events))
harness.check("original_goal 原样留着", st_same.original_goal == "弄懂洛必达", str(st_same.original_goal))

print("⑦c 没到 COMPLETE → 不动目标")
st_wait = tutor.TutorState(phase="WAIT_FEEDBACK", goal="先把前置「直接积分法」补上",
                           original_goal="学会第一换元法",
                           events=[{"kind": "prereq", "at": "", "seq": 1, "node_id": 1}])
tutor.restore_goal(st_wait)
harness.check("WAIT_FEEDBACK 不动目标", st_wait.goal == "先把前置「直接积分法」补上", str(st_wait.goal))
harness.check("WAIT_FEEDBACK 不清 original_goal", st_wait.original_goal == "学会第一换元法",
              str(st_wait.original_goal))

print("⑦d 最后一次改目标是 retarget → COMPLETE 也不自动改回（T5 语义：回头手动换回来）")
st_rt_only = tutor.TutorState(
    phase="COMPLETE", goal="先把导数定义弄懂", original_goal="弄懂洛必达",
    events=[{"kind": "retarget", "at": "", "seq": 1, "goal": "先把导数定义弄懂"}],
)
tutor.restore_goal(st_rt_only)
harness.check("retarget 的 original_goal 不被自动恢复",
              st_rt_only.goal == "先把导数定义弄懂", str(st_rt_only.goal))
harness.check("retarget 的 original_goal 留着", st_rt_only.original_goal == "弄懂洛必达",
              str(st_rt_only.original_goal))
harness.check("retarget 场景不记 goal_restored",
              not any(e["kind"] == "goal_restored" for e in st_rt_only.events), str(st_rt_only.events))

print("⑦d2 二次 COMPLETE（original_goal 已清空、events 仍有 prereq）→ 不许把 goal 清成 None")
# 审查 I4：`state.original_goal` 这个**真值**守卫此前零覆盖——
# 删掉它 72/72 仍全绿。非等价：COMPLETE 相位仍可 plan → verify → advance 再 COMPLETE 一次，
# 那时 original_goal 已被第一次恢复清空、events 里 prereq 还在、origin 判据仍然通过，
# 于是 `state.goal = state.original_goal` 会把 goal 写成 None——**目标直接消失**。
st_twice = tutor.TutorState(
    phase="COMPLETE",
    goal="学会第一换元法",
    original_goal=None,                       # 第一次恢复已经清空
    node_id=n2,
    events=[{"kind": "prereq", "at": "", "seq": 1, "node_id": n1},
            {"kind": "goal_restored", "at": "", "seq": 0}],
)
_twice_before = len(st_twice.events)
tutor.restore_goal(st_twice)
harness.check("二次 COMPLETE 不清空 goal", st_twice.goal == "学会第一换元法", str(st_twice.goal))
harness.check("二次 COMPLETE 不追加 goal_restored",
              len(st_twice.events) == _twice_before, str(st_twice.events))
harness.check("二次 COMPLETE 不动 node_id", st_twice.node_id == n2, str(st_twice.node_id))

print("⑦e retarget 之后又补前置 → 以**最后一次**为准（prereq 在后 → 恢复）")
st_rt_then_pr = tutor.TutorState(
    phase="COMPLETE", goal="先把前置「直接积分法」补上", original_goal="弄懂洛必达",
    events=[{"kind": "retarget", "at": "", "seq": 1, "goal": "先把导数定义弄懂"},
            {"kind": "prereq", "at": "", "seq": 2, "node_id": 1}],
)
tutor.restore_goal(st_rt_then_pr)
harness.check("最后一次是 prereq → 恢复", st_rt_then_pr.goal == "弄懂洛必达",
              str(st_rt_then_pr.goal))

print("⑦f 补前置途中回退过 → 仍然恢复（origin 扫全部 events，不走 effective_events）")
# `back` 作废的是**核查证据**，不是「目标为什么变成现在这样」。
# 走 `effective_events` 的实现会在这里返回 ""，于是「补完自动恢复」静默失效——
# 而「补前置 → 判过 → 回退重做 → 判过」恰恰是最常见的路径。
st_back = tutor.TutorState(
    phase="COMPLETE", goal="先把前置「直接积分法」补上", original_goal="学会第一换元法",
    events=[{"kind": "prereq", "at": "", "seq": 1, "node_id": 1},
            {"kind": "back", "at": "", "seq": 2, "to": 1}],
)
harness.check("effective_events 在这份夹具里确实是空的（否则断言无意义）",
              tutor.effective_events(st_back) == [], str(tutor.effective_events(st_back)))
tutor.restore_goal(st_back)
harness.check("回退过也恢复（origin 看全部 events）",
              st_back.goal == "学会第一换元法", str(st_back.goal))

print("⑧ 开步之后不再查前置（只在本轮 DIAGNOSE 生效）")
import inspect
src = inspect.getsource(__import__("app.services.chat", fromlist=["_prereq_for"])._prereq_for)
harness.check("_prereq_for 里有相位闸", "phase not in" in src, src[:200])

print("⑨ _prereq_for 行为：相位闸 / 无学科 / 锚点 / role / 最近")
chat_svc = __import__("app.services.chat", fromlist=["_prereq_for"])
sid_anchor = store.create_session(conn, mid, title="锚点")
session_math = store.get_session(conn, sid_anchor)
# 锚点 = 本学科**最近一张 primary 卡**挂的节点（session 表没有目标节点字段）
cid_anchor = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "换元起手",
    "trigger_text": "看到 ∫f(u)u'", "action": "换 u",
})
store.link_card_node(conn, cid_anchor, n2)
harness.check("INIT 且有锚点 → 给缺口",
              (chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT")) or {}).get("id") == n1,
              str(chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT"))))
harness.check("DIAGNOSE 也查",
              (chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="DIAGNOSE")) or {}).get("id") == n1,
              str(chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="DIAGNOSE"))))
harness.check("WAIT_FEEDBACK → 不查",
              chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="WAIT_FEEDBACK")) is None,
              str(chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="WAIT_FEEDBACK"))))
harness.check("COMPLETE → 不查",
              chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="COMPLETE")) is None,
              str(chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="COMPLETE"))))
_session_nosubj = store.get_session(conn, store.create_session(conn, None, title="无学科"))
harness.check("会话没有学科 → None",
              chat_svc._prereq_for(conn, _session_nosubj, tutor.TutorState(phase="INIT")) is None,
              str(chat_svc._prereq_for(conn, _session_nosubj, tutor.TutorState(phase="INIT"))))

# 另一个学科里**树上有兄弟**但没有 primary 卡 → 没有锚点，不猜
py = store.get_subject(conn, "python")
pyid = int(py["id"])
py_sec = store.insert_node(conn, pyid, "第一节 基础", slug="py-sec", kind="section")
store.insert_node(conn, pyid, "变量", parent_id=py_sec, slug="py-a", kind="leaf", sort_order=1)
p2 = store.insert_node(conn, pyid, "表达式", parent_id=py_sec, slug="py-b", kind="leaf", sort_order=2)
_session_py = store.get_session(conn, store.create_session(conn, pyid, title="python"))
harness.check("没有 primary 卡 → 无锚点 → None（不猜）",
              chat_svc._prereq_for(conn, _session_py, tutor.TutorState(phase="INIT")) is None,
              str(chat_svc._prereq_for(conn, _session_py, tutor.TutorState(phase="INIT"))))
# 反向对照：同一棵树，只要给了锚点，缺口机制本身是活的（否则上一条会被「恒 None」蒙过去）
harness.check("同一棵树给锚点就有缺口", tutor.prereq_gap(conn, pyid, p2) is not None,
              str(tutor.prereq_gap(conn, pyid, p2)))

# ⑨b role 过滤：related 卡挂的节点更新，但锚点只认 primary
sec4 = store.insert_node(conn, mid, "第五节 反常积分", slug="prereq-sec4", kind="section")
e1 = store.insert_node(conn, mid, "唯一一节", parent_id=sec4, slug="prereq-e1", kind="leaf", sort_order=1)
cid_related = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "相关但不是主卡",
    "trigger_text": "看到反常积分", "action": "先判收敛",
})
store.link_card_node(conn, cid_related, e1, role="related")
conn.execute("UPDATE card_node SET created_at = '2099-01-01T00:00:00Z' WHERE card_id = ?", (cid_related,))
conn.commit()
harness.check("related 卡不当锚点（锚点仍是 n2）",
              (chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT")) or {}).get("id") == n1,
              str(chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT"))))

print("⑨c created_at DESC：**先插入的那张**时间戳更新 → 仍选它（不是 id 最大那张）")
# ⚠️ 假固定的教训（审查 I3）：原夹具里「先插入的卡」同时也是「时间戳最新的卡」，
#    于是 `ORDER BY cn.created_at DESC` 与 `ORDER BY cn.id DESC` 选出同一行，
#    **钉不住哪怕一条**（实测 id DESC 变异 72/72 全绿）。假固定比没固定更糟。
# 现在故意让两者冲突：**id 更小**（先插入）的 cid_anchor 时间戳更新，
# id 更大的 cid_e1 更旧 → created_at DESC 选 cid_anchor(n2，有缺口)，
# id DESC 会选 cid_e1(e1，第一个兄弟，无前置) → 结果必须不同。
cid_e1 = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "反常积分主卡",
    "trigger_text": "看到 ∫1/x^p", "action": "先看 p",
})
store.link_card_node(conn, cid_e1, e1, role="primary")
conn.execute("UPDATE card_node SET created_at = '2099-01-02T00:00:00Z' WHERE card_id = ?", (cid_e1,))
conn.execute("UPDATE card_node SET created_at = '2099-01-05T00:00:00Z' WHERE card_id = ?", (cid_anchor,))
conn.commit()
harness.check("⑨c 夹具前提：cid_anchor 的 id 更小、时间戳更新（否则这条又成假固定）",
              cid_anchor < cid_e1, f"cid_anchor={cid_anchor} cid_e1={cid_e1}")
harness.check("created_at 最新的是先插入那张 → 选 n2 → 有缺口（不是 id 最大那张的 None）",
              (chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT")) or {}).get("id") == n1,
              str(chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT"))))

print("⑩ 产品路径（前端走 /stream）：stream 入口也要接前置")
import json as _json

# ⑨c 里额外插了一张 primary 卡（挂 e1）→ 删掉，只留锚点卡（挂 n2，「第一换元法」）
conn.execute("DELETE FROM card_node WHERE card_id = ?", (cid_e1,))
conn.execute("DELETE FROM card WHERE id = ?", (cid_e1,))
conn.execute("DELETE FROM card_node WHERE card_id = ?", (cid_related,))
conn.execute("DELETE FROM card WHERE id = ?", (cid_related,))
conn.commit()
harness.check("复位后锚点又回到 n2（有缺口）",
              (chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT")) or {}).get("id") == n1,
              str(chat_svc._prereq_for(conn, session_math, tutor.TutorState(phase="INIT"))))

_sid_stream = store.create_session(conn, mid, title="流式前置")
_session_stream = store.get_session(conn, _sid_stream)
harness.set_mock_response(
    settings, "chat",
    "【当前板块】换元\n【本步目标】直接积分\n【请执行】1. 套基本积分表\n【合格标准】你能积出 ∫x dx\n"
    "@@TUTOR action=plan step=1 goal=学会第一换元法",
)
with client.stream(
    "POST", f"/api/chat/{_sid_stream}/stream", json={"text": "我想学第一换元法", "extract": False}
) as _resp:
    harness.check("stream HTTP 200", _resp.status_code == 200, str(_resp.status_code))
    for _line in _resp.iter_lines():
        pass
_state_stream = tutor.fold(conn, _sid_stream)
harness.check("stream 入口也存下了原目标",
              _state_stream.original_goal == "学会第一换元法", str(_state_stream.original_goal))
harness.check("stream 入口把 node_id 切到前置", _state_stream.node_id == n1, str(_state_stream.node_id))
harness.check("stream 入口记了 prereq 事件",
              any(e["kind"] == "prereq" for e in _state_stream.events), str(_state_stream.events))
# 落库态（meta）里也要有：否则下一轮 fold 回来 goal 是旧的
_meta_stream = store.latest_tutor_meta(conn, _sid_stream)
harness.check("meta 里的 goal 已是补前置",
              "先把前置" in str((_meta_stream or {}).get("tutor", {}).get("goal")),
              str((_meta_stream or {}).get("tutor", {}).get("goal")))

print("⑪ stream 相位已 WAIT_FEEDBACK → 下一轮不再查前置（不会反复改目标）")
# ⚠️ 终审 F1/F3 之后本段改了两处夹具（断言口径不变，反而钉得更死）：
#   * 第二轮用 `plan step=1` 而不是 `step=2`：F1 规定「往前跳必须先有核查记录」，
#     这里第 1 步还没判过 → step=2 会被拦，本轮根本走不到「会不会再改目标」这件事上。
#   * `goal=学会第一换元法` 现在 == `original_goal` → F3 规定**不许写回**（写回会让
#     `restore_goal` 的「目标已恢复」守卫永假）。旧断言 `goal == 学会第一换元法`
#     恰恰固化了 F3 要修的那个 bug：模型每轮重述原目标就把「补前置」目标覆盖掉。
#     真正要测的是「相位闸：没有**第二次** prereq 改写」——改成数 prereq 事件。
harness.set_mock_response(
    settings, "chat",
    "【当前板块】换元\n【本步目标】凑微分\n【请执行】1. 换 u\n【合格标准】你能写出 du\n"
    "@@TUTOR action=plan step=1 goal=学会第一换元法",
)
with client.stream(
    "POST", f"/api/chat/{_sid_stream}/stream", json={"text": "接着来", "extract": False}
) as _resp2:
    for _line in _resp2.iter_lines():
        pass
_state_stream2 = tutor.fold(conn, _sid_stream)
harness.check("第二轮**没有**第二次 prereq 改写（相位闸：_prereq_for 回 None）",
              sum(1 for e in _state_stream2.events if e["kind"] == "prereq") == 1,
              str([e["kind"] for e in _state_stream2.events]))
harness.check("第二轮目标仍是「补前置」（没被模型重述的原目标覆盖，F3）",
              _state_stream2.goal == "先把前置「直接积分法」补上", str(_state_stream2.goal))
harness.check("第二轮 original_goal 仍留着（补前置过程中）",
              _state_stream2.original_goal == "学会第一换元法", str(_state_stream2.original_goal))

print("⑫ /turn 入口（`send_turn`）也接线：不只是 /stream")
_sid_turn = store.create_session(conn, mid, title="非流式前置")
harness.set_mock_response(
    settings, "chat",
    "【当前板块】换元\n【本步目标】直接积分\n【请执行】1. 套基本积分表\n【合格标准】你能积出 ∫x dx\n"
    "@@TUTOR action=plan step=1 goal=学会第一换元法",
)
_resp_turn = client.post(
    f"/api/chat/{_sid_turn}/turn", json={"text": "我想学第一换元法", "extract": False}
)
harness.check("⑫ /turn HTTP 200", _resp_turn.status_code == 200, str(_resp_turn.status_code))
_state_turn = tutor.fold(conn, _sid_turn)
harness.check("⑫ /turn 入口也存下了原目标",
              _state_turn.original_goal == "学会第一换元法", str(_state_turn.original_goal))
harness.check("⑫ /turn 入口把 node_id 切到前置", _state_turn.node_id == n1, str(_state_turn.node_id))
harness.check("⑫ /turn 入口记了 prereq 事件",
              any(e["kind"] == "prereq" for e in _state_turn.events), str(_state_turn.events))

conn.close()
sys.exit(harness.finish("m16_08_prereq"))
