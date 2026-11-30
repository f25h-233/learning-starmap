#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2 出口标准 1–6：端到端夹具 A/B/C，全部从真实 HTTP 路径打进去。

全部纯本地：不调模型、不联网（GC33，mock provider 走 tests/config.mock.toml）。
本套件与 `m2g_04_wire.py` 的分工：那边用**桩**锁死接线顺序；这边**一个桩都不装**，
走真实 `decide()` / `record()` / `render()` / `apply_*()`。它验证的是「三个夹具在
真实链路上的结论」，也就是 spec §7.3 的出口 1–6。

## 三条容易写成空守卫的地方（brief 明列，逐条处理）

① **夹具的学科必须够大**：`idf_floor=2.0` 在小语料上会挡掉所有词
   （`idf(df=1)=ln((N+1)/1.5)`，N=10 时只有 1.99）。每个夹具学科至少 30 个
   填充节点，否则夹具 A 会假红（不拦），而错的是夹具不是代码（R10）。

② **「不含 action 文本」要取 8 字以上片段逐个断言**：整串不在但片段在的情况
   很常见。`gate.render()` 的模板文案与卡片正文完全不同源，但前端/后端的任何
   拼接都可能把片段带进来 —— 只断言整串等于放过这些。

③ **`grade IS NULL` 要写 SQL `grade IS NULL`**，不是 Python `is None`：
   `add_evidence(grade=None)` 与 `grade=0.0` 在 Python 侧都能读成「假值」，
   只有 SQL 能分辨 NULL 与 0。

## 出口 5 的口径（brief 原样）

`attempt` / `open` 之后**新增**的 assistant 消息里，没有卡片的 `action` 内容。
`attempt` 那条只有「好。那你继续问 —— 我不打断了。」（路由代码常量）；
`open` 那条有正文但那是用户主动要的，不算「讲解」——所以出一条的反向控制：
`open` 之后**确实**出现 action 文本，证明上面 `attempt` 的「没有」不是恒真。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, main, store
from app.services import gate

conn = db.connect(settings.db_path)

QUERY_A = "罗尔定理是啥来着"

#: 每个夹具学科都要的填充节点：IDF 分母凑到 ≥30，`idf(罗尔)=ln(31/1.5)≈3.03`
#: 才稳过 medium 档的 floor=2.0（R10：N=20 才 2.60，N=10 只有 1.99）。
#: gram 与下面所有提问**刻意不重叠**，否则 df 被抬高、命中词掉到门槛以下。
FILLERS = (
    "集合的运算", "矩阵的秩", "概率密度", "定积分的性质", "偏导数",
    "全微分", "级数收敛", "空间直线", "复数的三角形式", "一元二次方程",
    "向量的数量积", "随机变量", "特征多项式", "平面方程", "曲线的凹凸性",
    "等价关系", "数列的极限", "幂级数的收敛半径", "二元函数的极值", "拉格朗日乘数",
    "贝叶斯公式", "切比雪夫不等式", "曲线积分", "格林公式", "高斯公式",
    "斯托克斯公式", "傅里叶变换", "拉普拉斯变换", "正交矩阵", "基变换",
    "线性无关", "二次型", "对称矩阵", "点估计", "矩估计",
)

#: 夹具卡的正文。`action` 取 18 个字，用来做 ≥8 字片段的切片源。
CARD_ACTION = "逐条核对前提再动笔，别直接套结论"
CARD_TRIGGER = "看到结论就直接套"
CARD_PRODUCT = "一份核对过的前提清单"
CARD_FAILURE = "前提里有不存在的点时，这条直接作废"


def new_subject(slug: str) -> int:
    """一个独立学科：35 个填充节点。

    **学科隔离是硬要求**：`_build_index` 按 subject 取语料，混进来会让 IDF
    与节点命中互相污染（m2g_01 头注释）。"""
    subject_id = store.ensure_subject(conn, slug, slug)
    for title in FILLERS:
        store.insert_node(conn, subject_id, title)
    return subject_id


