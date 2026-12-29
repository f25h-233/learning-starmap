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
# 先切到**非默认**档再调 bypass：默认 medium 与 Decision 的默认值相同，
# 断言「strictness 来自配置」会恒真（把 bypass 改成不读 cfg 也全过）。
store.set_config(conn, gate.KEY_STRICTNESS, "tight")
d = gate.bypass(conn, "qa_mode")
harness.check("不拦", d.matched is False)
harness.check("reason=qa_mode", d.reason == "qa_mode", d.reason)
harness.check("qa_mode 在 REASONS 里", "qa_mode" in gate.REASONS, str(gate.REASONS))
harness.check("没有 cards", d.cards == [], str(d.cards))
harness.check("strictness 跟着配置走（tight，不是写死的默认）",
              d.strictness == "tight", d.strictness)
harness.check("node_cover 取 tight 档的覆盖阈值（不是 Decision 默认的 0.5）",
              d.node_cover == gate.STRICTNESS_LEVELS["tight"][0], str(d.node_cover))
harness.check("idf_floor 取 tight 档的 IDF 门槛（不是 Decision 默认的 2.0）",
              d.idf_floor == gate.STRICTNESS_LEVELS["tight"][1], str(d.idf_floor))
store.set_config(conn, gate.KEY_STRICTNESS, "medium")   # 复位，别污染后续段落

print("①b gate_uses 不把 qa_mode 算成「闸门跑过」")
sid1 = store.create_session(conn, mid, title="指标口径")
log_gate(sid1, "block", "blocked")
log_gate(sid1, "pass", "qa_mode")
log_gate(sid1, "pass", "qa_mode")
log_gate(sid1, "pass", "teach_mode")     # 教学档同答疑：绕行闸门，不计入 gate_uses
log_gate(sid1, "pass", "teach_mode")
summary = observe.summary(conn, mid)
harness.check("gate_uses 只数真判断过的行（1，不是 5）",
              summary["gate_uses"] == 1, str(summary["gate_uses"]))
harness.check("gate_blocks 仍是 1（语义不变）",
              summary["gate_blocks"] == 1, str(summary["gate_blocks"]))

print("② 档位接线：system 切换 / banner / 切档提示 / 状态机隔离")
sqa = store.create_session(conn, mid, title="答疑")
st = store.create_session(conn, mid, title="专家")

# 2.1 system prompt 切换（直调 build_messages）
msgs_qa = chat_svc.build_messages(conn, settings, sqa, "洛必达是啥", mode="qa")
harness.check("答疑档 system == chat_qa.md",
              msgs_qa[0]["content"] == prompts.load("chat_qa"),
              msgs_qa[0]["content"][:60])
msgs_t = chat_svc.build_messages(conn, settings, st, "洛必达是啥", mode="tutor")
harness.check("专家档 system == chat_system.md",
              msgs_t[0]["content"] == prompts.load("chat_system"),
              msgs_t[0]["content"][:60])

# 2.2 banner 在 user 正文，不在 system（GC27）；答疑档不注入状态块
body_qa = msgs_qa[-1]["content"]
harness.check("答疑正文含档位横幅", "【本轮档位】答疑" in body_qa, body_qa[:80])
harness.check("答疑档不因 banner 破 system 稳定性",
              "【本轮档位】" not in msgs_qa[0]["content"])
fake_block = "【当前板块】判型\n【本步目标】先代 0"
msgs_qa2 = chat_svc.build_messages(conn, settings, sqa, "再问一句",
                                   mode="qa", state_block=fake_block)
harness.check("答疑档即使传入状态块也不注入",
              "【当前板块】" not in msgs_qa2[-1]["content"], msgs_qa2[-1]["content"][:80])

# 2.2b 教学档：接线与答疑完全相同，唯一区别是提示词
msgs_teach = chat_svc.build_messages(conn, settings, sqa, "把洛必达再讲一遍", mode="teach")
harness.check("教学档 system == chat_teach.md",
              msgs_teach[0]["content"] == prompts.load("chat_teach"),
              msgs_teach[0]["content"][:60])
harness.check("教学档 system 与答疑不同（不是复制粘贴到同一个文件）",
              msgs_teach[0]["content"] != prompts.load("chat_qa"))
