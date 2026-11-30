#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-6：闸门落库 `record()` / 取卡 `card_for()` / `apply_attempt()` / `apply_open()`。

对应 brief 步骤 3.3 的 8 条：
  ① `record()` 放行也写一行：`decision='pass'`、`reason` 正确（GC41）
  ② `record()` 命中：`matched_card_ids` 是 JSON 数组，含**全部** card id
  ③ 迁移后 `gate_log` 有 `reason` / `strictness` 两列
  ④ `apply_open` 写 `evidence(kind='gate_open', grade IS NULL)`（GC7 / D2）
  ⑤ `apply_open` 调用两次 → `evidence` 只有一行（GC39）
  ⑥ `apply_attempt` 写 `gate_attempt(grade=1.0, grade_kind='binary')`
  ⑦ `apply_attempt` 两次 → `already=True`，`evidence` 只有一行（GC39）
  ⑧ `card_for()` 在卡被归档后返回 None

两条语义陷阱在这里用**行为**钉死，而不是靠读代码：
  - ④ 同时断言 `grade IS NULL` 命中 1 行、`grade = 0` 命中 **0 行**。
    只写其中一条的话，「NULL 实现」和「0 实现」各能骗过一半断言。
  - ⑤/⑦ 记下调用前后的行数与最大 id：只断言「返回 already=True」抓不到
    「照样插了一行」的假幂等。

全部纯本地：不调模型、不联网（GC33）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
# 起一次 app 是为了跑迁移（0001–0010 全部生效）——③ 靠它。
client = harness.client(settings)

from app import db, store
from app.services import gate

conn = db.connect(settings.db_path)

QUERY_A = "罗尔定理是啥来着"

#: 无关填充节点。gram 不与提问重叠——与 m2g_01 同夹具，保证
#: `decide()` 在这里真的命中（IDF 分母与节点命中都经过真实实现）。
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

subject_id = store.ensure_subject(conn, "gate-record", "闸门落库")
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
card_stuck = new_card(signal="stuck_then_solved", title="先回想当时的绕法")

session_id = store.create_session(conn, subject_id, title="落库")

# 用真实 decide() 造命中决策：排序 = 错过的 > 卡过的。
d_block = gate.decide(conn, session_id, QUERY_A)

print("① record() 放行也写一行：decision='pass'、reason 正确（GC41）")
msg_pass = store.add_message(conn, session_id, "user", "今天天气不错")
d_pass = gate.Decision(
    matched=False, reason="no_question", score=0.0,
    node_cover=0.5, strictness="medium",
)
log_pass = gate.record(
    conn, d_pass, session_id=session_id,
    message_id=int(msg_pass["id"]), phase="chat",
)
row_pass = store.one(conn, "SELECT * FROM gate_log WHERE id = ?", (log_pass,))
harness.check("record() 返回新行 id（pass 行也写）",
              isinstance(log_pass, int) and log_pass > 0, repr(log_pass))
harness.check("decision == 'pass'", row_pass["decision"] == "pass", repr(row_pass["decision"]))
harness.check("reason == 'no_question'", row_pass["reason"] == "no_question",
              repr(row_pass["reason"]))
harness.check("matched_card_ids == '[]'", row_pass["matched_card_ids"] == "[]",
              repr(row_pass["matched_card_ids"]))
harness.check("message_id / session_id 记对",
              (row_pass["message_id"], row_pass["session_id"])
              == (int(msg_pass["id"]), session_id),
              str((row_pass["message_id"], row_pass["session_id"])))
harness.check("threshold / strictness / phase 落库",
              (row_pass["threshold"], row_pass["strictness"], row_pass["phase"])
              == (0.5, "medium", "chat"),
              str((row_pass["threshold"], row_pass["strictness"], row_pass["phase"])))
harness.check("decision 列的取值只在封闭集里", row_pass["decision"] in ("block", "pass"),
              repr(row_pass["decision"]))

print("② record() 命中：matched_card_ids 是 JSON 数组，含全部 card id")
harness.check("夹具确实命中（decide → blocked）",
              d_block.matched is True and d_block.reason == "blocked",
              f"{d_block.matched}/{d_block.reason}")
harness.check("夹具给了两张可递的卡（不是只有 top1）", len(d_block.cards) == 2,
              str([c.get("id") for c in d_block.cards]))
msg_block = store.add_message(conn, session_id, "user", QUERY_A)
log_block = gate.record(
    conn, d_block, session_id=session_id, message_id=int(msg_block["id"]),
)
row_block = store.one(conn, "SELECT * FROM gate_log WHERE id = ?", (log_block,))
parsed = json.loads(row_block["matched_card_ids"])
harness.check("decision == 'block'", row_block["decision"] == "block",
              repr(row_block["decision"]))
harness.check("reason == 'blocked'", row_block["reason"] == "blocked",
              repr(row_block["reason"]))
