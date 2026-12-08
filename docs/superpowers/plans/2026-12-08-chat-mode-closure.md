# 聊天档位（答疑 / 专家）收口 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 2026-12-04 落了一半的「答疑 / 专家」双档位做完——补上 `gate.bypass`、把 `mode` 打通 `send_turn → build_messages → stream_turn → 前端`、加档位路由与界面排、修好被它弄红的 7 处旧断言，并退役侧栏「引导」下拉与 `chat_system_min.md`。

**Architecture:** 真相源是 `app_config.chat_mode`（`qa` | `tutor`），由 `app/services/chatmode.py` 独占读写；`tutor.get_enabled()/set_enabled()` 保留为薄转发以兼容旧调用点。档位是**每轮**的事：请求体带 `mode` 就用它，不带读配置。答疑轮整条绕过教学链路（`tutor.fold` / `render_state` / `apply_actions` / `persist` 一个都不调），但仍写一行 `gate_log(reason='qa_mode')` 留痕。

**Tech Stack:** Python 3.14 / FastAPI / SQLite / Jinja2 / 原生 JS（无构建步骤）

**Spec:** `docs/superpowers/specs/2026-12-04-chat-mode-design.md`

## Global Constraints

- `Mode: pipeline`（任务共享 `chat.py` / `main.py` / `app.js`，wave 会连续撞文件）。
- 提示词两份**完全独立**，不抽公共片段：`app/prompts/chat_qa.md`（答疑）/ `app/prompts/chat_system.md`（专家，逐字不动）。
- GC27：一切每轮不同的东西（状态块、档位横幅、切档提示）拼进 **user 消息正文**，绝不进 system（system 必须逐字稳定，GC5：缓存命中与未命中的价差 50 倍以上）。
- GC28：非法配置必须报出来，不许静默回落——但**聊天入口的 `mode` 参数例外**（`chatmode.resolve` 对非法值回落默认，理由：前端 bug 不该让用户发不出话）。
- meta 里记录档位的键**只能叫 `mode`**，且**只许写 user 消息**：`store.latest_tutor_meta` 用 `LIKE '%"tutor"%'` 子串匹配，assistant meta 里出现 `"tutor"` 这个**值**同样会误命中 → 水位线跳到没有 tutor 状态的消息上 → 计划静默回 INIT。
- `gate.REASONS` 是封闭枚举；工单内新增 `qa_mode` 值，DB 不加 CHECK（GC15）。
- 测试入口一律 `.venv/Scripts/python.exe tests/<file>.py`；新套件必须以 `m` 开头。
- 每任务独立 commit；commit 消息用 `feat(chatmode):` / `fix(chatmode):` / `test(chatmode):` 前缀。
- 逃逸舱：若断言数字/测试顺序与实现不符，按实际修正并报告；**若需求自相矛盾或无法同时满足 → 停下报告，不许挑一半照做。**

## Review Focus

1. **专家 → 答疑 → 专家来回切时，历史污染**：答疑轮正文注入「【本轮档位】答疑。历史里的六段格式和 @@TUTOR 是专家模式留下的，不沿用、不打标记。」；切回专家那轮注入「回到第 N 步「板块」，接着核查。」——两层都在 user 正文（GC27）。测试：T2 的切档提示断言。
2. **答疑轮的「我不会」不记失败，但切回专家后失败计数仍是 0**：计划原封挂着，学生真卡住的风险由「闸门在专家档才拦」承担。测试：T2「答疑轮不动 tutor 状态」。
3. **前端旧缓存发来非法 `mode`（如 `'expert'`）**：`resolve` 静默回落默认档，不发不出消息；`POST /api/config/chat_mode` 则必须 400（写配置的地方不许静默）。测试：T2 的 `resolve` 回落 + T3 的 400。
4. **升级前的旧会话没有 `mode` 键**：`latest_user_mode` 返回 `None` → 不注入切档提示，不报错。测试：T2「旧会话无 mode 时不抛」。
5. **答疑档每轮写一行 `gate_log`，`gate_uses` 必须排除它**：否则「闸门有没有在跑」这个指标被答疑轮灌水失真。测试：T1 的 `gate_uses` 断言。

---

## File Structure

