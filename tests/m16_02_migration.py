#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T2：迁移 0009 —— gate_log 两列、card 一列、evidence 放开 kind、session_receipt。"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()

from app import db, store


# 必须定义在文件头：brief 正文的第 ④ 段会调用它，函数定义留在后面就是 NameError。
def _try_kind(conn, sid, kind):
    try:
        store.add_evidence(conn, kind, session_id=sid)
        return True
    except Exception:
        return False


conn = db.connect(settings.db_path)
# ⚠️ 顺序要紧：`db.migrate` 先跑，`ran` 才有内容。`harness.client()` 内部也会 migrate，
# 放在前面会让 `ran == []`，于是「0009 跑过了」那条断言检查的其实是「不重复执行」——两条都假绿。
ran = db.migrate(conn)
# T2 要 get_subject("math")，而学科只在 create_app 里 ensure_subject。
# 这里**不用 harness.client()**：那会多起一个 app，且它内部的 migrate 会让上面的 ran 失去意义。
store.ensure_subject(conn, "math", "高等数学")

print("① 0009 跑过了，且只跑一次")
harness.check("0009_tutor.sql 在已执行列表里", "0009_tutor.sql" in ran, str(ran))
harness.check("再跑一次不重复执行", db.migrate(conn) == [], str(db.migrate(conn)))
# 版本号跟着仓库里的迁移走：本套件验的是 0009 跑过了且不重复执行，不是「永远停在 9」。
# 写死数字会让每加一个迁移就莫名变红（0010 实测）。
version_max = db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0)
latest = max(int(p.name.split("_", 1)[0]) for p in (Path(__file__).resolve().parent.parent / "app" / "migrations").glob("*.sql"))
harness.check("schema_version 到最新", version_max == latest, str(version_max))

print("② gate_log 两列")
cols = {row["name"] for row in conn.execute("PRAGMA table_info(gate_log)")}
harness.check("threshold 有", "threshold" in cols, str(sorted(cols)))
harness.check("phase 有", "phase" in cols, str(sorted(cols)))

print("③ card.source_quote_verified")
ccols = {row["name"] for row in conn.execute("PRAGMA table_info(card)")}
harness.check("source_quote_verified 有", "source_quote_verified" in ccols, str(sorted(ccols)))

print("④ evidence 放开 kind：三种 tutor_* 与 gate_attempt 都能写")
math = store.get_subject(conn, "math")
mid = int(math["id"])
sid = store.create_session(conn, mid, title="迁移测试")
card_id = store.insert_card(
    conn,
    {
        "subject_id": mid,
        "session_id": sid,
        "card_type": "move",
        "title": "看到分子分母同时趋零先判型",
        "trigger_text": "0/0",
        "action": "先判型",
    },
)
conn.execute("DELETE FROM evidence")
conn.commit()
store.add_evidence(conn, "session_turn", card_id=card_id, session_id=sid, detail="抽卡来源")
for kind in ("tutor_verify", "tutor_attempt", "tutor_skip"):
    store.add_evidence(conn, kind, session_id=sid, detail=kind)
rows = db.rows(conn, "SELECT kind FROM evidence WHERE session_id = ? ORDER BY id", (sid,))
harness.check(
    "三种 tutor_* 都能写进去",
    [r["kind"] for r in rows] == ["session_turn", "tutor_verify", "tutor_attempt", "tutor_skip"],
    str([r["kind"] for r in rows]),
)
harness.check("gate_attempt 仍然允许", _try_kind(conn, sid, "gate_attempt"), "")

print("⑤ evidence 的旧索引还在、新索引也在")
idx = {row["name"] for row in conn.execute("PRAGMA index_list(evidence)")}
harness.check("ix_evidence_card 还在", "ix_evidence_card" in idx, str(sorted(idx)))
harness.check("ix_evidence_session_kind 在", "ix_evidence_session_kind" in idx, str(sorted(idx)))

print("⑥ session_receipt：预览 → 保存")
harness.check("还没有收据时返回 None", store.get_receipt(conn, sid) is None)
payload = {"sections": {"goal": "弄懂换元", "cards": [card_id]}}
store.save_receipt(conn, sid, payload, status="preview", model="mock")
got = store.get_receipt(conn, sid)
harness.check("预览版读得回", got and got["status"] == "preview", str(got and got["status"]))
harness.check("payload 解成了 dict", isinstance(got["payload"], dict) and got["payload"]["sections"]["cards"] == [card_id], str(got["payload"]))
harness.check("预览时 saved_at 为空", got["saved_at"] is None, str(got["saved_at"]))