body_teach = msgs_teach[-1]["content"]
harness.check("教学正文含档位横幅", "【本轮档位】教学" in body_teach, body_teach[:80])
msgs_teach2 = chat_svc.build_messages(conn, settings, sqa, "再问一句",
                                      mode="teach", state_block=fake_block)
harness.check("教学档即使传入状态块也不注入",
              "【当前板块】" not in msgs_teach2[-1]["content"], msgs_teach2[-1]["content"][:80])
msgs_t2q = chat_svc.build_messages(conn, settings, st, "切过来",
                                   mode="teach", prev_mode="tutor")
harness.check("专家→教学注入一句「直接答」",
              "直接答" in msgs_t2q[-1]["content"], msgs_t2q[-1]["content"][:120])

# 2.3 专家档：状态块仍在最前，banner 紧随其后（保既有断言 startswith）
msgs_mix = chat_svc.build_messages(conn, settings, st, "这一轮的问题",
                                   mode="tutor", state_block=fake_block)
_bt = msgs_mix[-1]["content"]
harness.check("专家档状态块在最前", _bt.startswith("【当前板块】"), _bt[:60])
harness.check("专家档也有横幅", "【本轮档位】专家" in _bt, _bt[:120])

# 2.4 切档提示：只在 prev != this 时出现
msgs_sw = chat_svc.build_messages(conn, settings, st, "切过来",
                                  mode="qa", prev_mode="tutor")
harness.check("专家→答疑注入一句「直接答」",
              "直接答" in msgs_sw[-1]["content"], msgs_sw[-1]["content"][:120])
msgs_same = chat_svc.build_messages(conn, settings, st, "同档",
                                    mode="qa", prev_mode="qa")
harness.check("同档不注入切档句",
              "直接答" not in msgs_same[-1]["content"], msgs_same[-1]["content"][:120])

# 2.5 答疑轮不记失败、不动状态机（HTTP 级）
# ⚠️ 用**配置**切档：`TurnIn.mode` 到 T3 才加，请求体里多传的字段会被 Pydantic
#    静默忽略（传了等于没传），这里只验证「档位语义」，请求体级留 T3 自己验。
def _turn(sid, text, *, mode=None, reply="先判型再套公式。"):
    harness.set_mock_response(settings, "chat", reply)
    if mode:
        chatmode.set_mode(conn, mode)
    resp = client.post(f"/api/chat/{sid}/turn", json={"text": text, "extract": False})
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


STEP = ("【当前板块】判型\n【本步目标】先代 0\n【请执行】1. 代 0\n"
        "【合格标准】你说得出为什么\n@@TUTOR action=plan step=1")
_turn(st, "我想弄懂洛必达", reply=STEP)
before = tutor.fold(conn, st)
harness.check("专家档建了计划", before.phase == "WAIT_FEEDBACK", before.phase)
fails_before = dict(before.fails)
before_meta = store.latest_tutor_meta(conn, st)

# ⚠️ 区分力前置：这两句必须**真的**在零信息词表里。第一版用的是「我不会」「还是不懂」
#    ——实测 `is_no_info` 对两者都是 False，于是答疑轮即使误走教学链路，fails/phase/current
#    也全不变，下面三条断言是空的（审查抓到的真 Important）。
harness.check("「不行」在真实零信息词表里", tutor.is_no_info("不行"))
harness.check("「不会」在真实零信息词表里", tutor.is_no_info("不会"))

_turn(st, "不行", mode="qa")
_turn(st, "不会", mode="qa")
after = tutor.fold(conn, st)
harness.check("答疑轮不记失败", after.fails == fails_before, f"{after.fails} vs {fails_before}")
harness.check("答疑轮不动相位", after.phase == before.phase, after.phase)
harness.check("答疑轮不推进步号", after.current == before.current, str(after.current))
harness.check("答疑轮不新增 tutor 元数据行",
              (store.latest_tutor_meta(conn, st) or {}).get("message_id")
              == (before_meta or {}).get("message_id"),
              str(store.latest_tutor_meta(conn, st)))

_turn(st, "接着来", mode="tutor", reply="【核查结果】通过\n【原因】对\n@@TUTOR action=verify verdict=通过 evidence=user")
back = tutor.fold(conn, st)
harness.check("切回专家后计划还在（相位从 WAIT_FEEDBACK 前进到 VERIFY）",
              back.phase == "VERIFY" and back.current == 0, f"{back.phase}/{back.current}")