| 文件 | 变化 | 责任 |
|---|---|---|
| `app/services/gate.py` | 改 | `REASONS` 加 `qa_mode`；新增 `bypass(conn, reason)` |
| `app/services/observe.py` | 改 | `gate_uses` 排除 `qa_mode` 行 |
| `app/services/chatmode.py` | 改 | 新增 `plan_position_meta(tutor_dict)` |
| `app/store.py` | 改 | 新增 `latest_user_mode(conn, session_id)` |
| `app/services/chat.py` | 改 | `build_messages` / `send_turn` / `stream_turn` 接档位；banner 与切档提示注入；user meta 落 `mode` |
| `app/main.py` | 改 | `TurnIn.mode`、`ChatModeIn`、`/api/config/chat_mode` 两路由、两处调用传 `mode`、`page_ctx` 加 `chat_mode` |
| `templates/chat.html` | 改 | 删「引导」下拉；composer 内加档位排 |
| `static/app.js` | 改 | `chatMode` 全局 + `setChatMode()`；`stream()` body 带 `mode`；删 `setTutor()` |
| `static/app.css` | 改 | `.mode-row` / `.mode-opt` 样式 |
| `app/prompts/chat_system_min.md` | 删 | 无消费者（T5 清完后确认） |
| `README.md` | 改 | 「引导模式（M1.6）」节改写（**标题保留**，`m16_12` ⑭ 依赖它） |
| `tests/mqa_01_mode.py` | 新 | 本轮全套新断言（T1 建骨架，T2–T4 追加） |
| `tests/m16_01_persona.py` | 改 | 删 `chat_system_min` 依赖 |
| `tests/m16_04_state_block.py` | 改 | ⑥ 的「旧人设」探针换成答疑人设 |
| `tests/m16_12_e2e.py` | 改 | 119–120 与 ⑫ 的 `forged` 断言 |

---

### Task 1: 闸门旁路 + 指标口径

**Files:**
- Modify: `app/services/gate.py`（`REASONS` 元组、文件末尾新增 `bypass`）
- Modify: `app/services/observe.py:158`（`gate_uses` 查询）
- Test: `tests/mqa_01_mode.py`（新建骨架 + 本节断言）

**Interfaces:**
- Consumes: `gate.Decision`（frozen dataclass，`matched`/`reason` 必填，其余有默认值）、`gate.load_config(conn) -> (GateConfig, list[str])`、`observe.summary(conn, subject_id) -> dict`
- Produces: `gate.bypass(conn, reason: str = "qa_mode") -> Decision`（`matched=False`）；`gate.REASONS` 含 `"qa_mode"`；`observe.summary()["gate_uses"]` 不含 `qa_mode` 行

- [ ] **Step 1: 写失败测试（mqa_01 骨架 + 本节）**

`tests/mqa_01_mode.py` 是新文件，T2–T4 往同一个文件追加段落。骨架照 `tests/m16_12_e2e.py` 的开头写法：

```python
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
d = gate.bypass(conn, "qa_mode")
harness.check("不拦", d.matched is False)
harness.check("reason=qa_mode", d.reason == "qa_mode", d.reason)
harness.check("qa_mode 在 REASONS 里", "qa_mode" in gate.REASONS, str(gate.REASONS))
harness.check("没有 cards", d.cards == [], str(d.cards))
harness.check("strictness 来自真实配置（不是写死的默认）",
              d.strictness == gate.load_config(conn)[0].strictness, d.strictness)

print("①b gate_uses 不把 qa_mode 算成「闸门跑过」")
sid1 = store.create_session(conn, mid, title="指标口径")
log_gate(sid1, "block", "blocked")
log_gate(sid1, "pass", "qa_mode")
log_gate(sid1, "pass", "qa_mode")
summary = observe.summary(conn, mid)
harness.check("gate_uses 只数真判断过的行（1，不是 3）",
              summary["gate_uses"] == 1, str(summary["gate_uses"]))
harness.check("gate_blocks 仍是 1（语义不变）",
              summary["gate_blocks"] == 1, str(summary["gate_blocks"]))

sys.exit(harness.finish("mqa_01_mode"))
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: `AttributeError: module 'app.services.gate' has no attribute 'bypass'`

- [ ] **Step 3: 实现 `gate.bypass` 与 `REASONS` 新值**

`app/services/gate.py` 的 `REASONS` 元组末尾加 `"qa_mode"`（与 `no_nodes` 并列）；文件里 `_pass` 之后新增：

```python
def bypass(conn, reason: str = "qa_mode") -> Decision:
    """构造一个「这一轮不走闸门」的决策，但仍交给 `record()` 留痕。

    答疑档用它：`decide()` 一次都不调（它要读节点表、算 IDF，对答疑轮是无意义
    开销），但 `record()` 照写一行 pass —— 复盘时能看见「这一轮是答疑档，
    不是闸门漏判」。`strictness` 读真实配置，让留痕记录的是当时实际生效的档。
    """
    cfg, _ = load_config(conn)
    return Decision(
        matched=False, reason=reason, node_cover=cfg.node_cover,
        idf_floor=cfg.idf_floor, strictness=cfg.strictness,
    )