def new_card(subject_id: int, node_id: int, *, signal: str = "error_corrected",
             title: str = "先验证前提再动手") -> int:
    card_id = store.insert_card(
        conn,
        {
            "subject_id": subject_id,
            "card_type": "move",
            "title": title,
            "short_title": "验证前提",
            "trigger_text": CARD_TRIGGER,
            "action": CARD_ACTION,
            "product": CARD_PRODUCT,
            "failure": CARD_FAILURE,
            "status": "active",
            "source_kind": "borrowed",
            "signal": signal,
            "value_score": 0.8,
        },
    )
    store.link_card_node(conn, card_id, node_id, role="primary")
    return card_id


# ── 夹具学科 ──────────────────────────────────────────────────────────
# A：必拦。节点「一、罗尔定理」+ 一张强信号卡。
a_subject = new_subject("e2e-a")
a_node = store.insert_node(conn, a_subject, "一、罗尔定理")
a_card = new_card(a_subject, a_node)

# B1：空节点库（学科里一个节点都没有）→ no_nodes。
b1_subject = store.ensure_subject(conn, "e2e-b1", "端到端 B1 空库")
b1_node = None

# B2：节点命中但只有 context_only 卡 → node_no_strong_card。
b2_subject = new_subject("e2e-b2")
b2_node = store.insert_node(conn, b2_subject, "一、罗尔定理")
b2_card = new_card(b2_subject, b2_node, signal="context_only")

# C：两个节点分数接近 → ambiguous。
c_subject = new_subject("e2e-c")
c_node1 = store.insert_node(conn, c_subject, "泰勒公式")
c_node2 = store.insert_node(conn, c_subject, "泰勒展开")
c_card1 = new_card(c_subject, c_node1)
c_card2 = new_card(c_subject, c_node2)


# ── HTTP 小工具 ───────────────────────────────────────────────────────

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
        harness.check(f"/stream HTTP 200（session={session_id}）",
                      resp.status_code == 200, str(resp.status_code))
        return _read_events(resp)


def event(events: list[dict], kind: str) -> dict:
    return next((e for e in events if e.get("type") == kind), {})


def gate_rows(session_id: int) -> list[dict]:
    return store.rows(
        conn, "SELECT * FROM gate_log WHERE session_id = ? ORDER BY id", (session_id,)
    )


def assistant_texts_since(session_id: int, message_id: int) -> list[str]:
    """`message_id` 之后**新增**的 assistant 正文（按 seq）。"""
    return [
        (m.get("content") or "")
        for m in store.list_messages(conn, session_id)
        if m["role"] == "assistant" and int(m["id"]) > int(message_id)
    ]


def action_fragments() -> list[str]:
    """卡片 action 的 ≥8 字片段（步长 8，覆盖每一段）。

    只断言整串是空守卫：拼接时多一个标点、换行、顺序微调，整串就不在了，
    而内容其实泄露了。切片逐个断言能抓住这些。"""
    text = CARD_ACTION
    return [text[i:i + 8] for i in range(0, max(1, len(text) - 7))]


def leaks_action(texts: list[str]) -> list[str]:
    """返回被泄露的片段（空列表 = 干净）。整串也单独算一个片段。"""
    hits: list[str] = [needle for needle in action_fragments()
                       for body in texts if needle in body]
    if any(CARD_ACTION in body for body in texts):
        hits.append(CARD_ACTION)
    return sorted(set(hits))


# ══ 出口 1（夹具 A）：必拦，且响应里是「先别急着看」而不是卡内容 ═════════
print("出口 1 · 夹具 A：强信号卡 + 真问句 → 必拦，响应不含卡正文")
a_session = store.create_session(conn, a_subject, title="端到端 A")
events_a = stream_events(a_session, QUERY_A)
done_a = event(events_a, "done")
harness.check("done.gate is True", done_a.get("gate") is True, str(done_a))
gate_a = event(events_a, "gate")
harness.check("有 gate 事件（不是静默放行）", bool(gate_a), str([e.get("type") for e in events_a]))
harness.check("gate 事件 node_title == 一、罗尔定理",
              gate_a.get("node_title") == "一、罗尔定理", repr(gate_a.get("node_title")))
harness.check("gate 事件 card_id == 夹具卡",
              gate_a.get("card_id") == int(a_card), f"{gate_a.get('card_id')} / {a_card}")