harness.check("matched_card_ids 是 JSON 数组", isinstance(parsed, list), repr(parsed))
harness.check("数组里的 id 都是 int", all(isinstance(i, int) for i in parsed), repr(parsed))
harness.check("数组含**全部**命中的卡（顺序 = decision.cards）",
              parsed == [int(c["id"]) for c in d_block.cards],
              f"{parsed} != {[int(c['id']) for c in d_block.cards]}")
harness.check("top1 是 error_corrected 那张",
              parsed and parsed[0] == card_err, f"{parsed} / err={card_err}")
harness.check("第二张也在（证明不是只存 top1）", card_stuck in parsed, repr(parsed))
harness.check("score / threshold / strictness 随决策落库",
              (row_block["score"], row_block["threshold"], row_block["strictness"])
              == (float(d_block.score), float(d_block.node_cover), d_block.strictness),
              str((row_block["score"], row_block["threshold"], row_block["strictness"])))

print("③ 迁移后 gate_log 有 reason / strictness 两列")
cols = {r["name"]: r for r in conn.execute("PRAGMA table_info(gate_log)")}
harness.check("有 reason 列且类型 TEXT",
              "reason" in cols and str(cols["reason"]["type"]).upper() == "TEXT",
              str(sorted(cols)))
harness.check("有 strictness 列且类型 TEXT",
              "strictness" in cols and str(cols["strictness"]["type"]).upper() == "TEXT",
              str(sorted(cols)))
harness.check("两列都可空（notnull == 0）",
              cols["reason"]["notnull"] == 0 and cols["strictness"]["notnull"] == 0,
              str((cols["reason"]["notnull"], cols["strictness"]["notnull"])))
schem = store.one(
    conn, "SELECT name FROM schema_version WHERE version = 10", ()
)
harness.check("schema_version 记了 0010_gate_reason.sql",
              schem is not None and schem["name"] == "0010_gate_reason.sql", str(schem))


def evidence_rows(kind: str, *, session: int, message_id: int | None) -> list[dict]:
    return store.rows(
        conn,
        "SELECT * FROM evidence WHERE kind = ? AND session_id = ? "
        "  AND COALESCE(message_id, -1) = COALESCE(?, -1) ORDER BY id",
        (kind, session, message_id),
    )


print("④ apply_open 写 evidence(kind='gate_open', grade IS NULL)（GC7 / D2）")
card_open = gate.card_for(conn, log_block)
harness.check("card_for() 先取到 top1 卡（正例，防 ⑧ 是空守卫）",
              card_open is not None and int(card_open["id"]) == card_err,
              str(card_open and card_open.get("id")))
opened = gate.apply_open(conn, log_block, session_id=session_id)
harness.check("apply_open() 返回卡片正文 dict",
              isinstance(opened, dict) and int(opened["id"]) == card_err, str(opened))
rows_open = evidence_rows("gate_open", session=session_id,
                          message_id=int(msg_block["id"]))
harness.check("gate_open 恰好一行", len(rows_open) == 1, str(len(rows_open)))
ev_open = rows_open[0] if rows_open else {}
# 这一条是本任务的核心：SQL 直接问「grade 是不是 NULL」，而不是拿 Python 的
# `is None` 代替（那会把「列里是 0」之外的 NULL/0 混淆风险挡在 SQL 之外）。
null_count = store.scalar(
    conn,
    "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND grade IS NULL",
    (), 0,
)
zero_count = store.scalar(
    conn,
    "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND grade = 0",
    (), 0,
)
harness.check("SQL: kind='gate_open' AND grade IS NULL 命中 1 行",
              null_count == 1, str(null_count))
harness.check("SQL: kind='gate_open' AND grade = 0 命中 0 行（不是把 NULL 写成 0）",
              zero_count == 0, str(zero_count))
harness.check("Python 侧读出的 grade is None", ev_open.get("grade") is None,
              repr(ev_open.get("grade")))
harness.check("grade_kind == 'none'", ev_open.get("grade_kind") == "none",
              repr(ev_open.get("grade_kind")))
harness.check("source == 'user'（用户按钮点的）", ev_open.get("source") == "user",
              repr(ev_open.get("source")))
harness.check("card_id / node_id / message_id 记对",
              (ev_open.get("card_id"), ev_open.get("node_id"), ev_open.get("message_id"))
              == (card_err, node_id, int(msg_block["id"])),
              str((ev_open.get("card_id"), ev_open.get("node_id"),
                   ev_open.get("message_id"))))
harness.check("detail 指向 gate_log",
              ev_open.get("detail") == f"gate_log={log_block}",
              repr(ev_open.get("detail")))

print("⑤ apply_open 调用两次 → evidence 只有一行（GC39）")
before_count = len(evidence_rows("gate_open", session=session_id,
                                 message_id=int(msg_block["id"])))
