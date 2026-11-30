#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-6（Task 7）：`observe.summary()` 闸门分档指标 + GC28 前端补接线。

对应 task-7-brief 步骤 7.3 的四条：
  ① `summary()` 返回 gate_blocks / gate_opens / gate_open_pct 三个新键
  ② 3 条 gate_log（2 block + 1 pass）+ 1 条 gate_open
     → gate_blocks=2、gate_opens=1，且 **gate_uses 仍是 3**（语义不变：全部行）
  ③ gate_blocks = 0 时 gate_open_pct == "—"（照 archive_pct 的写法，不除零）
  ④ `app.js` 真的读 `invalid_keys`（GC28：main.py 早返回了，前端以前没人读）

② 里 gate_uses=3 与 gate_blocks=2 必须**同时**成立：只断言 blocks=2 的话，
把 gate_blocks 实现成 gate_uses 的别名（COUNT(*)）也能过；只断言 uses=3 的话，
把 gate_uses 改成只数 block 也过。两个一起才钉住「新键是分档、旧键语义不变」。

guard ②b：gate_attempt 证据、别的学科的行都不许混进分子/分母。

④ 不止文本探针：用 node + 最小 DOM 真跑 `refreshConfigWarnings()`，
断言 hint 里出现非法键名；空列表时不写 hint（负向控制，证明探针有区分力）。

全部纯本地：不调模型、不联网（GC33）。
"""

from __future__ import annotations

import json as _json
import shutil as _shutil
import subprocess as _sp
import sys
import tempfile as _tmp
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
# 起一次 app 是为了跑迁移（0010 之后 gate_log 才有 reason/strictness）并种学科。
client = harness.client(settings)

from app import db, store
from app.services import observe

conn = db.connect(settings.db_path)

ROOT = Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

math = store.get_subject(conn, "math")
mid = int(math["id"])
sid = store.create_session(conn, mid, title="闸门指标")


def log_gate(session_id: int, decision: str, reason: str) -> int:
    with conn:
        return store.insert(
            conn,
            "gate_log",
            {
                "session_id": session_id,
                "message_id": None,
                "problem_id": None,
                "matched_card_ids": "[]",
                "decision": decision,
                "score": 0.9 if decision == "block" else 0.1,
                "reason": reason,
                "threshold": 0.5,
                "strictness": "medium",
                "phase": "chat",
                "created_at": store.utcnow(),
            },
        )


print("① summary() 返回三个新键（空表时计数为 0）")
summary = observe.summary(conn, mid)
for key in ("gate_blocks", "gate_opens", "gate_open_pct"):
    harness.check(f"{key} 存在", key in summary, str(sorted(summary)))
harness.check("空表时 gate_blocks = 0", summary.get("gate_blocks") == 0,
              str(summary.get("gate_blocks")))
harness.check("空表时 gate_opens = 0", summary.get("gate_opens") == 0,
              str(summary.get("gate_opens")))

print("② 2 block + 1 pass + 1 gate_open → blocks=2 / opens=1 / uses=3")
log_gate(sid, "block", "blocked")
log_gate(sid, "block", "blocked")
log_gate(sid, "pass", "no_question")
store.add_evidence(
    conn, "gate_open", session_id=sid, grade=None, grade_kind="none", source="user",
)
summary = observe.summary(conn, mid)
harness.check("gate_blocks = 2（只数 decision='block'）",
              summary["gate_blocks"] == 2, str(summary["gate_blocks"]))
harness.check("gate_opens = 1（只数 kind='gate_open'）",
              summary["gate_opens"] == 1, str(summary["gate_opens"]))
harness.check("gate_uses = 3（语义不变：gate_log 全部行）",
              summary["gate_uses"] == 3, str(summary["gate_uses"]))
harness.check("gate_open_pct = '50%'（1/2）",
              summary["gate_open_pct"] == "50%", str(summary["gate_open_pct"]))

print("②b 守卫：gate_attempt 不混进分子；别科的行不混进 math")
store.add_evidence(
    conn, "gate_attempt", session_id=sid, grade=1.0, grade_kind="binary", source="user",
)
summary = observe.summary(conn, mid)
harness.check("gate_attempt 不抬高 gate_opens", summary["gate_opens"] == 1,
              str(summary["gate_opens"]))
python = store.get_subject(conn, "python")
pid = int(python["id"])
psid = store.create_session(conn, pid, title="别科的闸门")
log_gate(psid, "block", "blocked")
store.add_evidence(
    conn, "gate_open", session_id=psid, grade=None, grade_kind="none", source="user",
)
p_summary = observe.summary(conn, pid)
harness.check("别科自己数得到（夹具行真的落库了）",
              (p_summary["gate_blocks"], p_summary["gate_opens"], p_summary["gate_uses"])
              == (1, 1, 1), str(p_summary))
summary = observe.summary(conn, mid)
harness.check("math 仍是 blocks=2 / opens=1 / uses=3（按学科隔离）",
              (summary["gate_blocks"], summary["gate_opens"], summary["gate_uses"])
              == (2, 1, 3), str(summary))

print("③ gate_blocks = 0 时 gate_open_pct 是「—」，不除零")
zero_sub = store.ensure_subject(conn, "gate-zero", "零闸门")
store.create_session(conn, int(zero_sub), title="有会话但没闸门")
z = observe.summary(conn, int(zero_sub))
harness.check("gate_blocks = 0", z["gate_blocks"] == 0, str(z["gate_blocks"]))
harness.check("gate_opens = 0", z["gate_opens"] == 0, str(z["gate_opens"]))
harness.check("gate_open_pct == '—'", z["gate_open_pct"] == "—", repr(z["gate_open_pct"]))

print("④ app.js 读 invalid_keys（GC28）")
harness.check("有 refreshConfigWarnings", "function refreshConfigWarnings" in APP_JS, "")
harness.check("请求 /api/config/gate", "'/api/config/gate'" in APP_JS, "")
harness.check("读 invalid_keys（gate 与 tutor 两处至少各一次）",
              APP_JS.count("invalid_keys") >= 2, str(APP_JS.count("invalid_keys")))
_bind_body = APP_JS.split("function bindTutorEscape")[1].split("\n}")[0] \
    if "function bindTutorEscape" in APP_JS else ""
harness.check("bindTutorEscape 真的调用 refreshConfigWarnings（不是死代码）",
              "refreshConfigWarnings(" in _bind_body, _bind_body[-300:])

_PROBE = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
const routes = JSON.parse(process.argv[3] || '{}');
function el(id) {
  return { id, hidden: false, textContent: '', className: '', dataset: {}, style: {},
    classList: { toggle() {}, add() {}, remove() {} },
    querySelectorAll: () => [], querySelector: () => null,
    addEventListener() {}, appendChild() {}, remove() {} };
}
const els = {};
for (const id of ['hint', 'tutor-escape', 'tutor-escape-head']) els[id] = el(id);
const sb = { console, setTimeout, clearTimeout, setInterval, clearInterval,
  TextDecoder, URL, Promise,
  fetch: async (url) => {
    const payload = url.indexOf('/api/config/gate') === 0
      ? (routes.gate || {}) : (routes.tutor || {});
    return { ok: true, status: 200, json: async () => payload };
  },
  document: { addEventListener() {}, getElementById: (i) => els[i] || null,
    querySelectorAll: () => [], querySelector: () => null,
    createElement: () => el('x'), body: el('body') },
  navigator: {}, location: { reload() {} } };
sb.window = { addEventListener() {}, location: { reload() {} }, document: sb.document,
  matchMedia: () => ({ matches: false }) };
sb.globalThis = sb;
vm.createContext(sb); vm.runInContext(src, sb);
(async () => {
  await sb.refreshConfigWarnings(1);
  process.stdout.write(JSON.stringify({ hint: els['hint'].textContent }));
})().catch((e) => {
  process.stdout.write(JSON.stringify({ error: String((e && e.message) || e) }));
});
"""