```

`app/services/observe.py` 的 `gate_uses` 查询改为（**只改这一行**）：

```python
    gate_uses = int(scalar(
        conn,
        "SELECT COUNT(*) FROM gate_log WHERE COALESCE(reason, '') <> 'qa_mode'" + ev_clause,
        ev_params, 0))
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: `全部通过：mqa_01_mode`

- [ ] **Step 5: 回归 m2g 三件与 m16_06（闸门既有断言不许动）**

Run: `for f in m2g_01_match m2g_03_record m2g_07_metrics m16_06_gate; do .venv/Scripts/python.exe tests/$f.py || echo "RED $f"; done`
Expected: 四个都 `全部通过`

- [ ] **Step 6: Commit**

```bash
git add app/services/gate.py app/services/observe.py tests/mqa_01_mode.py
git commit -m "feat(chatmode): gate.bypass + gate_uses 排除 qa_mode 留痕"
```

---

### Task 2: 档位接线（banner / 切档提示 / prev_mode / store）

**Files:**
- Modify: `app/services/chatmode.py`（新增 `plan_position_meta`）
- Modify: `app/store.py`（新增 `latest_user_mode`，放在 `latest_tutor_meta` 之前）
- Modify: `app/services/chat.py`（`build_messages` 签名与正文拼接；`send_turn` / `stream_turn` 两处）
- Test: `tests/mqa_01_mode.py`（追加 ② 段）

**Interfaces:**
- Consumes: `chatmode.resolve(conn, requested) -> str`、`chatmode.banner(mode) -> str`、`chatmode.switch_note(src, dst, *, has_plan, step, total, section) -> str`、`chatmode.mark_mode(meta, mode) -> dict`、`store.latest_tutor_meta(conn, sid) -> {"message_id": int, "tutor": dict|None} | None`、`gate.bypass(conn, reason) -> Decision`（T1）
- ⚠️ **本任务的 HTTP 级测试用 `store.set_config(conn, chatmode.KEY_MODE, ...)` 切档，不在请求体里传 `mode`**——`TurnIn.mode` 到 T3 才加，Pydantic 会静默忽略多余字段，传了等于没传。
- Produces: `chatmode.plan_position_meta(tutor: dict | None) -> {"has_plan": bool, "step": int, "total": int, "section": str}`；`store.latest_user_mode(conn, session_id) -> str | None`；`chat.build_messages(..., *, mode=None, prev_mode=None, state_block="", image_parts=None)`；user 消息 meta 形如 `{"mode": "qa"}`

- [ ] **Step 1: 写失败测试（mqa_01 追加 ② 段，插在 `sys.exit` 之前）**

```python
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

_turn(st, "我不会", mode="qa")
_turn(st, "还是不懂", mode="qa")
after = tutor.fold(conn, st)
harness.check("答疑轮不记失败", after.fails == fails_before, f"{after.fails} vs {fails_before}")
harness.check("答疑轮不动相位", after.phase == before.phase, after.phase)
harness.check("答疑轮不推进步号", after.current == before.current, str(after.current))

_turn(st, "接着来", mode="tutor", reply="【核查结果】通过\n【原因】对\n@@TUTOR action=verify verdict=通过 evidence=user")
back = tutor.fold(conn, st)
harness.check("切回专家后计划还在（相位从 WAIT_FEEDBACK 前进到 VERIFY）",
              back.phase == "VERIFY" and back.current == 0, f"{back.phase}/{back.current}")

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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: ② 段首条即失败——`TypeError: build_messages() got an unexpected keyword argument 'mode'` 或 system 仍是 `chat_system`。

- [ ] **Step 3: 实现**

`app/services/chatmode.py` 末尾新增：

```python
def plan_position_meta(tutor: dict | None) -> dict:
    """从 meta 里的 `tutor` dump 算「有没有活计划、在第几步」。

    与 `tutor.plan_position(state)` 的区别：**不构造 TutorState**。答疑轮的隔离
    清单禁止把 tutor 模块拉进答疑路径，而 meta 里的 dict 已经是 dump 过的状态，
    读字段就够（`steps` / `current` / `phase` 的形状由 `TutorState.dump` 保证）。
    """
    raw = tutor or {}
    steps = raw.get("steps") or []
    total = len(steps)
    phase = str(raw.get("phase") or "INIT")
    alive = total > 0 and phase != "COMPLETE"
    current = int(raw.get("current") or 0)
    section = ""
    if alive and 0 <= current < total:
        section = str((steps[current] or {}).get("section") or "")
    return {
        "has_plan": alive,
        "step": current + 1 if total else 0,
        "total": total,
        "section": section,
    }
