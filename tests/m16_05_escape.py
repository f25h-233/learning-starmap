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
# ⚠️ 「落库了」不能只看 `is not None`：删掉 `_write_meta` 之后，fold 会落回**上一轮
#    plan 的那条消息**，`is not None` 仍然为真（实测过：这条是空守卫）。
#    真正的判据是「最新 meta 里是**新**相位」，而上一轮是 WAIT_FEEDBACK。
harness.check("落库的 meta 是**新**相位（不是上一轮 plan 的 WAIT_FEEDBACK）",
              (skip_row or {}).get("tutor", {}).get("phase") == "NEXT_STEP",
              str((skip_row or {}).get("tutor", {}).get("phase")))
harness.check("最新 meta 就是这次跳过写的那条消息",
              (skip_row or {}).get("message_id") == int(resp.json()["message_id"]),
              f"{ (skip_row or {}).get('message_id') } vs {resp.json().get('message_id')}")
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
# show_escape 也要两侧：WAIT_FEEDBACK 开着、COMPLETE 关着。
# 只测「有步骤时 true」的话，把字段写死成 True 也绿（审查实测）。
harness.check("WAIT_FEEDBACK 时 show_escape=True", info.get("show_escape") is True, str(info.get("show_escape")))
sid_done = fresh("完成后", fails=3)
_done_state = tutor.fold(conn, sid_done)
_done_state.phase = "COMPLETE"
store.add_message(conn, sid_done, "assistant", "（完成）", meta={"tutor": _done_state.dump()})
done_info = client.get(f"/api/chat/{sid_done}/tutor").json()
harness.check("COMPLETE 时 show_escape=False", done_info.get("show_escape") is False,
              str(done_info.get("show_escape")))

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
harness.check(".btn[hidden] 也有显式样式（.btn 是 inline-block，会盖掉 [hidden]）",
              ".tutor-escape .btn[hidden]" in CSS, "")

print("⑧b 出口条必须接进会话主链路（I2：只在首屏刷新 = 真实会话里根本没有这条）")
# 反例（T4 同型回归）：`bindTutorEscape` 只在首屏跑一次。用户聊到第 3 次失败、
# 服务端已算出 at_threshold=true，但条子不在页面上——功能在真实会话里不存在。
#
# ⚠️ 不能用「从 done 起往后 N 个字符」做探针——那是**文本窗口，不是分支作用域**。
#    复审实测：把 `refreshTutorEscape(...)` 挪进紧随其后的 error 分支，窗口里仍有这串字，
#    全绿。真正的分支边界是 `done` 起点到 `error` 起点之间。
_done_idx = APP_JS.index("evt.type === 'done'") if "evt.type === 'done'" in APP_JS else -1
_err_idx = APP_JS.index("evt.type === 'error'", _done_idx) if _done_idx >= 0 else -1
harness.check("done / error 两个分支标记都在（否则下面的切片没有意义）",
              _done_idx >= 0 and _err_idx > _done_idx, f"{_done_idx} / {_err_idx}")
_done_body = APP_JS[_done_idx:_err_idx] if _done_idx >= 0 and _err_idx > _done_idx else ""
harness.check("stream 的 done 分支体里会刷新出口条",
              "refreshTutorEscape(" in _done_body,
              "done 分支作用域内没有刷新调用")
# 反向：error 分支里不该有它（防止「挪进 error 也算数」那种假绿）。
_err_body = APP_JS[_err_idx:_err_idx + 400] if _err_idx >= 0 else ""
harness.check("刷新调用没有被挪进 error 分支",
              "refreshTutorEscape(" not in _err_body, _err_body[:160])
# 首屏那次也要在（否则打开一个已经到阈值/已暂停的会话，条子要等发了消息才出现）。
_bind_body = APP_JS.split("function bindTutorEscape")[1].split("\n}\n")[0] \
    if "function bindTutorEscape" in APP_JS else ""
harness.check("bindTutorEscape 自己也刷新一次（首屏）",
              "refreshTutorEscape(" in _bind_body, _bind_body[-200:])

print("⑧b2 真跑 refreshTutorEscape（字符串探针测不到语义，审查的变异 E 全绿过）")
# 审查的变异 E（`const paused = false`）让原来的字符串探针全部保持绿色——
# 「data.paused」这个词出现在任何地方都能过。这里用 node + 最小 DOM 真跑一次函数，
# 断言的是**行为**：暂停时只有 resume 可见、文案是「继续」那一句。
_PROBE = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
const payload = JSON.parse(process.argv[3] || '{}');
function el(id) {
  return { id, hidden: false, textContent: '', dataset: {}, style: {},
    classList: { toggle() {}, add() {}, remove() {} },
    querySelectorAll: () => [], querySelector: () => null,
    addEventListener() {}, appendChild() {}, remove() {} };
}
const els = {};
for (const id of ['tutor-escape','tutor-escape-head','composer','image-input',
                  'composer-thumbs','send-btn','messages','hint']) els[id] = el(id);