store.save_receipt(conn, sid, payload, status="saved", model="mock")
got2 = store.get_receipt(conn, sid)
harness.check("同一场只有一份（覆盖不是新增）",
              db.scalar(conn, "SELECT COUNT(*) FROM session_receipt WHERE session_id = ?", (sid,), 0) == 1)
harness.check("状态变 saved", got2["status"] == "saved", str(got2["status"]))
harness.check("saved_at 有值", bool(got2["saved_at"]), str(got2["saved_at"]))

print("⑦ 会话删掉，收据跟着走（外键 CASCADE）")
conn.execute("PRAGMA foreign_keys=ON")
conn.execute("DELETE FROM session WHERE id = ?", (sid,))
conn.commit()
harness.check("收据被级联删除", store.get_receipt(conn, sid) is None)

print("⑧ latest_tutor_meta：按 id 倒序取最后一条带 meta.tutor 的 assistant 消息")
sid2 = store.create_session(conn, mid, title="教学状态")
harness.check("没有消息时返回 None", store.latest_tutor_meta(conn, sid2) is None)
store.add_message(conn, sid2, "user", "这道题怎么想")
store.add_message(conn, sid2, "assistant", "先看条件")
harness.check("普通 assistant 消息不算", store.latest_tutor_meta(conn, sid2) is None)
m_state = store.add_message(conn, sid2, "assistant", "第一步", meta={"tutor": {"phase": "WAIT_FEEDBACK"}})
row = store.latest_tutor_meta(conn, sid2)
harness.check("读到带状态的那条", bool(row) and row["message_id"] == int(m_state["id"]), str(row))
harness.check("tutor 原样带出", bool(row) and row["tutor"]["phase"] == "WAIT_FEEDBACK", str(row and row["tutor"]))
store.add_message(conn, sid2, "user", "我把 tutor 这个词写进正文")
store.add_message(conn, sid2, "assistant", "第二条", meta={"other": 1})
harness.check(
    "后一条不带 tutor 不覆盖、user 消息不算",
    store.latest_tutor_meta(conn, sid2)["message_id"] == int(m_state["id"]),
    str(store.latest_tutor_meta(conn, sid2)),
)
m_new = store.add_message(conn, sid2, "assistant", "第二步", meta={"tutor": {"phase": "COMPLETE"}})
harness.check(
    "新消息覆盖旧状态",
    store.latest_tutor_meta(conn, sid2)["message_id"] == int(m_new["id"]),
    str(store.latest_tutor_meta(conn, sid2)),
)

print("⑨ v8 老库升级：evidence 旧行逐字段原样带过去")
MIGRATIONS = Path(__file__).resolve().parent.parent / "app" / "migrations"
legacy = harness.temp_dir() / "migrations_v8"
legacy.mkdir(parents=True, exist_ok=True)
for path in sorted(MIGRATIONS.glob("*.sql")):
    if int(path.name.split("_", 1)[0]) < 9:
        shutil.copy(path, legacy)

legacy_settings = harness.temp_settings()
old = db.connect(legacy_settings.db_path)
db.migrate(old, legacy)
harness.check("老库停在 v8", db.scalar(old, "SELECT MAX(version) FROM schema_version", (), 0) == 8)
old_sid = store.ensure_subject(old, "math", "高等数学")
old_session = store.create_session(old, old_sid, title="v8 老会话")
old_card = store.insert_card(
    old, {"subject_id": old_sid, "session_id": old_session, "card_type": "move", "title": "老卡"}
)
# 外键必须有真值：problem_id / message_id 若全是 NULL，变异成 NULL 当然测不出来（真空守卫）。
# problem 表 v8 就有，message 表结构 v8/v9 一致；两者都直接裸插。
old_problem = db.insert(
    old,
    "problem",
    {
        "subject_id": old_sid,
        "session_id": old_session,
        "stem": "老题目",
        "origin": "session",
        "rating": 1200.0,
        "created_at": db.utcnow(),
        "updated_at": db.utcnow(),
    },
)
old_message = db.insert(
    old,
    "message",
    {
        "session_id": old_session,
        "seq": 1,
        "role": "assistant",
        "content": "老回答",
        "created_at": db.utcnow(),
    },
)
old.commit()
harness.check("老库造出了 problem / message 外键", old_problem > 0 and old_message > 0, f"{old_problem}/{old_message}")