```

`app/store.py` 在 `latest_tutor_meta` 之前新增：

```python
def latest_user_mode(conn, session_id: int) -> str | None:
    """这一场最近一条 user 消息上记的档位；没有返回 None。

    ⚠️ 只查 **user** 消息。`latest_tutor_meta` 用 `LIKE '%"tutor"%'` 子串匹配，
    把 `{"mode": "tutor"}` 写进 assistant meta 会让**值**里的 "tutor" 被误命中，
    水位线跳到没有教学状态的消息上 → 计划静默回 INIT。
    """
    row = one(
        conn,
        "SELECT meta_json FROM message WHERE session_id = ? AND role = 'user' "
        "  AND meta_json IS NOT NULL ORDER BY id DESC LIMIT 1",
        (session_id,),
    )
    if row is None:
        return None
    try:
        meta = json.loads(row.get("meta_json") or "{}")
    except Exception:
        return None
    mode = meta.get("mode") if isinstance(meta, dict) else None
    return mode if isinstance(mode, str) and mode else None
```

`app/services/chat.py` 的 `build_messages`：签名加 `prev_mode: str | None = None`；正文拼接段替换为：

```python
    # 档位横幅（GC27：拼进 user 正文，绝不进 system）。顺序固定为
    # **状态块 → 横幅 → 用户正文**：既有的四条断言以「【当前板块】」开头
    # （m16_04 ⑤/⑪/⑪b、m16_12 ⑦），横幅放后面它们全部保持绿。
    banner = chatmode.banner(mode)
    if prev_mode and prev_mode != mode:
        row = store.latest_tutor_meta(conn, session_id) or {}
        note = chatmode.switch_note(prev_mode, mode, **chatmode.plan_position_meta(row.get("tutor")))
        if note:
            banner = banner + "\n" + note
    head = "\n\n".join(part for part in (state_block, banner) if part)
    body = (head + "\n\n" + text).strip() if head else text
```

`send_turn`：`mode = chatmode.resolve(conn, mode)` 之后、**任何 add_message 之前**加：

```python
    prev_mode = store.latest_user_mode(conn, session_id)
```

两处 `store.add_message(conn, session_id, "user", ...)` 都补 `meta=chatmode.mark_mode(None, mode)`；`build_messages(...)` 调用补 `mode=mode, prev_mode=prev_mode`。

⚠️ 12-04 半成品在 `send_turn` 里写的是 `gate_svc.bypass("qa_mode")`——`reason` 被当成了 `conn`。改成 `gate_svc.bypass(conn, "qa_mode")`（T1 的签名是 `bypass(conn, reason)`）。

⚠️ **`send_turn` / `stream_turn` 里所有「这一轮走不走教学链路」的分支，判据一律从 `cfg.enabled` 换成 `mode == chatmode.MODE_TUTOR`**（`cfg` 只继续供阈值/预算参数）。不换的后果：请求带 `mode="qa"` 而库里配置仍是 `tutor` 时，`cfg.enabled` 为 True → `note_user_turn` 照样跑 → 「我不会」被记失败，隔离清单当场失效。

`send_turn` 的这段：

```python
    cfg, _errors = tutor.load_config(conn)
    is_tutor = mode == chatmode.MODE_TUTOR
    state = tutor.fold(conn, session_id) if is_tutor else tutor.TutorState()
    if is_tutor:
        state = tutor.note_user_turn(state, text, has_images=bool(llm_parts))
        state_block = tutor.render_state(state, cfg)
    else:
        state_block = ""
```

后面 `if cfg.enabled:`（包住 `apply_actions` / `persist` 与带 tutor meta 的 assistant 落库那一整块）→ `if is_tutor:`。

`stream_turn` 同形三处：`is_tutor = mode == chatmode.MODE_TUTOR` 紧随 `mode = chatmode.resolve(...)`；状态块分支 `if cfg.enabled:` → `if is_tutor:`；`apply_actions` 分支 `if cfg.enabled:` → `if is_tutor:`；落库正文 `(clean or raw) if cfg.enabled else raw` → `(clean or raw) if is_tutor else raw`。

`stream_turn`：签名加 `mode: str | None = None`；函数体开头 `mode = chatmode.resolve(conn, mode)`；`prev_mode = store.latest_user_mode(conn, session_id)` 放在闸门判断**之前**；闸门段改为：

```python
    gate_decision = None
    if mode == chatmode.MODE_QA:
        gate_decision = gate_svc.bypass(conn, "qa_mode")
    elif _gate_enabled(conn):
        gate_decision = gate_svc.decide(
            conn, session_id, text, has_images=bool(llm_parts)
        )