# 变异证明（不许省）：同一句「不行」在**专家档**必须真的记一次失败，否则上面
# 「答疑轮不记失败」仍然可能只是「这个词根本不会计数」。
# ⚠️ 与审查建议的一处偏差：新会话首轮是 INIT，`note_user_turn` 对 INIT 一律早退
#    （不计数）→ 只打一轮「不行」得 0，永远红。必须先建计划到 WAIT_FEEDBACK 再喂。
svar = store.create_session(conn, mid, title="零信息变异")
store.set_config(conn, "chat_mode", "tutor")
_turn(svar, "我想弄懂洛必达", reply=STEP)
harness.check("变异夹具相位在 WAIT_FEEDBACK", tutor.fold(conn, svar).phase == "WAIT_FEEDBACK",
              tutor.fold(conn, svar).phase)
_turn(svar, "不行", reply="再想想。")
harness.check("变异证明：「不行」在专家档真的记了一次失败",
              tutor.fold(conn, svar).fail_count() == 1, str(tutor.fold(conn, svar).fails))

# 2.6 meta：mode 只写 user 消息
rows = store.rows(conn, "SELECT role, meta_json FROM message WHERE session_id = ?", (st,))
user_modes = [json.loads(r["meta_json"]).get("mode")
              for r in rows if r["role"] == "user" and r["meta_json"]]
assistant_modes = [json.loads(r["meta_json"]).get("mode")
                   for r in rows if r["role"] == "assistant" and r["meta_json"]]
harness.check("user 消息记了 mode", "qa" in user_modes, str(user_modes))
harness.check("assistant 消息一个 mode 都没有",
              all(m is None for m in assistant_modes), str(assistant_modes))
harness.check("latest_user_mode 读得到最后一条",
              store.latest_user_mode(conn, st) == "tutor",
              str(store.latest_user_mode(conn, st)))

# 2.7 旧会话没有 mode 键 → None，不抛
sold = store.create_session(conn, mid, title="旧会话")
store.add_message(conn, sold, "user", "老消息")
harness.check("无 mode 键返回 None", store.latest_user_mode(conn, sold) is None)

# 2.8 闸门绕过且留痕（HTTP 级，答疑档）
# 同 2.5：用配置切档（T3 之前请求体里没有 mode 字段），跑完复位成 tutor，
# 否则 ③ 段开头「GET 返回 tutor」的断言会假红。
sgate = store.create_session(conn, mid, title="答疑闸门")
chatmode.set_mode(conn, chatmode.MODE_QA)
try:
    harness.set_mock_response(settings, "chat", "直接回答你。")
    client.post(f"/api/chat/{sgate}/turn", json={"text": "洛必达是什么", "extract": False})
finally:
    chatmode.set_mode(conn, chatmode.MODE_TUTOR)
grows = store.rows(conn, "SELECT decision, reason FROM gate_log WHERE session_id = ?", (sgate,))
harness.check("答疑轮写了 gate_log", len(grows) == 1, str(grows))
harness.check("decision=pass / reason=qa_mode",
              grows and grows[0]["decision"] == "pass" and grows[0]["reason"] == "qa_mode",
              str(grows))

# 2.9 教学档：与答疑同一条路，但 reason 必须分开记（否则 gate_uses 把教学轮
# 误算成「闸门跑过」，校准数据就废了）。同样跑完复位 tutor。
steach = store.create_session(conn, mid, title="教学闸门")
chatmode.set_mode(conn, chatmode.MODE_TEACH)
try:
    harness.set_mock_response(settings, "chat", "一步一步讲给你听。")
    client.post(f"/api/chat/{steach}/turn", json={"text": "洛必达怎么用", "extract": False})
finally:
    chatmode.set_mode(conn, chatmode.MODE_TUTOR)
trows = store.rows(conn, "SELECT decision, reason FROM gate_log WHERE session_id = ?", (steach,))
harness.check("教学轮写了 gate_log", len(trows) == 1, str(trows))
harness.check("decision=pass / reason=teach_mode（不是 qa_mode）",
              trows and trows[0]["decision"] == "pass" and trows[0]["reason"] == "teach_mode",
              str(trows))
tmeta = store.rows(conn, "SELECT meta_json FROM message WHERE session_id = ? AND role = 'user'",
                   (steach,))