harness.check("没有 content 事件（这一轮根本没生成）",
              "content" not in [e.get("type") for e in events_a],
              str([e.get("type") for e in events_a]))

# 落库正文：真实链路的「响应」= assistant 消息。事件 `gate` 不带正文，所以
# 要断言文案必须读落库那条 —— 前端渲染的也是它（app.js 用 node_title + hint）。
a_msgs = store.list_messages(conn, a_session)
harness.check("消息序列 user → assistant 两条", [m["role"] for m in a_msgs] == ["user", "assistant"],
              str([m["role"] for m in a_msgs]))
a_assistant = a_msgs[-1] if a_msgs else {}
a_body = a_assistant.get("content") or ""
harness.check("正文里有「先别急着看」（render() 的实际文案）",
              "先别急着看" in a_body, repr(a_body[:120]))
# ⚠️ 不断言字面「先试一步」：那是 spec 对这一段的**概念名**，不是文案。
harness.check("正文里没有字面「先试一步」（它只是概念名，不是文案）",
              "先试一步" not in a_body, repr(a_body[:120]))
harness.check("正文里有节点标题", "一、罗尔定理" in a_body, repr(a_body[:120]))
a_leaks = leaks_action([a_body] + [str(e.get("hint") or "") for e in events_a])
harness.check("响应里不含卡片 action 的任何 ≥8 字片段（逐个片段断言）",
              a_leaks == [], str(a_leaks))
# hint 是独立分档的常量提示，与卡片四段正文不同源。两处都要查 ——
# 前端把 `evt.hint` 单独拼进气泡（app.js:579），只查落库正文会漏。
a_hint = str(gate_a.get("hint") or "")
harness.check("响应里也不含 trigger / product / failure 的正文（正文与 hint 两处）",
              not any(t in a_body or t in a_hint
                      for t in (CARD_TRIGGER, CARD_PRODUCT, CARD_FAILURE)),
              repr((a_body[:120], a_hint)))
harness.check("夹具前提：hint 非空（否则上面那条是空断言）", a_hint != "", repr(a_hint))
harness.check("闸门 assistant 的 model IS NULL（SQL 口径，GC40）",
              int(store.scalar(
                  conn,
                  "SELECT COUNT(*) FROM message WHERE id = ? AND model IS NULL",
                  (int(a_assistant.get("id") or 0),), 0)) == 1,
              repr(a_assistant.get("model")))
# 控制组：同一个片段集在卡片正文上必须命中 —— 否则上面的「不含」是空守卫。
harness.check("控制组：片段集在卡片正文上真的会命中（否则出口 1 的前半是空守卫）",
              leaks_action([CARD_ACTION]) != [], "片段集对卡片原文无命中")

rows_a = gate_rows(a_session)
harness.check("gate_log 恰好一行", len(rows_a) == 1, str(len(rows_a)))
row_a = rows_a[0] if rows_a else {}
harness.check("decision == 'block'", row_a.get("decision") == "block",
              repr(row_a.get("decision")))
try:
    matched_a = json.loads(row_a.get("matched_card_ids") or "[]")
except Exception:  # noqa: BLE001
    matched_a = None
harness.check("matched_card_ids 可 JSON 解析（出口 4）", isinstance(matched_a, list),
              repr(row_a.get("matched_card_ids")))
harness.check("matched_card_ids 含夹具卡", int(a_card) in (matched_a or []), str(matched_a))
harness.check("gate 事件的 log_id == gate_log 那行", gate_a.get("log_id") == int(row_a.get("id") or 0),
              f"{gate_a.get('log_id')} / {row_a.get('id')}")


# ══ 出口 2（夹具 B）：必不拦 ═══════════════════════════════════════════
print("出口 2 · 夹具 B1：空节点库 → pass / no_nodes")
b1_session = store.create_session(conn, b1_subject, title="端到端 B1")
events_b1 = stream_events(b1_session, QUERY_A)
harness.check("没有 gate 事件", "gate" not in [e.get("type") for e in events_b1],
              str([e.get("type") for e in events_b1]))
harness.check("done.gate 不是 True", event(events_b1, "done").get("gate") is not True,
              str(event(events_b1, "done")))