```

两处 user `add_message` 补 `meta=chatmode.mark_mode(None, mode)`；`build_messages(...)` 补 `mode=mode, prev_mode=prev_mode`。

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: `全部通过：mqa_01_mode`

- [ ] **Step 5: 回归受影响的既有套件（m16_13 ⑦ 从此不再崩）**

Run: `for f in m16_04_state_block m16_13_history_images m2g_04_wire; do .venv/Scripts/python.exe tests/$f.py || echo "RED $f"; done`
Expected: `m16_13` 与 `m2g_04` 全绿；`m16_04` 只剩 ⑥「system 是旧人设」一条红（T5 改写），其余全绿。

- [ ] **Step 6: Commit**

```bash
git add app/services/chatmode.py app/store.py app/services/chat.py tests/mqa_01_mode.py
git commit -m "feat(chatmode): 档位接线——banner/切档提示/prev_mode/答疑闸门旁路"
```

---

### Task 3: 配置路由 + 请求体带 mode

**Files:**
- Modify: `app/main.py`（`TurnIn`、`ChatModeIn`、两处调用、两路由、`page_ctx`）
- Test: `tests/mqa_01_mode.py`（追加 ③ 段）

**Interfaces:**
- Consumes: `chatmode.get_mode(conn) -> str`、`chatmode.set_mode(conn, mode) -> str`（非法值抛 `ValueError`）、`chat.send_turn(..., mode=...)`、`chat.stream_turn(..., mode=...)`（T2）
- Produces: `GET /api/config/chat_mode -> {"mode": str, "modes": ["qa", "tutor"]}`；`POST /api/config/chat_mode {"mode": str} -> {"mode": str}`（非法 400）；`TurnIn.mode: str | None`；`page_ctx` 新增 `chat_mode`

- [ ] **Step 1: 写失败测试（mqa_01 追加 ③ 段）**

```python
print("③ 路由与请求体")
g = client.get("/api/config/chat_mode")
harness.check("GET 返回当前档位与可选值",
              g.status_code == 200 and g.json()["mode"] == "tutor"
              and g.json()["modes"] == ["qa", "tutor"], g.text[:200])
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
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: ③ 段首条 `AssertionError`（`/api/config/chat_mode` 404）。

- [ ] **Step 3: 实现**

`app/main.py` 顶部 import 区加 `from .services import chatmode as chatmode_svc`。`TurnIn` 加字段：

```python
class TurnIn(BaseModel):
    text: str = ""
    extract: bool = True
    mode: str | None = None
    image_paths: list[str] = Field(default_factory=list)


# ⚠️ 与 TutorIn 同理：必须在模块级（PEP 563 下函数内定义的模型拿不到注解）。
class ChatModeIn(BaseModel):
    mode: str
```

`/api/config/tutor` 路由之后新增两条：

```python
    @app.get("/api/config/chat_mode")
    def api_get_chat_mode(conn=Depends(get_conn)):
        return {"mode": chatmode_svc.get_mode(conn), "modes": list(chatmode_svc.MODES)}

    @app.post("/api/config/chat_mode")
    def api_set_chat_mode(payload: ChatModeIn, conn=Depends(get_conn)):
        try:
            return {"mode": chatmode_svc.set_mode(conn, payload.mode)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
```

两处调用补 `mode=payload.mode`：`chat_svc.send_turn(..., image_paths=payload.image_paths or None, mode=payload.mode)`、`chat_svc.stream_turn(..., image_paths=payload.image_paths or None, mode=payload.mode)`。

`page_ctx` 的 ctx 字典加一行：`"chat_mode": chatmode_svc.get_mode(conn),`。

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: `全部通过：mqa_01_mode`

- [ ] **Step 5: Commit**

```bash
git add app/main.py tests/mqa_01_mode.py
git commit -m "feat(chatmode): /api/config/chat_mode 路由 + TurnIn.mode 贯通两个入口"
```

---

### Task 4: 前端档位排 + 退役「引导」下拉

**Files:**
- Modify: `templates/chat.html:61-67`（删「引导」label）
- Modify: `templates/chat.html:131`（composer 内加档位排）
- Modify: `static/app.js`（`chatMode` / `setChatMode` / `stream()` body / 删 `setTutor`）
- Modify: `static/app.css`（`.mode-row` / `.mode-opt`，桌面 + 移动）
- Test: `tests/mqa_01_mode.py`（追加 ④ 段）

**Interfaces:**
- Consumes: `POST /api/config/chat_mode`（T3）、`page_ctx["chat_mode"]`（T3）
- Produces: 无（前端终结点）。页面里 `#mode-row[data-mode]`、`window` 级 `setChatMode(mode)`

- [ ] **Step 1: 写失败测试（mqa_01 追加 ④ 段）**