harness.check("教学轮 user 消息记了 mode=teach",
              tmeta and '"mode": "teach"' in (tmeta[0]["meta_json"] or ""),
              str(tmeta)[:160])

print("③ 路由与请求体")
g = client.get("/api/config/chat_mode")
harness.check("GET 返回当前档位与可选值",
              g.status_code == 200 and g.json()["mode"] == "tutor"
              and g.json()["modes"] == ["qa", "teach", "tutor"], g.text[:200])
p = client.post("/api/config/chat_mode", json={"mode": "qa"})
harness.check("POST 切到答疑", p.status_code == 200 and p.json()["mode"] == "qa", p.text[:200])
harness.check("GET 读得到刚写进去的档位",
              client.get("/api/config/chat_mode").json()["mode"] == "qa")
bad = client.post("/api/config/chat_mode", json={"mode": "expert"})
harness.check("非法档位 400（写配置处不许静默）", bad.status_code == 400, bad.text[:200])
client.post("/api/config/chat_mode", json={"mode": "tutor"})

# 请求体带 mode：/turn 与 /stream 都生效（抓发给模型的 system）
sidp = store.create_session(conn, mid, title="请求带档位")
captured: list[list[dict]] = []
_orig = chat_svc.complete


def _cap(task, msgs, *args, **kwargs):
    captured.append(msgs)
    return _orig(task, msgs, *args, **kwargs)


chat_svc.complete = _cap
try:
    harness.set_mock_response(settings, "chat", "答。")
    client.post(f"/api/chat/{sidp}/turn",
                json={"text": "问一句", "extract": False, "mode": "qa"})
finally:
    chat_svc.complete = _orig
harness.check("/turn 的 mode 生效", captured and captured[0][0]["content"] == prompts.load("chat_qa"),
              str(len(captured)))

stream_cap: list[list[dict]] = []
_orig_stream = chat_svc.llm_stream


def _cap_stream(task, msgs, *args, **kwargs):
    stream_cap.append(msgs)
    yield {"content": "答。"}
    yield {"finish_reason": "stop"}


chat_svc.llm_stream = _cap_stream
try:
    with client.stream("POST", f"/api/chat/{sidp}/stream",
                       json={"text": "再问", "extract": False, "mode": "qa"}) as _r:
        _r.read()
finally:
    chat_svc.llm_stream = _orig_stream
harness.check("/stream 的 mode 生效",
              stream_cap and stream_cap[0][0]["content"] == prompts.load("chat_qa"),
              str(len(stream_cap)))

# T2 审查 concern①：`/stream` 是生产路径（前端只走它），答疑档的闸门旁路必须直接断言。
# 上一段 /turn（mode=qa）与这段 /stream（mode=qa）各写一行，共 2 行。
gqa = store.rows(conn, "SELECT decision, reason FROM gate_log WHERE session_id = ?", (sidp,))
harness.check("/stream 答疑档也绕过闸门且留痕（两轮 = 2 行 qa_mode）",
              len(gqa) == 2 and all(r["reason"] == "qa_mode" and r["decision"] == "pass" for r in gqa),
              str(gqa))

print("④ 前端：档位排存在、发请求带 mode、「引导」下拉退役")
ROOT = Path(__file__).resolve().parent.parent
CHAT_HTML = (ROOT / "templates" / "chat.html").read_text(encoding="utf-8")
APP_JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
harness.check("档位排有 qa / teach / tutor 三格",
              'data-mode="qa"' in CHAT_HTML and 'data-mode="teach"' in CHAT_HTML
              and 'data-mode="tutor"' in CHAT_HTML, "")
harness.check("档位排在 composer 里（输入框上方）",
              CHAT_HTML.index('id="mode-row"') > CHAT_HTML.index('id="composer"'), "")
harness.check("档位排不写在侧栏（「引导」下拉退役）",
              "setTutor" not in CHAT_HTML and "setTutor" not in APP_JS, "")
harness.check("app.js 有 setChatMode", "setChatMode" in APP_JS, "")
harness.check("发消息时带 mode", "mode: chatMode" in APP_JS, "")
harness.check("CSS 有档位排样式",
              ".mode-row" in CSS and ".mode-opt" in CSS, "")

sys.exit(harness.finish("mqa_01_mode"))