NODE = _shutil.which("node")
if NODE is None:
    print("  [SKIP] 本机没有 node，④ 的 JS 行为探针跳过（文本断言照跑）")
else:
    _probe_path = Path(_tmp.mkdtemp(prefix="t7probe-")) / "probe.js"
    _probe_path.write_text(_PROBE, encoding="utf-8")

    def _run_probe(payload: dict) -> dict:
        try:
            out = _sp.run(
                [NODE, str(_probe_path), str(ROOT / "static" / "app.js"),
                 _json.dumps(payload)],
                capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
        except (_sp.TimeoutExpired, OSError):
            return {}
        try:
            return _json.loads(out.stdout or "{}")
        except Exception:
            return {"error": (out.stdout or "") + (out.stderr or "")[:300]}

    _bad = _run_probe({"gate": {"invalid_keys": ["gate_strictness"]}})
    harness.check("gate 配置非法 → hint 里点名 gate_strictness",
                  "gate_strictness" in str(_bad.get("hint")),
                  str(_bad)[:200])
    harness.check("gate 配置非法 → hint 是错误样式（带「配置有非法值」）",
                  "配置有非法值" in str(_bad.get("hint")), str(_bad.get("hint")))
    _ok = _run_probe({"gate": {"invalid_keys": []}})
    harness.check("负向控制：配置合法时不写 hint",
                  _ok.get("hint") == "", repr(_ok.get("hint")))
    _tutor = _run_probe({"gate": {"invalid_keys": []},
                         "tutor": {"enabled": False,
                                   "invalid_keys": ["tutor_failure_threshold"]}})
    harness.check("tutor 接口的 invalid_keys 也接上了",
                  "tutor_failure_threshold" in str(_tutor.get("hint")),
                  str(_tutor)[:200])
    _both = _run_probe({"gate": {"invalid_keys": ["gate_strictness"]},
                        "tutor": {"invalid_keys": ["tutor_failure_threshold"]}})
    harness.check("两个接口都有非法值 → 合并进同一条 hint",
                  "gate_strictness" in str(_both.get("hint"))
                  and "tutor_failure_threshold" in str(_both.get("hint")),
                  str(_both)[:200])

conn.close()
raise SystemExit(harness.finish("M2-6/T7 闸门指标 + GC28"))