```python
print("④ 前端：档位排存在、发请求带 mode、「引导」下拉退役")
ROOT = Path(__file__).resolve().parent.parent
CHAT_HTML = (ROOT / "templates" / "chat.html").read_text(encoding="utf-8")
APP_JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
harness.check("档位排有 qa / tutor 两格",
              'data-mode="qa"' in CHAT_HTML and 'data-mode="tutor"' in CHAT_HTML, "")
harness.check("档位排在 composer 里（输入框上方）",
              CHAT_HTML.index('id="mode-row"') > CHAT_HTML.index('id="composer"'), "")
harness.check("档位排不写在侧栏（「引导」下拉退役）",
              "setTutor" not in CHAT_HTML and "setTutor" not in APP_JS, "")
harness.check("app.js 有 setChatMode", "setChatMode" in APP_JS, "")
harness.check("发消息时带 mode", "mode: chatMode" in APP_JS, "")
harness.check("CSS 有档位排样式",
              ".mode-row" in CSS and ".mode-opt" in CSS, "")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: ④ 段 `data-mode="qa"` 找不到。

- [ ] **Step 3: 实现**

`templates/chat.html`：删掉 `<label class="tier-picker" title="关掉就退回旧版人设…">引导 …</label>` 整块（实测 61–67 行，以 `</label>` 收尾；**不要按 69 行删**，68 行起是 `<div class="embed">`）。`<form class="composer" id="composer">` 之后、`<div class="marker-bar"` 之前插入：

```html
      <div class="mode-row" id="mode-row" data-mode="{{ chat_mode }}">
        <button type="button" class="mode-opt{{ ' active' if chat_mode == 'qa' else '' }}"
                data-mode="qa" onclick="setChatMode('qa')">答疑</button>
        <button type="button" class="mode-opt{{ ' active' if chat_mode == 'tutor' else '' }}"
                data-mode="tutor" onclick="setChatMode('tutor')">专家</button>
      </div>
```

`static/app.js`：删 `setTutor`；在 `postJSON` 之后加：

```js
// 聊天档位：真相源在服务端（app_config.chat_mode），页面初始值由模板注入。
let chatMode = (document.getElementById('mode-row') || {}).dataset?.mode || 'tutor';

async function setChatMode(mode) {
  try {
    await postJSON('/api/config/chat_mode', { mode });
    chatMode = mode;
    const row = document.getElementById('mode-row');
    if (row) {
      row.dataset.mode = mode;
      row.querySelectorAll('.mode-opt').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.mode === mode);
      });
    }
  } catch (err) {
    alert('切换失败：' + err.message);
  }
}
```

`stream()` 的请求体改为：

```js
      body: JSON.stringify({ text, image_paths: imagePaths, extract: false, mode: chatMode }),
```

`static/app.css`（桌面段，`composer` 规则附近）：

```css
.mode-row { display: flex; gap: 4px; margin-bottom: 8px; }
.mode-opt {
  border: 1px solid var(--line); background: var(--surface); color: var(--muted);
  border-radius: 999px; padding: 3px 12px; font-size: 12px; cursor: pointer;
}
.mode-opt.active { background: var(--accent-soft); color: var(--accent); border-color: var(--accent); }
```

移动段（`@media(max-width:760px)` 内，`.composer` 规则之后）：

```css
  .mode-row { margin: 0 0 6px; }
  .mode-opt { padding: 2px 10px; font-size: 11px; }
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv/Scripts/python.exe tests/mqa_01_mode.py`
Expected: `全部通过：mqa_01_mode`；`m16_05_escape` 仍绿（它扫 `chat.html`/`app.js` 找出口按钮，与档位排无关）。

- [ ] **Step 5: Commit**

```bash
git add templates/chat.html static/app.js static/app.css tests/mqa_01_mode.py
git commit -m "feat(chatmode): 输入框上方档位排；退役侧栏「引导」下拉"
```

---

### Task 5: 改写 4 处旧断言 + 全量回归

**Files:**
- Modify: `tests/m16_01_persona.py:24-25, 87-89`
- Modify: `tests/m16_04_state_block.py:171-176`
- Modify: `tests/m16_12_e2e.py:119-120, 528-532`
- Test: 全量 `tests/m*.py`

**Interfaces:**
- Consumes: T2/T3 的新行为（答疑 system = `chat_qa`；user 正文带 banner；`chat_system_min.md` 仍存在但**即将删除**）
- Produces: 一个「全绿」的基线，T6 删文件后才不会误红

- [ ] **Step 1: 改写三处旧断言（逐字替换）**

`tests/m16_01_persona.py`：

```python
# 第 24-25 行：MIN 改为答疑人设（chat_system_min.md 已退役，T6 删除）
PROMPT = (ROOT / "app" / "prompts" / "chat_system.md").read_text(encoding="utf-8")
QA = (ROOT / "app" / "prompts" / "chat_qa.md").read_text(encoding="utf-8")
```

```python
# 第 87-89 行：⑧ 的第二条断言换成答疑人设
print("⑧ prompts.load 读得到两份人设")
harness.check("load(chat_system) 与文件一致", prompts.load("chat_system") == PROMPT)
harness.check("load(chat_qa) 与文件一致", prompts.load("chat_qa") == QA)
```

`tests/m16_04_state_block.py` ⑥：

```python
print("⑥ 关掉引导（= 答疑档）→ 换答疑人设，且不注入状态块")
tutor.set_enabled(conn, False)
msgs_off = chat.build_messages(conn, settings, sid, "这一轮的问题", state_block=block)
harness.check("system 是答疑人设", "答疑老师" in msgs_off[0]["content"], msgs_off[0]["content"][:60])
harness.check("状态块不注入", "【当前板块】" not in str(msgs_off[-1]["content"]))
tutor.set_enabled(conn, True)
```

`tests/m16_12_e2e.py`：

```python
# 第 119-120 行：基准换成答疑人设
harness.check("人设不是答疑档", len(system_p) > len(prompts.load("chat_qa")) * 5,
              f"{len(system_p)} vs {len(prompts.load('chat_qa'))}")