before_max = store.scalar(conn, "SELECT MAX(id) FROM evidence", (), 0)
opened2 = gate.apply_open(conn, log_block, session_id=session_id)
after_count = len(evidence_rows("gate_open", session=session_id,
                                message_id=int(msg_block["id"])))
after_max = store.scalar(conn, "SELECT MAX(id) FROM evidence", (), 0)
harness.check("第二次调用仍返回同一张卡（不是 None）",
              isinstance(opened2, dict) and int(opened2["id"]) == card_err, str(opened2))
harness.check("evidence 行数没变（1 → 1）", before_count == after_count == 1,
              f"{before_count} → {after_count}")
harness.check("evidence 最大 id 没变（第二次真的没插行）", before_max == after_max,
              f"{before_max} → {after_max}")

# message_id 为 NULL 的闸门记录走 COALESCE 分支：两次也只写一行。
msg_none = None
log_none = gate.record(conn, d_block, session_id=session_id, message_id=msg_none)
returned_none = gate.apply_open(conn, log_none, session_id=session_id)
gate.apply_open(conn, log_none, session_id=session_id)
rows_none = evidence_rows("gate_open", session=session_id, message_id=None)
harness.check("message_id 为 NULL 时 apply_open 也返回卡片",
              isinstance(returned_none, dict), str(returned_none))
harness.check("message_id 为 NULL 时两次调用仍只有一行",
              len(rows_none) == 1, str(len(rows_none)))

print("⑥ apply_attempt 写 gate_attempt(grade=1.0, grade_kind='binary')")
attempt = gate.apply_attempt(conn, log_block, session_id=session_id)
rows_att = evidence_rows("gate_attempt", session=session_id,
                         message_id=int(msg_block["id"]))
harness.check("返回 {ok: True, already: False, evidence_id}",
              attempt.get("ok") is True and attempt.get("already") is False
              and isinstance(attempt.get("evidence_id"), int), str(attempt))
harness.check("gate_attempt 恰好一行", len(rows_att) == 1, str(len(rows_att)))
ev_att = rows_att[0] if rows_att else {}
harness.check("grade == 1.0", ev_att.get("grade") == 1.0, repr(ev_att.get("grade")))
harness.check("grade_kind == 'binary'", ev_att.get("grade_kind") == "binary",
              repr(ev_att.get("grade_kind")))
harness.check("source == 'user'", ev_att.get("source") == "user",
              repr(ev_att.get("source")))
harness.check("card_id / node_id 记对",
              (ev_att.get("card_id"), ev_att.get("node_id")) == (card_err, node_id),
              str((ev_att.get("card_id"), ev_att.get("node_id"))))
harness.check("detail 指向 gate_log",
              ev_att.get("detail") == f"gate_log={log_block}",
              repr(ev_att.get("detail")))

print("⑦ apply_attempt 两次 → already=True，evidence 只有一行（GC39）")
before_att = len(evidence_rows("gate_attempt", session=session_id,
                               message_id=int(msg_block["id"])))
before_att_max = store.scalar(conn, "SELECT MAX(id) FROM evidence", (), 0)
attempt2 = gate.apply_attempt(conn, log_block, session_id=session_id)
after_att = len(evidence_rows("gate_attempt", session=session_id,
                              message_id=int(msg_block["id"])))
after_att_max = store.scalar(conn, "SELECT MAX(id) FROM evidence", (), 0)
harness.check("第二次返回 already=True", attempt2.get("already") is True, str(attempt2))
harness.check("第二次 evidence_id == 第一次",
              attempt2.get("evidence_id") == attempt.get("evidence_id"),
              f"{attempt2.get('evidence_id')} / {attempt.get('evidence_id')}")
harness.check("evidence 行数没变（1 → 1）", before_att == after_att == 1,
              f"{before_att} → {after_att}")
harness.check("evidence 最大 id 没变（第二次真的没插行）",
              before_att_max == after_att_max, f"{before_att_max} → {after_att_max}")

print("⑧ card_for() 在卡被归档后返回 None")
harness.check("归档前 card_for() 有卡",
              gate.card_for(conn, log_block) is not None, "")
store.set_card_status(conn, card_err, "deprecated")
archived = store.get_card(conn, card_err)
harness.check("卡状态确实是 deprecated（不是 'archived'）",
              archived is not None and archived["status"] == "deprecated",
              str(archived and archived.get("status")))
harness.check("归档后 card_for() 返回 None",
              gate.card_for(conn, log_block) is None,
              str(gate.card_for(conn, log_block)))
harness.check("不存在的 gate_log id → None",
              gate.card_for(conn, 999999) is None, "")
harness.check("放行行（matched_card_ids 空）→ None",
              gate.card_for(conn, log_pass) is None, "")

conn.close()
sys.exit(harness.finish("m2g_03_record"))
