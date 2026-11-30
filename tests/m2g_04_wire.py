#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-3 / M2-5：闸门接线（`stream_turn` / `send_turn` 的 `decide` 前置、冷却、命中不调模型）。

全部纯本地：不调模型、不联网（GC33，mock provider 走 tests/config.mock.toml）。

## 这个文件的价值在**接线**，不在匹配

匹配本身在 `m2g_01_match.py` / `m2g_02` / `m2g_03` 里测透了。这里十条断言大部分
从 **HTTP 入口**（`/api/chat/{id}/stream`、`/api/chat/{id}/turn`）打进去 ——
直调 `chat_svc.stream_turn` 测不出「路由到底有没有接上这条链」。

## 桩怎么装

`stream_turn` 里 `gate_svc.decide` / `gate_svc.record` / `llm_stream` 都是
**模块属性**查找（`from . import gate as gate_svc`，再 `gate_svc.decide(...)`），
所以 `chat_svc.gate_svc.decide = stub` —— 注意 `chat_svc.gate_svc` **就是**
`app.services.gate` 模块本身，改它会同时改到 `app.services.gate.decide`
（同一对象）。结束时必须还原（`finally`），否则污染后面整段。

## 三条最容易写成空守卫的地方（M1.6-T4 的教训）

② **删掉闸门分支也全绿**：所以 monkeypatch `decide` 返回 matched=True，同时
   `llm_stream` / `complete` 一被调用就 `raise AssertionError`。命中时模型
   一次都不许被调。**控制组**：同一个 forbidden 桩在放行路径上必须真的被触发，
   否则「没调」这个断言恒真。
⑦ **`fold()` 拿到空 state**：只造 user 消息的话 `latest_tutor_meta` 返回 None，
   `fold()` 是初始态，前后必然相等。所以先造一条带 `meta.tutor` 的 assistant
   （`{"tutor": {"phase": "WAIT_FEEDBACK", "fails": {}}}`），断言相位真的是
   WAIT_FEEDBACK，再让闸门拦一次，最后断言除 watermark 外逐字段不变。
   再加反向控制：放行一句零信息短句必须**能**记失败。
⑨ **冷却只测单元**：`store.latest_gate_meta` 的单测在 T1。这里走完整链路 ——
   第一问被拦（造出带 `gate` meta 的 assistant），第二问必须 `pass`/`cooldown`，
   且**照样写 gate_log**。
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
from app.services import chat as chat_svc
from app.services import gate, tutor

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

QUERY_A = "罗尔定理是啥来着"

#: 无关填充节点（与 m2g_01 / m2g_03 同一夹具）：IDF 分母要够大，
#: `idf(罗尔)=ln(12/1.5)≈2.08` 才过 floor=2.0。
FILLERS = (
    "集合的运算",
    "矩阵的秩",
    "概率密度",
    "定积分的性质",
    "偏导数",
    "全微分",
    "级数收敛",
    "空间直线",
    "复数的三角形式",
    "一元二次方程",
    "向量的数量积",
)

# 独立学科：混进 math 会让 IDF 与节点命中互相污染（m2g_01 头注释）。
subject_id = store.ensure_subject(conn, "gate-wire", "闸门接线")
for title in FILLERS:
    store.insert_node(conn, subject_id, title)
node_id = store.insert_node(conn, subject_id, "一、罗尔定理")


def new_card(*, signal: str, title: str) -> int:
    card_id = store.insert_card(
        conn,
        {
            "subject_id": subject_id,
            "card_type": "move",
            "title": title,
            "short_title": "先想",
            "trigger_text": "看到结论就直接套",
            "action": "逐条核对前提再动笔",
            "product": "一份核对过的前提清单",
            "status": "active",
            "source_kind": "borrowed",
            "signal": signal,
            "value_score": 0.8,
        },
    )
    store.link_card_node(conn, card_id, node_id, role="primary")
    return card_id


card_err = new_card(signal="error_corrected", title="先找当初错在哪")


# ── SSE / 事件解析 ────────────────────────────────────────────────────

def _read_events(resp) -> list[dict]:
    events: list[dict] = []
    for line in resp.iter_lines():
        line = line.strip() if isinstance(line, str) else line.decode().strip()
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
    return events


def stream_events(session_id: int, text: str) -> list[dict]:
    """完整 HTTP `/stream`：main.py 会在 done 之后补 `{"type": "end"}`。"""
    with client.stream(
        "POST", f"/api/chat/{session_id}/stream",
        json={"text": text, "extract": False},
    ) as resp:
        harness.check(f"/stream HTTP 200（session={session_id}）", resp.status_code == 200,
                      str(resp.status_code))
        return _read_events(resp)