```

```python
# 第 530-532 行：关灯直调——正文现在会带档位横幅，判据改为「不含状态块且含原文」
forged = chat_svc.build_messages(conn, settings, sid_off, "关灯直调",
                                 state_block=STEP1.split("\n")[0])
harness.check("关灯时直接给 build_messages 塞状态块也不注入",
              "【当前板块】" not in body_of(forged) and "关灯直调" in body_of(forged),
              body_of(forged)[:80])
```

- [ ] **Step 2: 跑这三个套件**

Run: `for f in m16_01_persona m16_04_state_block m16_12_e2e; do .venv/Scripts/python.exe tests/$f.py || echo "RED $f"; done`
Expected: 三个都 `全部通过`

- [ ] **Step 3: 全量回归（51 个既有 + mqa_01）**

Run: `for f in tests/m*.py; do .venv/Scripts/python.exe "$f" > /tmp/out.txt 2>&1 || { echo "RED $f"; tail -3 /tmp/out.txt; }; done; echo DONE`
Expected: 只输出 `DONE`（无 RED 行）

- [ ] **Step 4: Commit**

```bash
git add tests/m16_01_persona.py tests/m16_04_state_block.py tests/m16_12_e2e.py
git commit -m "test(chatmode): 旧断言随双档位改写（7 处）"
```

---

### Task 6: 文档同步 + 删除 chat_system_min.md

**Files:**
- Modify: `README.md`（「## 引导模式（M1.6）」节正文；**标题逐字保留**——`m16_12` ⑭ 按它切片）
- Delete: `app/prompts/chat_system_min.md`
- Modify: `docs/superpowers/specs/2026-12-04-chat-mode-design.md`（末尾加「实施偏差」节）

- [ ] **Step 1: 确认零消费者再删文件**

Run: `grep -rn "chat_system_min" app/ tests/ templates/ static/ | grep -v __pycache__`
Expected: 无输出（T5 已清完）。
⚠️ `README.md` **不在这条 grep 的范围里**：它「怎么开关」段里的那一处引用是 Step 2 要整段替换掉的，不是「消费者」。若 app/tests/templates/static 有输出就停下报告，不许带消费者删。

- [ ] **Step 2: 改写 README「引导模式」节的「怎么开关」段**

原文（230–238 行附近）整段替换为：

```markdown
**怎么开关**：输入框上方的档位排（`答疑` / `专家`），等价于
`POST /api/config/chat_mode {"mode": "qa" | "tutor"}`。档位是**粘性**的：切了就一直
保持，直到再动它；不带 `mode` 的请求按配置走。**答疑档**换用
`app/prompts/chat_qa.md`（独立人设，不注入状态块、不记失败、不被闸门拦，但仍写
一行 `gate_log(reason='qa_mode')` 留痕）；**专家档**保持 M1.6 全套机器。
计划原封挂着：切回专家从原来那一步接着走。`GET /api/config/chat_mode` 看当前档位。
旧入口 `POST /api/config/tutor {"enabled": false}` 保留为**兼容别名**（= 切到答疑档），
`GET /api/config/tutor` 仍返回四项配置与 `invalid_keys`。
```

同节里「关掉是**一键退回旧行为**——人设换回 `app/prompts/chat_system_min.md`（372 字符的旧老师）」一句删除（该文件已删）；若该句在别处复读（`grep -n "chat_system_min" README.md`），一并处理。

⚠️ `m16_12` ⑭ 断言该节里必须有 `POST /api/config/tutor`（`tests/m16_12_e2e.py:604`）——上面那句「兼容别名」就是为它留的，**不许删**。

- [ ] **Step 3: 删文件 + 补设计文档「实施偏差」**

`git rm app/prompts/chat_system_min.md`。

`docs/superpowers/specs/2026-12-04-chat-mode-design.md` 末尾追加：

```markdown
## 实施偏差（2026-12-08）