harness.check("放行后正常调了模型（有 content 事件）",
              "content" in [e.get("type") for e in events_b1],
              str([e.get("type") for e in events_b1]))
rows_b1 = gate_rows(b1_session)
harness.check("gate_log 恰好一行（放行也记账，GC41）", len(rows_b1) == 1, str(len(rows_b1)))
row_b1 = rows_b1[0] if rows_b1 else {}
harness.check("decision == 'pass'", row_b1.get("decision") == "pass",
              repr(row_b1.get("decision")))
harness.check("reason 是 no_nodes 或 no_node_hit（no_cards 已改名 no_nodes）",
              row_b1.get("reason") in ("no_nodes", "no_node_hit"),
              repr(row_b1.get("reason")))
harness.check("reason 在封闭枚举里", row_b1.get("reason") in gate.REASONS,
              repr(row_b1.get("reason")))
harness.check("matched_card_ids 是空列表（没命中任何卡）",
              json.loads(row_b1.get("matched_card_ids") or "[]") == [],
              repr(row_b1.get("matched_card_ids")))

print("出口 2 · 夹具 B2：只有 context_only 卡 → pass / node_no_strong_card")
b2_session = store.create_session(conn, b2_subject, title="端到端 B2")
events_b2 = stream_events(b2_session, QUERY_A)
harness.check("没有 gate 事件", "gate" not in [e.get("type") for e in events_b2],
              str([e.get("type") for e in events_b2]))
rows_b2 = gate_rows(b2_session)
harness.check("gate_log 恰好一行", len(rows_b2) == 1, str(len(rows_b2)))
row_b2 = rows_b2[0] if rows_b2 else {}
harness.check("decision == 'pass'", row_b2.get("decision") == "pass",
              repr(row_b2.get("decision")))
harness.check("reason == 'node_no_strong_card'", row_b2.get("reason") == "node_no_strong_card",
              repr(row_b2.get("reason")))
harness.check("context_only 卡的 id 不在 matched_card_ids",
              int(b2_card) not in json.loads(row_b2.get("matched_card_ids") or "[]"),
              str(row_b2.get("matched_card_ids")))
# 夹具前提：B2 的节点**真的命中了**（否则 reason 会是 no_node_hit，这条断言会把
# 「学科没铺够」误报成「强信号过滤坏」）。直接问一次 decide 拿 node_id。
harness.check("夹具前提：B2 的节点真的命中（decide.node_id == 目标节点）",
              gate.decide(conn, b2_session, QUERY_A).node_id == b2_node,
              str(gate.decide(conn, b2_session, QUERY_A).node_id))


# ══ 出口 3（夹具 C）：双命中但置信度低 → ambiguous ════════════════════
print("出口 3 · 夹具 C：两个节点分数接近 → pass / ambiguous")
# 必须新建会话：C 夹具的提问若复用 B2 的会话，冷却不触发（B2 放行不带 gate），
# 但会话的学科不同，`decide` 读的是**会话的** subject_id。独立建。
c_session = store.create_session(conn, c_subject, title="端到端 C")
QUERY_C = "泰勒公式和泰勒展开有什么区别"
events_c = stream_events(c_session, QUERY_C)
harness.check("没有 gate 事件", "gate" not in [e.get("type") for e in events_c],
              str([e.get("type") for e in events_c]))
rows_c = gate_rows(c_session)
harness.check("gate_log 恰好一行", len(rows_c) == 1, str(len(rows_c)))
row_c = rows_c[0] if rows_c else {}
harness.check("decision == 'pass'", row_c.get("decision") == "pass",
              repr(row_c.get("decision")))
harness.check("reason == 'ambiguous'", row_c.get("reason") == "ambiguous",
              repr(row_c.get("reason")))
# 夹具前提：两个节点各自在 decide 眼里都够得着阈值（否则「接近」是假的，
# reason 会是 no_node_hit / low_cover 而不是 ambiguous）。
d_c = gate.decide(conn, c_session, QUERY_C)
harness.check("夹具前提：两个节点都各自够阈值（不是只有一个够）",
              d_c.reason == "ambiguous", f"{d_c.reason}/{d_c.matched}")