def turn(session_id: int, text: str) -> dict:
    resp = client.post(
        f"/api/chat/{session_id}/turn", json={"text": text, "extract": False}
    )
    harness.check(f"/turn HTTP 200（session={session_id}）", resp.status_code == 200,
                  resp.text[:300])
    return resp.json()


def messages_of(session_id: int) -> list[dict]:
    return store.list_messages(conn, session_id)


def count(sql: str, params: tuple = ()) -> int:
    return int(store.scalar(conn, sql, params, 0))


# ── 桩：decide 抓参 / 锁定命中；llm_stream 一调就炸 ────────────────────
_orig_decide = chat_svc.gate_svc.decide
_orig_stream = chat_svc.llm_stream
_orig_complete = chat_svc.complete
calls: list[tuple[int, str, bool]] = []


def _fake_decision(conn_) -> gate.Decision:
    """按真实卡片构造一个命中决策（形状与 `decide()` 的 blocked 分支一致）。"""
    node = store.node_by_id(conn_, node_id)
    cards = store.node_cards(conn_, node_id, statuses=("active",))
    return gate.Decision(
        matched=True,
        reason="blocked",
        node_id=node_id,
        node_title=str(node["title"]) if node else "",
        cards=cards,
        score=1.0,
        node_cover=0.5,
        idf_floor=2.0,
        strictness="medium",
    )


def install_stubs(*, force_match: bool, forbid_llm: bool) -> None:
    """装/换桩。`force_match=True` 时 decide 直接返回命中决策。

    `forbid_llm=True` 时 `llm_stream` / `complete` 被调用即 AssertionError ——
    这是 ② 与 ⑩ 的判据；**控制组**要在同一开关下打出放行路径，证明它会触发。
    """
    calls.clear()

    def _decide(conn_, session_id_, text_, *, has_images=False):
        calls.append((int(session_id_), text_, bool(has_images)))
        if not force_match:
            return _orig_decide(conn_, session_id_, text_, has_images=has_images)
        return _fake_decision(conn_)

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("闸门命中时不许调模型")

    chat_svc.gate_svc.decide = _decide
    chat_svc.llm_stream = _forbidden if forbid_llm else _orig_stream
    chat_svc.complete = _forbidden if forbid_llm else _orig_complete


def uninstall_stubs() -> None:
    chat_svc.gate_svc.decide = _orig_decide
    chat_svc.llm_stream = _orig_stream
    chat_svc.complete = _orig_complete