1. **旧断言实改 4 处，且集合与设计文档写的不一样**：真改的是 `m16_01` 的模块级
   `MIN`、`m16_12` 的 `chat_system_min * 5` 与 `forged == "关灯直调"`、`m16_04` ⑥。
   设计文档点名的 `m16_01` ⑦ 与 `m16_05` ⑦ 因 `get_enabled()/set_enabled()` 改成
   薄转发后语义不变，原样通过；`m16_13` ⑦ 在 `gate.bypass` 补上后自然转绿。
2. **banner 顺序定为「状态块 → 档位横幅 → 正文」**：横幅放最前会打掉
   `m16_04` ⑤/⑪/⑪b 与 `m16_12` ⑦ 的 `startswith("【当前板块】")` 与
   `partition("\n\n")[0]`，而那句话是 GC27 的状态块位置契约，不该为横幅让路。
3. **切档提示不调 `tutor.fold`**：隔离清单禁止答疑轮把 tutor 拉进路径，
   改为 `chatmode.plan_position_meta(meta 里的 tutor dump)` 只读字段。
4. **`gate_uses` 排除 `qa_mode` 行**：留痕的目的是复盘可见，但「闸门有没有在跑」
   这个指标不能被每轮答疑灌水；`gate_blocks` 语义不变。
```

- [ ] **Step 4: 跑 m16_12（⑭ 文档同步断言）与 mqa_01**

Run: `for f in m16_12_e2e mqa_01_mode; do .venv/Scripts/python.exe tests/$f.py || echo "RED $f"; done`
Expected: 两个都 `全部通过`

- [ ] **Step 5: Commit**

```bash
git add README.md docs/superpowers/specs/2026-12-04-chat-mode-design.md
git rm app/prompts/chat_system_min.md
git commit -m "docs(chatmode): README/设计文档同步；删除无消费者的 chat_system_min.md"
```

---

## Smoke（T6 之后由 controller 执行，不派 implementer）

用**真实进程 + 真实模型**跑设计文档「验收」的最后一条（唯一一条测试套件覆盖不到的）：

1. 复制 `data/starmap.db` 到临时目录，改端口起隔离服务（`[app].port = 8799`，跑完删临时目录）。
2. 浏览器打开 `/chat`：输入框上方有两格「答疑 | 专家」；默认高亮「专家」。
3. 点「答疑」→ 发「洛必达是啥来着」→ 断言回复里**没有** `【当前板块】` / `@@TUTOR`，且明显是直接回答。
4. 点「专家」→ 发一句 → 断言六段格式或状态块恢复（此前若已有进行中的计划，正文状态块带步号）。
5. 结果（两次回复首行 + 是否有六段标签）记入 ledger。真实调用失败先排除 key/网络（不属本计划缺陷），仍失败则报告，不硬扛。

---

## Self-Review

**1. Spec 覆盖：** 设计文档「验收」节的 8 条 → ①档位读写 T3；②system 切换 T2；③答疑不记失败 T2.5；④答疑不动 tutor 状态 T2.5；⑤切回计划还在 T2.5；⑥闸门绕过且留痕 T2.8；⑦banner 与切换提示 T2.4；⑧前端档位排 T4；⑨两份提示词互不引用 T4（探针）+ T2.1（system 逐字相等）。全部有归宿。

**2. 步骤扫描：** 每步一个动作；代码块只在「签名与测试决定不了写法」处出现（bypass 的 cfg 读取、banner 拼接顺序、plan_position_meta 的 dict 形状）。

**3. 类型一致：** `bypass(conn, reason)` 在 T1 定义、T2 调用一致；`latest_user_mode` / `plan_position_meta` / `build_messages(prev_mode=)` 在 T2 定义、T2 自己用；`TurnIn.mode` 在 T3 定义、T3 用。

**4. Review Focus：** 5 条全部有测试归属（标注在 Review Focus 节每条末尾）。

**5. 比例：** 计划约 500 行，spec 128 行；偏长但主要是测试代码——本项目 SDD 约定「计划含完整代码」，接受。