_i = gate._build_index(conn, c_subject)  # noqa: SLF001 — 只看夹具前提，不影响产品路径
_qc = set(gate.grams(QUERY_C))
_scores = sorted(
    (gate._cover(_qc, doc, _i.idf, 2.0)[0] for doc in _i.node_grams.values()),  # noqa: SLF001
    reverse=True,
)
harness.check("夹具前提：top2 分数都在 0.5 以上且比值 < 1.25（真「接近」）",
              len(_scores) >= 2 and _scores[1] >= 0.5
              and _scores[0] < _scores[1] * gate.AMBIGUITY_RATIO,
              str([round(s, 3) for s in _scores[:3]]))


# ══ 出口 4：gate_log 能回答「为什么拦/没拦、命中哪张卡」 ═══════════════
print("出口 4 · gate_log 三行齐备：拦、放、歧义各能回答")
all_rows = rows_a + rows_b1 + rows_b2 + rows_c
harness.check("四轮各写一行 gate_log", len(all_rows) == 4, str(len(all_rows)))
bad_reasons = [r for r in all_rows if r.get("reason") not in gate.REASONS]
harness.check("每一行 reason 都在 gate.REASONS 封闭枚举里（GC42）", bad_reasons == [],
              str([r.get("reason") for r in bad_reasons]))
unparsable = []
for r in all_rows:
    try:
        parsed = json.loads(r.get("matched_card_ids") or "[]")
        if not isinstance(parsed, list):
            unparsable.append((r.get("id"), r.get("matched_card_ids")))
    except Exception:  # noqa: BLE001
        unparsable.append((r.get("id"), r.get("matched_card_ids")))
harness.check("每一行 matched_card_ids 都能解析成 list", unparsable == [], str(unparsable))
harness.check("block 行能回答「命中哪张卡」",
              json.loads(row_a.get("matched_card_ids") or "[]") == [int(a_card)],
              repr(row_a.get("matched_card_ids")))
harness.check("pass 行的 reason 各不相同（no_nodes / node_no_strong_card / ambiguous）",
              len({row_b1.get("reason"), row_b2.get("reason"), row_c.get("reason")}) == 3,
              str([row_b1.get("reason"), row_b2.get("reason"), row_c.get("reason")]))
harness.check("每行都带 threshold / strictness（复盘用）",
              all(r.get("threshold") == 0.5 and r.get("strictness") == "medium"
                  for r in all_rows),
              str([(r.get("threshold"), r.get("strictness")) for r in all_rows]))
harness.check("每行的 message_id 都指向 user 消息",
              all(r.get("message_id") in
                  [int(m["id"]) for m in store.list_messages(conn, r["session_id"])
                   if m["role"] == "user"]
                  for r in all_rows),
              str([r.get("message_id") for r in all_rows]))


# ══ 出口 5：递卡那一轮之后不再讲解 ════════════════════════════════════
print("出口 5 · attempt 之后的新增 assistant 消息里没有卡片正文")
log_a = int(row_a.get("id") or 0)
gate_msg_id = int(a_assistant.get("id") or 0)
resp_att = client.post(f"/api/gate/{log_a}/attempt")
harness.check("POST /attempt → 200", resp_att.status_code == 200, resp_att.text[:300])
att_body = resp_att.json()
harness.check("attempt.ok is True", att_body.get("ok") is True, str(att_body))
att_texts = assistant_texts_since(a_session, gate_msg_id)
harness.check("attempt 之后恰好新增一条 assistant 消息", len(att_texts) == 1, str(len(att_texts)))
harness.check("新增的正文只有「好。那你继续问」（路由常量，不含任何卡片内容）",
              bool(att_texts) and att_texts[0].startswith("好。那你继续问"),
              repr(att_texts[:1]))
att_leaks = leaks_action(att_texts)
harness.check("attempt 那条不含卡片 action 的任何 ≥8 字片段",
              att_leaks == [], str(att_leaks))
# 反向控制：`open` 那条**确实**带正文（用户主动要的），证明上面的「不含」有区分力。
resp_open = client.post(f"/api/gate/{log_a}/open")
harness.check("POST /open → 200", resp_open.status_code == 200, resp_open.text[:300])
open_body = resp_open.json()
harness.check("open.ok is True", open_body.get("ok") is True, str(open_body))
harness.check("open.card.action == 卡片原文",
              (open_body.get("card") or {}).get("action") == CARD_ACTION,
              repr((open_body.get("card") or {}).get("action")))