try:
    # ══ ① decide 真的被 /stream 调了，且收到 (session_id, text, has_images) ══
    print("① monkeypatch 抓住 gate_svc.decide：/stream 真的调了它")
    sid1 = store.create_session(conn, subject_id, title="抓参")
    install_stubs(force_match=False, forbid_llm=False)
    try:
        events1 = stream_events(sid1, QUERY_A)
    finally:
        uninstall_stubs()
    harness.check("decide 被调用恰好一次", len(calls) == 1, str(calls))
    harness.check("收到的是 (session_id, 原文本, has_images=False)",
                  calls == [(sid1, QUERY_A, False)], str(calls))
    kinds1 = [e.get("type") for e in events1]
    harness.check("这是**一次真实命中**（走的是原 decide，不是桩）：user → gate",
                  kinds1[:2] == ["user", "gate"], str(kinds1))
    # 带图那一轮 `has_images` 必须真的传 True：decide 的「带图放行」判据
    # （reason='has_image'）只在拿到这个标志时才生效。传成常量 False 时
    # 这条会红 —— 是这条断言的唯一价值。
    from PIL import Image as _Image

    settings.images_dir.mkdir(parents=True, exist_ok=True)
    img_path = settings.images_dir / "wire-a.png"
    _Image.new("RGB", (32, 32), "white").save(img_path)
    sid1b = store.create_session(conn, subject_id, title="抓参-带图")
    install_stubs(force_match=False, forbid_llm=False)
    try:
        with client.stream(
            "POST", f"/api/chat/{sid1b}/stream",
            json={"text": QUERY_A, "extract": False, "image_paths": [str(img_path)]},
        ) as _r1b:
            events1b = _read_events(_r1b)
    finally:
        uninstall_stubs()
    harness.check("带图轮：decide 收到 has_images=True",
                  len(calls) == 1 and calls[0][2] is True, str(calls))
    harness.check("带图轮被放行（真实 decide → reason='has_image'，没有被拦）",
                  "gate" not in [e.get("type") for e in events1b], str(
                      [e.get("type") for e in events1b]))
    last_log_1b = store.rows(
        conn, "SELECT * FROM gate_log WHERE session_id = ? ORDER BY id DESC LIMIT 1", (sid1b,)
    )
    harness.check("带图轮的 gate_log reason == 'has_image'",
                  bool(last_log_1b) and last_log_1b[0]["reason"] == "has_image",
                  str([(r["decision"], r["reason"]) for r in last_log_1b]))

    # ══ ② 命中时**没有**调模型 ══
    print("② 命中时 llm_stream / complete 一次都不许被调（删掉闸门分支这条必红）")
    sid2 = store.create_session(conn, subject_id, title="命中不调模型")
    install_stubs(force_match=True, forbid_llm=True)
    threw2 = ""
    try:
        events2 = stream_events(sid2, QUERY_A)
    except AssertionError as exc:  # 桩被触发 → 接线漏了
        events2, threw2 = [], str(exc)
    except Exception as exc:  # noqa: BLE001
        events2, threw2 = [], f"{type(exc).__name__}: {exc}"
    finally:
        uninstall_stubs()
    harness.check("命中时模型调用没有发生（无 AssertionError 逃出）", threw2 == "", threw2)
    # ⚠️ 上一条**单独不够**：`main.py` 的 `event_stream` 把异常捕成
    # `{"type": "error"}` 事件，AssertionError 根本逃不出来 —— 删掉闸门分支时
    # 它会绿。真正有区分力的是「事件流里没有 error」。
    kinds2 = [e.get("type") for e in events2]
    harness.check("命中时事件流里没有 error（模型桩没被触发）",
                  "error" not in kinds2, str(kinds2))
    harness.check("命中时 decide 也被调了（不是整段短路）", len(calls) == 1, str(calls))
    harness.check("命中时事件流完整吐完（没在异常里断掉）",
                  kinds2[:3] == ["user", "gate", "done"], str(kinds2))
    # 控制组：同样的 forbidden 桩在**放行**路径上必须真的被触发 → 证明它有区分力。
    # main.py 的 event_stream 会把异常捕成 `{"type": "error"}`；TestClient 也可能
    # 把异常直接抛出（取决于是否缓冲）。两条都算「桩被触发」。
    sid2b = store.create_session(conn, subject_id, title="控制组-放行")
    install_stubs(force_match=False, forbid_llm=True)
    control_threw = ""
    control_events: list[dict] = []
    try:
        with client.stream(
            "POST", f"/api/chat/{sid2b}/stream",
            json={"text": "今天天气不错", "extract": False},
        ) as _r2:
            control_events = _read_events(_r2)
    except AssertionError as exc:
        control_threw = str(exc)
    except Exception as exc:  # noqa: BLE001
        control_threw = f"{type(exc).__name__}: {exc}"
    finally:
        uninstall_stubs()
    control_fired = bool(control_threw) or any(
        e.get("type") == "error" for e in control_events
    )
    harness.check("控制组：放行路径上 forbidden 桩真的会被触发（否则 ② 是空守卫）",
                  control_fired,
                  f"threw={control_threw!r} kinds={[e.get('type') for e in control_events]}")

    # ══ ③ 命中时事件序列 user → gate → done，done.gate is True ══
    print("③ 命中时 yield 序列是 user → gate → done，且 done.gate is True")
    sid3 = store.create_session(conn, subject_id, title="事件序列")
    install_stubs(force_match=True, forbid_llm=True)
    try:
        events3 = stream_events(sid3, QUERY_A)
    finally:
        uninstall_stubs()
    kinds3 = [e.get("type") for e in events3]
    harness.check("前三个事件是 user → gate → done",
                  kinds3[:3] == ["user", "gate", "done"], str(kinds3))
    harness.check("done 之后只剩 end（main.py 的收尾标记）",
                  kinds3[-2:] == ["done", "end"], str(kinds3))
    harness.check("没有 content / reasoning 事件（根本没生成）",
                  "content" not in kinds3 and "reasoning" not in kinds3, str(kinds3))
    done3 = next((e for e in events3 if e.get("type") == "done"), {})
    harness.check("done.gate is True", done3.get("gate") is True, str(done3))
    gate3 = next((e for e in events3 if e.get("type") == "gate"), {})
    harness.check("gate 事件带 log_id / node_title / card_id / hint / signal / signal_label",
                  all(k in gate3 for k in
                      ("log_id", "node_title", "hint", "signal", "signal_label", "card_id")),
                  str(sorted(gate3)))
    harness.check("gate 事件 node_title == 一、罗尔定理",
                  gate3.get("node_title") == "一、罗尔定理", repr(gate3.get("node_title")))
    harness.check("gate 事件 card_id == top1 卡的 id", gate3.get("card_id") == int(card_err),
                  f"{gate3.get('card_id')} / {card_err}")
    harness.check("user 事件在 gate 之前（user 先落库才有 id 给 gate_log）",
                  "user" in kinds3 and "gate" in kinds3
                  and kinds3.index("user") < kinds3.index("gate"), str(kinds3))

    # ══ ④ 命中时 evidence 表没有新增行 ══
    print("④ 命中时 evidence 表零新增（闸门本身不写 evidence；只有点按钮才写）")
    ev_before = count("SELECT COUNT(*) FROM evidence")
    ev_max_before = count("SELECT COALESCE(MAX(id), 0) FROM evidence")
    sid4 = store.create_session(conn, subject_id, title="无 evidence")
    install_stubs(force_match=True, forbid_llm=True)
    try:
        stream_events(sid4, QUERY_A)
    finally:
        uninstall_stubs()
    ev_after = count("SELECT COUNT(*) FROM evidence")
    harness.check("evidence 行数没变", ev_after == ev_before, f"{ev_before} → {ev_after}")
    harness.check("evidence 最大 id 没变（真的没插行，不只是行数巧合）",
                  count("SELECT COALESCE(MAX(id), 0) FROM evidence") == ev_max_before,
                  str(ev_max_before))
    # 反向控制：同一条会话上真点一次按钮必须写 → 证明上面不是「表根本没被用过」。
    log4 = int(store.scalar(
        conn, "SELECT id FROM gate_log WHERE session_id = ? ORDER BY id DESC LIMIT 1",
        (sid4,), 0,
    ))
    harness.check("夹具前提：这条会话确实有 gate_log 行", log4 > 0, str(log4))
    gate.apply_attempt(conn, log4, session_id=sid4)
    ev_after_click = count("SELECT COUNT(*) FROM evidence")
    harness.check("控制组：点「我想出来了」后 evidence 多了一行",
                  ev_after_click == ev_after + 1, f"{ev_after} → {ev_after_click}")

    # ══ ⑤ 命中时 message 表新增两条；assistant 的 model IS NULL ══
    print("⑤ 命中时 message 新增两条：user + assistant；assistant.model IS NULL")
    sid5 = store.create_session(conn, subject_id, title="两条消息")
    before5 = {int(m["id"]) for m in messages_of(sid5)}
    indexed5: list[tuple[str, str]] = []
    _orig_index = chat_svc.indexer.index_message

    def _spy_index(conn_, settings_, message_):
        indexed5.append((str(message_.get("role")), int(message_.get("id") or 0)))
        return _orig_index(conn_, settings_, message_)

    install_stubs(force_match=True, forbid_llm=True)
    chat_svc.indexer.index_message = _spy_index
    try:
        stream_events(sid5, QUERY_A)
    finally:
        chat_svc.indexer.index_message = _orig_index
        uninstall_stubs()
    after5 = messages_of(sid5)
    added5 = [m for m in after5 if int(m["id"]) not in before5]
    harness.check("新增恰好两条", len(added5) == 2, str([m["role"] for m in added5]))
    roles5 = [m["role"] for m in added5]
    harness.check("角色顺序 = user, assistant", roles5 == ["user", "assistant"], str(roles5))
    user5 = added5[0] if added5 else {}
    user5_id = int(user5.get("id") or 0)
    assistant5 = added5[-1] if added5 else {}
    assistant5_id = int(assistant5.get("id") or 0)
    harness.check("assistant.model IS NULL（SQL 口径，不是 Python 侧的 None）",
                  count("SELECT COUNT(*) FROM message WHERE id = ? AND model IS NULL",
                        (assistant5_id,)) == 1,
                  repr(assistant5.get("model")))
    try:
        meta5 = json.loads(assistant5.get("meta_json") or "{}")
    except Exception:  # noqa: BLE001
        meta5 = {}
    harness.check("assistant.meta.gate 有 log_id / node_title / card_id",
                  isinstance(meta5.get("gate"), dict)
                  and meta5["gate"].get("node_title") == "一、罗尔定理"
                  and meta5["gate"].get("card_id") == int(card_err)
                  and isinstance(meta5["gate"].get("log_id"), int),
                  str(meta5.get("gate")))
    body5 = assistant5.get("content") or ""
    harness.check("assistant 正文是 render() 的模板文案（含节点标题、不含卡正文）",
                  "一、罗尔定理" in body5 and "逐条核对前提再动笔" not in body5,
                  repr(body5[:80]))
    # GC40：user 消息进索引，闸门 assistant **不进**（模板文案没有检索价值）。
    # 不钉这条的话，把 `indexer.index_message(conn, settings, assistant)` 加回去也全绿。
    harness.check("只索引了 user 消息，闸门 assistant 没进索引（GC40）",
                  indexed5 == [("user", int(user5_id))],
                  str(indexed5))

    # ══ ⑥ 命中时 gate_log 新增一行：decision='block'，message_id == user 消息 id ══
    print("⑥ 命中时 gate_log 新增一行：decision='block'、message_id == user 消息 id")
    sid6 = store.create_session(conn, subject_id, title="gate_log 命中")
    install_stubs(force_match=True, forbid_llm=True)
    try:
        events6 = stream_events(sid6, QUERY_A)
    finally:
        uninstall_stubs()
    rows6 = store.rows(conn, "SELECT * FROM gate_log WHERE session_id = ? ORDER BY id", (sid6,))
    harness.check("gate_log 恰好一行", len(rows6) == 1, str(len(rows6)))
    row6 = rows6[0] if rows6 else {}
    user6 = next((m for m in messages_of(sid6) if m["role"] == "user"), {})
    harness.check("decision == 'block'", row6.get("decision") == "block",
                  repr(row6.get("decision")))
    harness.check("reason == 'blocked'", row6.get("reason") == "blocked",
                  repr(row6.get("reason")))
    harness.check("message_id == user 消息 id",
                  row6.get("message_id") == int(user6.get("id") or 0),
                  f"{row6.get('message_id')} / {user6.get('id')}")
    harness.check("session_id 记对", row6.get("session_id") == sid6, str(row6.get("session_id")))
    gate6 = next((e for e in events6 if e.get("type") == "gate"), {})
    harness.check("gate 事件的 log_id == gate_log 那行 id",
                  gate6.get("log_id") == int(row6.get("id") or 0),
                  f"{gate6.get('log_id')} / {row6.get('id')}")

    # ══ ⑦ 命中时 tutor state 没变 ══
    print("⑦ 命中时 tutor state 一个字段都不改（夹具必须有非空 state，否则恒真）")
    sid7 = store.create_session(conn, subject_id, title="state 不动")
    # **先造一条带 tutor meta 的 assistant**：`fold()` 读的是
    # `meta_json LIKE '%"tutor"%'` 的最近一条。只造 user 消息的话 `latest_tutor_meta`
    # 返回 None → `fold()` 是初始态，前后必然相等——这条断言就恒真了（M1.6 的教训）。
    store.add_message(conn, sid7, "user", "开始吧")
    seeded = store.add_message(
        conn, sid7, "assistant", "好，开始。",
        # `pending_no_info_at` 是关键：`note_user_turn()` 只要相位是 WAIT_FEEDBACK
        # 就会**无条件**把它清成 None（见 tutor.py:1268）。如果 `decide()` 被插到
        # `note_user_turn()` 之后，这一条就会被清掉 → ⑦ 变红。只断言 fails/phase
        # 抓不到「顺序插错」（被拦的提问通常不是零信息句，fails 本来就不会变）。
        meta={"tutor": {"phase": "WAIT_FEEDBACK", "fails": {},
                        "pending_no_info_at": "换元#1"}},
    )
    seeded_meta = store.latest_tutor_meta(conn, sid7)
    harness.check("夹具前提：latest_tutor_meta 找到那条播种消息（not None）",
                  seeded_meta is not None
                  and seeded_meta["message_id"] == int(seeded["id"]),
                  str(seeded_meta))
    before7 = tutor.fold(conn, sid7)
    harness.check("夹具前提：fold() 的相位是 WAIT_FEEDBACK（不是 INIT 空态）",
                  before7.phase == "WAIT_FEEDBACK", before7.phase)
    harness.check("夹具前提：fold() 的 fails == {}（fails 本身可读、不为 None）",
                  before7.fails == {}, str(before7.fails))
    harness.check("夹具前提：pending_no_info_at 已播种（顺序插错时它会被清掉）",
                  before7.pending_no_info_at == "换元#1",
                  repr(before7.pending_no_info_at))
    before_dump = before7.dump()
    # 「decide 在 note_user_turn 之前」的**直接**观测：spy 一次 `note_user_turn`。
    # 只断言 DB 状态不变抓不到顺序插错 —— 闸门分支根本不 persist，状态写不进去。
    # 而调没调过是硬事实：把这个块挪到 `cfg, _errors = tutor.load_config(...)`
    # 之后（brief 明说禁止的位置），下面这条必红。
    note_calls7: list[str] = []
    _orig_note = chat_svc.tutor.note_user_turn

    def _spy_note(state_, text_, *, has_images=False):
        note_calls7.append(text_)
        return _orig_note(state_, text_, has_images=has_images)

    install_stubs(force_match=True, forbid_llm=True)
    chat_svc.tutor.note_user_turn = _spy_note
    try:
        stream_events(sid7, QUERY_A)
    finally:
        chat_svc.tutor.note_user_turn = _orig_note
        uninstall_stubs()
    harness.check("命中时 tutor.note_user_turn 一次都没被调（顺序插错的直接判据）",
                  note_calls7 == [], str(note_calls7))
    after7 = tutor.fold(conn, sid7)
    after_dump = after7.dump()
    harness.check("拦截后 phase 仍是 WAIT_FEEDBACK", after7.phase == "WAIT_FEEDBACK",
                  after7.phase)
    harness.check("拦截后 fails 仍是 {}（没被 is_no_info 记一次失败）",
                  after7.fails == {}, str(after7.fails))
    harness.check("拦截后 pending_no_info_at 仍未被清（note_user_turn 没跑过）",
                  after7.pending_no_info_at == "换元#1",
                  repr(after7.pending_no_info_at))
    # 逐字段、除 watermark 外全比：watermark 会前进到新的 assistant 是 fold 的
    # 固有行为（闸门消息 id 更大），不是状态机被改了。
    diff = {k: (before_dump[k], after_dump[k])
            for k in before_dump if k != "watermark" and before_dump[k] != after_dump[k]}
    harness.check("除 watermark 外所有字段逐字相同", diff == {}, str(diff))
    # 闸门 assistant 的 meta 只有 `gate`（没有 tutor 键），所以 `fold()` 仍然读到
    # 播种那条消息 —— watermark 必须**不动**。这同时证明 writer 没往闸门消息里
    # 塞 `tutor` 键（塞了的话 watermark 会跳过去、下一步状态块读的是空态）。
    harness.check("watermark 没动（闸门消息不带 tutor meta，fold 仍读播种那条）",
                  after7.watermark == int(seeded["id"]),
                  f"{before7.watermark} → {after7.watermark} / seeded={seeded['id']}")
    # 反向控制：同一条会话上放行一句真零信息短句必须**能**记失败，
    # 否则「fails 没变」可能只是因为这条路压根记不上（那样 ⑦ 也是空守卫）。
    sid7b = store.create_session(conn, subject_id, title="state 能变")
    store.add_message(
        conn, sid7b, "assistant", "好，开始。",
        meta={"tutor": {"phase": "WAIT_FEEDBACK", "fails": {}}},
    )
    install_stubs(force_match=False, forbid_llm=False)
    try:
        harness.set_mock_response(settings, "chat", "再想想分母是不是也趋零。")
        turn(sid7b, "不行")
    finally:
        uninstall_stubs()
    control7 = tutor.fold(conn, sid7b)
    harness.check("控制组：放行的零信息句确实记了一次失败（is_no_info 通路是活的）",
                  control7.fail_count() == 1, str(control7.fails))

    # ══ ⑧ 放行时 gate_log 也新增一行：decision='pass'、reason 是枚举值 ══
    print("⑧ 放行也写 gate_log：decision='pass'、reason 在封闭枚举里")
    sid8 = store.create_session(conn, subject_id, title="放行也记账")
    install_stubs(force_match=False, forbid_llm=False)
    try:
        harness.set_mock_response(settings, "chat", "嗯，先说说你卡在哪。")
        stream_events(sid8, "今天天气不错")
    finally:
        uninstall_stubs()
    rows8 = store.rows(conn, "SELECT * FROM gate_log WHERE session_id = ? ORDER BY id", (sid8,))
    harness.check("放行也写了一行 gate_log（GC41）", len(rows8) == 1, str(len(rows8)))
    row8 = rows8[0] if rows8 else {}
    harness.check("decision == 'pass'", row8.get("decision") == "pass",
                  repr(row8.get("decision")))
    harness.check("reason 在 gate.REASONS 封闭枚举里",
                  row8.get("reason") in gate.REASONS, repr(row8.get("reason")))
    user8 = next((m for m in messages_of(sid8) if m["role"] == "user"), {})
    harness.check("放行行的 message_id 也指向 user 消息",
                  row8.get("message_id") == int(user8.get("id") or 0),
                  f"{row8.get('message_id')} / {user8.get('id')}")

    # ══ ⑨ 冷却走完整 HTTP 路径 ══
    print("⑨ 冷却走完整 HTTP 路径：第一问被拦 → 第二问 pass/cooldown，且照样写 gate_log")
    sid9 = store.create_session(conn, subject_id, title="冷却")
    install_stubs(force_match=True, forbid_llm=True)
    try:
        first9 = stream_events(sid9, QUERY_A)
    finally:
        uninstall_stubs()
    harness.check("第一问被拦（存在 gate 事件）",
                  any(e.get("type") == "gate" for e in first9),
                  str([e.get("type") for e in first9]))
    harness.check("store.latest_gate_meta 认识这条消息（真链路写出来的形状）",
                  store.latest_gate_meta(conn, sid9) is not None,
                  str(store.latest_gate_meta(conn, sid9)))
    logs9_before = store.rows(
        conn, "SELECT * FROM gate_log WHERE session_id = ? ORDER BY id", (sid9,)
    )
    harness.check("第一问的 gate_log 是 block（夹具前提）",
                  len(logs9_before) == 1 and logs9_before[0]["decision"] == "block",
                  str([(r["decision"], r["reason"]) for r in logs9_before]))
    # 第二问：不再强制命中，让它走**真实** decide（冷却由 `last_was_gate` 给出）
    install_stubs(force_match=False, forbid_llm=False)
    try:
        harness.set_mock_response(settings, "chat", "你再想想当时是怎么绕过去的。")
        second9 = stream_events(sid9, QUERY_A)
    finally:
        uninstall_stubs()
    kinds9 = [e.get("type") for e in second9]
    harness.check("第二问**不拦**（事件序列里没有 gate）", "gate" not in kinds9, str(kinds9))
    harness.check("第二问正常调了模型并流了 content", "content" in kinds9, str(kinds9))
    logs9 = store.rows(conn, "SELECT * FROM gate_log WHERE session_id = ? ORDER BY id", (sid9,))
    harness.check("第二问照样写 gate_log（放行也记账）", len(logs9) == 2,
                  str([(r["decision"], r["reason"]) for r in logs9]))
    row9 = logs9[-1] if logs9 else {}
    harness.check("第二问 decision == 'pass'", row9.get("decision") == "pass",
                  repr(row9.get("decision")))
    harness.check("第二问 reason == 'cooldown'", row9.get("reason") == "cooldown",
                  repr(row9.get("reason")))
    harness.check("冷却行指向第二问的 user 消息（不是第一问的）",
                  row9.get("message_id") == int(
                      [m for m in messages_of(sid9) if m["role"] == "user"][-1]["id"]
                  ),
                  str(row9.get("message_id")))

    # ── ⑨b 冷却必须**解除**（Ruling R8）──────────────────────────────────
    # 只断言「第二问 cooldown」在**旧实现**下也过：旧 `latest_gate_meta` 用
    # `json_extract(...) IS NOT NULL` 过滤，会**跳过**模型那轮的正常回答（不带
    # gate meta），永远找回第一问那个旧闸门 → 冷却永不解除、闸门从此彻底失效。
    # 真正的判据是：中间插入**一轮正常模型回复**之后，第三问不能再是 cooldown。
    print("⑨b 冷却解除：中间经过一轮正常模型回复后，第三问不再被当成冷却")
    install_stubs(force_match=False, forbid_llm=False)
    try:
        harness.set_mock_response(settings, "chat", "这一步你已经做对了。")
        third9 = stream_events(sid9, "今天天气不错")
    finally:
        uninstall_stubs()
    last_assistant9 = next(
        (m for m in reversed(messages_of(sid9)) if m["role"] == "assistant"), {}
    )
    last_meta9 = json.loads(last_assistant9.get("meta_json") or "{}")
    harness.check("夹具前提：第二问的模型回复**不带** gate meta（冷却该解除了）",
                  "gate" not in last_meta9, str(sorted(last_meta9)))
    logs9c = store.rows(
        conn, "SELECT * FROM gate_log WHERE session_id = ? ORDER BY id", (sid9,)
    )
    harness.check("第三问照样写 gate_log（一轮一行）", len(logs9c) == 3,
                  str([(r["decision"], r["reason"]) for r in logs9c]))
    row9c = logs9c[-1] if logs9c else {}
    harness.check("第三问 reason **不是** 'cooldown'（旧实现下这里必红）",
                  row9c.get("reason") != "cooldown" and row9c.get("decision") == "pass",
                  f"{row9c.get('decision')}/{row9c.get('reason')}")
    harness.check("第三问原因是「不是问句」（夹具用的是陈述句）",
                  row9c.get("reason") == "no_question", repr(row9c.get("reason")))
    harness.check("第三问没有 gate 事件（真的放行了）",
                  "gate" not in [e.get("type") for e in third9],
                  str([e.get("type") for e in third9]))

    # ══ ⑩ send_turn 与 stream_turn 行为一致（命中时都不调模型） ══
    print("⑩ `/turn`（send_turn）与 `/stream` 一致：命中时都不调模型、都写 gate_log")
    sid10a = store.create_session(conn, subject_id, title="turn 命中")
    install_stubs(force_match=True, forbid_llm=True)
    threw10 = ""
    result10: dict = {}
    try:
        result10 = turn(sid10a, QUERY_A)
    except AssertionError as exc:
        threw10 = str(exc)
    except Exception as exc:  # noqa: BLE001
        threw10 = f"{type(exc).__name__}: {exc}"
    finally:
        uninstall_stubs()
    harness.check("/turn 命中时没调模型（无异常）", threw10 == "", threw10)
    harness.check("/turn 返回体带 gate: True 与 log_id / node_title",
                  result10.get("gate") is True
                  and isinstance(result10.get("log_id"), int)
                  and result10.get("node_title") == "一、罗尔定理",
                  str({k: result10.get(k) for k in ("gate", "log_id", "node_title")}))
    harness.check("/turn 返回体的 model is None", result10.get("model") is None,
                  repr(result10.get("model")))
    msgs10 = messages_of(sid10a)
    harness.check("/turn 也新增两条消息（user + assistant）",
                  [m["role"] for m in msgs10] == ["user", "assistant"],
                  str([m["role"] for m in msgs10]))
    harness.check("/turn 的 assistant.model IS NULL",
                  count("SELECT COUNT(*) FROM message WHERE session_id = ? AND role = 'assistant'"
                        " AND model IS NULL", (sid10a,)) == 1, "")
    logs10 = store.rows(conn, "SELECT * FROM gate_log WHERE session_id = ?", (sid10a,))
    harness.check("/turn 也写 gate_log（decision='block'）",
                  len(logs10) == 1 and logs10[0]["decision"] == "block",
                  str([(r["decision"], r["reason"]) for r in logs10]))
    st10 = tutor.fold(conn, sid10a)
    harness.check("/turn 命中后 tutor state 仍是初始态（没被动过）", st10.phase == "INIT",
                  st10.phase)
    # 控制组：/turn 放行路径上 forbidden 桩必须真的被触发。`api_turn` 把异常
    # 捕成 HTTP 502「模型调用失败」——所以判据是状态码 502 + detail 里的桩文案。
    sid10b = store.create_session(conn, subject_id, title="turn 控制组")
    install_stubs(force_match=False, forbid_llm=True)
    try:
        resp10b = client.post(
            f"/api/chat/{sid10b}/turn", json={"text": "今天天气不错", "extract": False}
        )
    finally:
        uninstall_stubs()
    detail10b = ""
    try:
        detail10b = str(resp10b.json().get("detail") or "")
    except Exception:  # noqa: BLE001
        pass
    harness.check("控制组：/turn 放行时 forbidden 桩被触发（HTTP 502 + 桩文案）",
                  resp10b.status_code == 502 and "闸门命中时不许调模型" in detail10b,
                  f"{resp10b.status_code} {detail10b!r}")

    # ══ ⑪（brief 10 条之外补一条）`gate_enabled=0` 真的把闸门关掉 ══
    # 不测这条的话 `_gate_enabled()` 写成 `return True` 也能全绿 —— 开关是死代码。
    print("⑪ gate_enabled=0：decide 一次都不调、也不写 gate_log")
    sid11 = store.create_session(conn, subject_id, title="开关关")
    store.set_config(conn, "gate_enabled", "0")
    install_stubs(force_match=True, forbid_llm=True)  # force_match 也不许生效
    try:
        harness.set_mock_response(settings, "chat", "好好好。")
        with client.stream(
            "POST", f"/api/chat/{sid11}/stream",
            json={"text": QUERY_A, "extract": False},
        ) as _r11:
            events11 = _read_events(_r11)
    finally:
        uninstall_stubs()
        store.set_config(conn, "gate_enabled", "1")
    harness.check("开关关时 decide 一次都没调", calls == [], str(calls))
    harness.check("开关关时没有 gate 事件（走的是正常模型路径）",
                  "gate" not in [e.get("type") for e in events11],
                  str([e.get("type") for e in events11]))
    harness.check("开关关时一行 gate_log 都不写", count(
        "SELECT COUNT(*) FROM gate_log WHERE session_id = ?", (sid11,)) == 0, "")
    harness.check("复位后 _gate_enabled 回到 True", chat_svc._gate_enabled(conn) is True, "")

finally:
    uninstall_stubs()
    conn.close()

sys.exit(harness.finish("m2g_04_wire"))