const btns = ['skip','pause','resume','retarget'].map((a) => {
  const b = el('btn-' + a); b.dataset.escape = a; b.hidden = (a === 'resume'); return b;
});
els['tutor-escape'].querySelectorAll = (s) => (s === 'button[data-escape]' ? btns : []);
const sb = { console, setTimeout, clearTimeout, setInterval, clearInterval,
  TextDecoder, URL, Promise,
  fetch: async () => ({ ok: true, status: 200, json: async () => payload }),
  document: { addEventListener() {}, getElementById: (i) => els[i] || null,
    querySelectorAll: () => [], querySelector: () => null,
    createElement: () => el('x'), body: el('body') },
  navigator: {}, location: { reload() {} } };
sb.window = { addEventListener() {}, location: { reload() {} }, document: sb.document };
sb.globalThis = sb;
vm.createContext(sb); vm.runInContext(src, sb);
(async () => {
  await sb.refreshTutorEscape(1);
  const out = { boxHidden: !!els['tutor-escape'].hidden,
    head: els['tutor-escape-head'].textContent, buttons: {} };
  for (const b of btns) out.buttons[b.dataset.escape] = !!b.hidden;
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stdout.write(JSON.stringify({ error: String(e && e.message || e) })); });
"""
import json as _json
import shutil as _shutil
import subprocess as _sp
import tempfile as _tmp

# ⚠️ 缺 node 时**不许整崩**：那会让后面的断言一条都跑不到（ASSERT FAIL 和 CRASH 是两回事）。
NODE = _shutil.which("node")
if NODE is None:
    print("  [SKIP] 本机没有 node，⑧b2 的 JS 行为探针与语法检查跳过（不算失败）")

_probe_path = Path(_tmp.mkdtemp(prefix="t5probe-")) / "probe.js"
_probe_path.write_text(_PROBE, encoding="utf-8")


def _run_probe(payload: dict) -> dict:
    if NODE is None:
        return {}
    try:
        out = _sp.run(
            [NODE, str(_probe_path), str(ROOT / "static" / "app.js"), _json.dumps(payload)],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
    except (_sp.TimeoutExpired, OSError):
        return {}
    try:
        return _json.loads(out.stdout or "{}")
    except Exception:
        return {"error": (out.stdout or "") + (out.stderr or "")[:300]}


# ⚠️ 夹具必须照**真实服务端**的返回造：PAUSED 时 `show_escape` 是 **False**
#    （`state.phase in ("WAIT_FEEDBACK","DEGRADED")`），只有 `paused` 为 True。
#    第一版这里给了 show_escape=True，导致「暂停时不许把整条藏掉」根本测不到
#    （变异 H 实测仍绿）——夹具不真实，断言就是空的。
if NODE is None:
    # 没有 node 就没有行为探针可言——但也**不许**把它算成「通过」之外的任何状态：
    # 这几条断言在本机不可判定，跳过并明说（不伪造绿）。
    print("  [SKIP] ⑧b2 全部（没有 node）")
else:
    _paused_view = _run_probe({"enabled": True, "show_escape": False,
                               "at_threshold": True, "paused": True})
    harness.check("暂停态：条子可见（H 的回归闸）", _paused_view.get("boxHidden") is False,
                  str(_paused_view)[:200])
    harness.check("暂停态：只露 resume",
                  _paused_view.get("buttons") == {"skip": True, "pause": True,
                                                  "resume": False, "retarget": True},
                  str(_paused_view.get("buttons")))
    harness.check("暂停态：文案让人知道点「继续」", "继续" in str(_paused_view.get("head")),
                  str(_paused_view.get("head")))
    _normal_view = _run_probe({"enabled": True, "show_escape": True,
                               "at_threshold": True, "paused": False})
    harness.check("非暂停态：跳过/暂停/换目标可见、resume 藏起来",
                  _normal_view.get("buttons") == {"skip": False, "pause": False,
                                                  "resume": True, "retarget": False},
                  str(_normal_view.get("buttons")))
    harness.check("到阈值时文案提示换出口", "换个出口" in str(_normal_view.get("head")),
                  str(_normal_view.get("head")))
    _off_view = _run_probe({"enabled": False})
    harness.check("引导关掉：整条藏掉", _off_view.get("boxHidden") is True, str(_off_view)[:150])

# 语法检查：node 在就用它（capture + timeout），不在就明说跳过——**不许未捕获崩掉**。
if NODE is None:
    print("  [SKIP] app.js 语法检查（没有 node）")
else:
    try:
        _syn = _sp.run([NODE, "--check", str(ROOT / "static" / "app.js")],
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
        harness.check("app.js 语法正确", _syn.returncode == 0, (_syn.stderr or "")[:200])
    except (_sp.TimeoutExpired, OSError) as exc:
        harness.check("app.js 语法检查没超时/没崩", False, str(exc)[:200])

print("⑧c 状态块渲染**当前目标**（I1：换完目标模型看不到）")
_goal_state = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    goal="先把导数定义弄懂",
    original_goal="弄懂洛必达",
    steps=[tutor.Step(section="判型", goal="先判型", action="1. 代 0", standard="你能说出为什么")],
    current=0,
)
_goal_block = tutor.render_state(_goal_state, cfg)
harness.check("状态块里有【当前目标】且是新目标",
              "【当前目标】先把导数定义弄懂" in _goal_block, _goal_block[:220])
# 「永不裁」的**唯一**机制是「标签不在 TRIM_ORDER 里」——`render_state` 只按
# TRIM_ORDER 删行，NEVER_TRIM 那个常量从未被读过（复审核实，已删）。
# 所以这里断言的是机制本身，不是那个装饰性的常量名。
harness.check("goal 标签不在可裁白名单里（这是「永不裁」的唯一实现）",
              "goal" not in tutor.TRIM_ORDER, str(tutor.TRIM_ORDER))
_goal_tags = {tag for tag, text in tutor._state_lines(_goal_state, cfg)
              if text.startswith("【当前目标】")}
harness.check("【当前目标】用的是 goal 标签", _goal_tags == {"goal"}, str(_goal_tags))
# 超预算时当前目标也得活着（关键行的机械保证）。
_huge = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    goal="先把导数定义弄懂",
    steps=[tutor.Step(section="换元", action="动" * 400, standard="你能写出 du=dx")],
    events=[{"kind": "skip", "step": "换元#1", "reason": "很长" * 300}],
    research={"换元#1": 3},
)
_bl = tutor.render_state(_huge, cfg)
harness.check("超预算夹具真的超了（否则下一条是空的）",
              len("\n".join(t for _, t in tutor._state_lines(_huge, cfg))) > 600, "")
harness.check("裁完【当前目标】仍在", "【当前目标】先把导数定义弄懂" in _bl, _bl[:200])
# ⚠️ 上一条测不出「goal 被塞进 TRIM_ORDER」——夹具里删掉 research 就已经够短了，
#    裁剪循环在轮到 goal 之前就 break 了（变异实测：把 goal 加进 TRIM_ORDER 仍绿）。
#    真守卫：造一个**只有 goal 可裁**的夹具（没有 research/back/skip/evidence/prereq），
#    断言它超预算、且裁完之后【当前目标】还在——若 goal 进了白名单，它一定被删。
_goal_only = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    goal="先把导数定义弄懂",
    steps=[tutor.Step(section="换元", action="动" * 700, standard="你能写出 du=dx")],
)
_go_lines = "\n".join(t for _, t in tutor._state_lines(_goal_only, cfg))
harness.check("goal-only 夹具确实超预算", len(_go_lines) > 600, f"len={len(_go_lines)}")
harness.check("没有可裁行时宁可超预算，也不丢【当前目标】",
              "【当前目标】先把导数定义弄懂" in tutor.render_state(_goal_only, cfg),
              tutor.render_state(_goal_only, cfg)[:200])

print("⑧d 出口消息也进向量索引（I3：第三个入口漏了 index_message）")
from app.services import indexer as indexer_svc

_idx: list[int] = []
_real_index = indexer_svc.index_message
# chat.py 里是 `from . import indexer` → 调用点解析的是**模块对象**的属性，
# 所以 patch `indexer_svc.index_message` 就能抓到（send_turn / stream_turn 同一条路）。
indexer_svc.index_message = lambda *a, **k: _idx.append(int(a[2]["id"])) or _real_index(*a, **k)
try:
    sid_i = fresh("出口索引")
    ri = client.post(f"/api/chat/{sid_i}/tutor/skip", json={"reason": "索引我"})
    harness.check("出口 200", ri.status_code == 200, ri.text[:150])
    harness.check("出口消息被 index_message 收到",
                  int(ri.json()["message_id"]) in _idx,
                  f"idx={_idx} mid={ri.json().get('message_id')}")
finally:
    indexer_svc.index_message = _real_index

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
    # ⚠️ 必须断言这次 POST **真的成功**：只断言 hits==[] 的话，把出口路径整个
    #    改成一进来就抛错，hits 当然还是空（实测：审查把桩换成抛错桩，这条仍绿）。
    ok9 = client.post(f"/api/chat/{sid}/tutor/pause", json={})
    harness.check("⑨ 那次出口本身成功（否则「零模型调用」是空的）",
                  ok9.status_code == 200, f"{ok9.status_code} {ok9.text[:120]}")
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