# 真实库里 evidence 只有 session_turn 行（抽卡来源），message_id 92/92 非空。
# 这里五种旧 kind 各一条，**id 显式给不连续的值**——依赖自增的话，
# 「迁移时把 id 删掉」会让新表从 1 自增，恰好与 1..5 重合，变异就测不出来。
old_rows = [
    # id, kind, card_id, problem_id, message_id, grade, grade_kind, detail, source
    (1001, "session_turn", old_card, old_problem, old_message, 0.5, "partial", "抽卡来源", "ai"),
    (42, "gate_attempt", None, old_problem, old_message, 0.75, "binary", "闸门", "system"),
    (99, "gate_open", None, None, old_message, None, "none", None, "user"),
    (17, "quiz_answer", old_card, old_problem, None, 1.0, "binary", "测验", "system"),
    (3, "manual_mark", None, None, None, None, "disputed", "手工", "user"),
]
# ⚠️ 这里必须用 v8 形状的裸 SQL 造数据：新版 store.add_evidence 已经会写 node_id 列，
# 拿它往 v8 老库里插会报 `table evidence has no column named node_id`。
for row_id, kind, cid, pid, msgid, grade, gkind, detail, src in old_rows:
    db.insert(
        old,
        "evidence",
        {
            "id": row_id,
            "kind": kind,
            "card_id": cid,
            "problem_id": pid,
            "session_id": old_session,
            "message_id": msgid,
            "grade": grade,
            "grade_kind": gkind,
            "detail": detail,
            "source": src,
            "created_at": db.utcnow(),
        },
    )
old.commit()
snapshot = db.rows(
    old,
    "SELECT id, kind, card_id, problem_id, session_id, message_id, grade, grade_kind, detail, source, created_at "
    "FROM evidence ORDER BY id",
)
harness.check("老库写了 5 条旧 kind", len(snapshot) == 5, str(len(snapshot)))
harness.check(
    "老库 id 是不连续的显式值",
    [row["id"] for row in snapshot] == sorted([1001, 42, 99, 17, 3]),
    str([row["id"] for row in snapshot]),
)
harness.check(
    "老库 problem_id 有真值",
    sum(1 for row in snapshot if row["problem_id"] is not None) == 3,
    str([row["problem_id"] for row in snapshot]),
)
harness.check(
    "老库 message_id 有真值",
    sum(1 for row in snapshot if row["message_id"] is not None) == 3,
    str([row["message_id"] for row in snapshot]),
)
old.close()

up = db.connect(legacy_settings.db_path)
# 升级要用**完整**的迁移目录：legacy 里只有 <9 的文件，拿它跑当然什么都不发生。
ran = db.migrate(up, MIGRATIONS)
harness.check("老库升到 v9", any(name.startswith("0009") for name in ran), str(ran))

migrated = db.rows(
    up,
    "SELECT id, kind, card_id, problem_id, session_id, message_id, grade, grade_kind, detail, source, created_at "
    "FROM evidence ORDER BY id",
)
harness.check("旧行逐字段一字不差", migrated == snapshot, f"{migrated} != {snapshot}")
# 三列单独再钉一遍：整行相等在「夹具全空」时是真空守卫（把 INSERT 里的列换成 NULL 照样相等）。
harness.check(
    "id 逐条相等（不是重新自增的 1..5）",
    [row["id"] for row in migrated] == [3, 17, 42, 99, 1001],
    str([row["id"] for row in migrated]),
)
harness.check(
    "problem_id 逐条相等",
    [row["problem_id"] for row in migrated] == [row["problem_id"] for row in snapshot]
    and [row["problem_id"] for row in migrated] == [None, old_problem, old_problem, None, old_problem],
    str([row["problem_id"] for row in migrated]),
)
harness.check(
    "message_id 逐条相等",
    [row["message_id"] for row in migrated] == [row["message_id"] for row in snapshot]
    and [row["message_id"] for row in migrated] == [None, None, old_message, old_message, old_message],
    str([row["message_id"] for row in migrated]),
)
harness.check("新列 node_id 全为 NULL", all(row["node_id"] is None for row in db.rows(up, "SELECT node_id FROM evidence")))
try:
    store.add_evidence(up, "tutor_skip", session_id=old_session, node_id=None)
    harness.check("新 kind 在升级后的老库里可写", True)
except Exception as exc:  # noqa: BLE001 —— 失败原因原样打出来
    harness.check("新 kind 在升级后的老库里可写", False, f"{type(exc).__name__}: {exc}")
harness.check(
    "evidence_old 已删",
    db.one(up, "SELECT name FROM sqlite_master WHERE name = 'evidence_old'") is None,
)
harness.check(
    "evidence 三个索引齐了",
    {row["name"] for row in up.execute("PRAGMA index_list(evidence)")}
    == {"ix_evidence_card", "ix_evidence_session_kind", "ix_evidence_node"},
    str(sorted(row["name"] for row in up.execute("PRAGMA index_list(evidence)"))),
)
up.close()

conn.close()
sys.exit(harness.finish("m16_02_migration"))