open_texts = assistant_texts_since(a_session, int(att_body.get("message_id") or gate_msg_id))
harness.check("open 之后恰好新增一条 assistant 消息", len(open_texts) == 1, str(len(open_texts)))
open_leaks = leaks_action(open_texts)
harness.check("控制组：open 那条**会**命中 action 片段（证明出口 5 前半不是空守卫）",
              CARD_ACTION in open_leaks or len(open_leaks) >= 2, str(open_leaks))
# 出口 5 的口径再收一格：attempt 与 open 之间**不许**多出任何模型回答。
# 上两条已经钉死「新增的那条要么是常量句、要么是用户主动要的卡正文」；
# 这里再加一条「没有模型写的 assistant」（model IS NULL），这是「没有讲解」的硬判据。
new_assistants = [
    m for m in store.list_messages(conn, a_session)
    if m["role"] == "assistant" and int(m["id"]) > gate_msg_id
]
harness.check("attempt/open 之后新增的两条 assistant 都是 model IS NULL（没有模型讲解）",
              len(new_assistants) == 2
              and all(m.get("model") is None for m in new_assistants),
              str([(m["id"], m.get("model")) for m in new_assistants]))


# ══ 出口 6：gate_open 写入 evidence 且 grade IS NULL ══════════════════
print("出口 6 · gate_open 写 evidence，grade 必须是 NULL（SQL 口径）")
null_open = int(store.scalar(
    conn,
    "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND grade IS NULL "
    "  AND session_id = ?",
    (a_session,), 0,
))
zero_open = int(store.scalar(
    conn,
    "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND grade = 0 "
    "  AND session_id = ?",
    (a_session,), 0,
))
harness.check("SQL: kind='gate_open' AND grade IS NULL 命中 1 行", null_open == 1,
              str(null_open))
harness.check("SQL: kind='gate_open' AND grade = 0 命中 0 行（不是把 NULL 写成 0）",
              zero_open == 0, str(zero_open))
open_rows = store.rows(
    conn, "SELECT * FROM evidence WHERE kind = 'gate_open' AND session_id = ?", (a_session,)
)
harness.check("gate_open 恰好一行", len(open_rows) == 1, str(len(open_rows)))
if open_rows:
    ev_open = open_rows[0]
    harness.check("evidence.card_id == 夹具卡", ev_open.get("card_id") == int(a_card),
                  str(ev_open.get("card_id")))
    harness.check("evidence.source == 'user'（按钮点的，不是模型判的）",
                  ev_open.get("source") == "user", repr(ev_open.get("source")))
    harness.check("evidence.grade_kind == 'none'", ev_open.get("grade_kind") == "none",
                  repr(ev_open.get("grade_kind")))
    harness.check("evidence.detail 指向 gate_log", ev_open.get("detail") == f"gate_log={log_a}",
                  repr(ev_open.get("detail")))
# 幂等：再开一次不新增行（GC39）。
client.post(f"/api/gate/{log_a}/open")
again = int(store.scalar(
    conn,
    "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND session_id = ?",
    (a_session,), 0,
))
harness.check("再开一次不新增 evidence（幂等，GC39）", again == 1, str(again))
# 出口 6 的反向控制：gate_attempt 那条必须是 grade=1（不是 NULL、不是 0）。
att_grade = store.rows(
    conn, "SELECT * FROM evidence WHERE kind = 'gate_attempt' AND session_id = ?", (a_session,)
)
harness.check("控制组：gate_attempt 恰好一行且 grade == 1.0",
              len(att_grade) == 1 and att_grade[0].get("grade") == 1.0,
              str([(r.get("grade"), r.get("grade_kind")) for r in att_grade]))
harness.check("控制组：gate_attempt 的 grade IS NOT NULL（与 open 分得开）",
              int(store.scalar(
                  conn,
                  "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_attempt' "
                  "  AND session_id = ? AND grade IS NOT NULL",
                  (a_session,), 0)) == 1, "")

conn.close()
sys.exit(harness.finish("m2g_08_e2e"))
