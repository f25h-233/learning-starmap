from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
from harness import check

settings = harness.temp_settings()
client = harness.client(settings)          # ← 触发 db.migrate（main.py:241）
from app import db, store                 # noqa: E402

conn = db.connect(settings.db_path)

# 夹具：一个学科 + 它自带的 inbox 节点 + 两个正常 leaf 节点
sid = store.ensure_subject(conn, "m3-store", "M3 落库")
inbox_id = store.inbox_node(conn, sid)
n1 = store.insert_node(conn, sid, "一、有理函数的积分")
n2 = store.insert_node(conn, sid, "二、分部积分法")
sess_id = store.create_session(conn, sid, title="落库测试")

# ① 迁移真的加上了两列
cols_quiz = [r["name"] for r in conn.execute("PRAGMA table_info(quiz)")]
check("quiz.session_id 已加", "session_id" in cols_quiz)
cols_item = [r["name"] for r in conn.execute("PRAGMA table_info(quiz_item)")]
check("quiz_item.evidence_id 已加", "evidence_id" in cols_item)
# 版本号跟着仓库里的迁移走（m15_01 的教训）：断言「至少到 12」，不钉死 == 12
check("schema_version >= 12",
      db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0) >= 12)

# ② insert_quiz 缺省值：mode=practice / status=active / created_at 非空
qid = store.insert_quiz(conn, {"subject_id": sid, "session_id": sess_id, "title": "小测"})
row = store.get_quiz(conn, qid)
check("quiz 缺省 mode", row["mode"] == "practice")
check("quiz 缺省 status", row["status"] == "active")
check("quiz 有 session_id", row["session_id"] == sess_id)
check("quiz 有 created_at", bool(row["created_at"]))

# ③ quiz_items 按 ord 排序（乱序插入，留好返回的 id 给 ④ 用）
store.insert_quiz_item(conn, {"quiz_id": qid, "ord": 2, "node_id": n1})
iid_ord0 = store.insert_quiz_item(conn, {"quiz_id": qid, "ord": 0, "node_id": n2})
store.insert_quiz_item(conn, {"quiz_id": qid, "ord": 1, "node_id": n1})
check("按 ord 升序", [i["ord"] for i in store.quiz_items(conn, qid)] == [0, 1, 2])
check("quiz_item 缺省 status", store.quiz_items(conn, qid)[0]["status"] == "pending")
check("quiz_item 缺省 rating", store.quiz_items(conn, qid)[0]["rating"] == 1200.0)

# ④ update_quiz_item 白名单：写不在名单里的列不生效、不抛
store.update_quiz_item(conn, iid_ord0, {"status": "answered", "quiz_id": 9999})
check("status 更新", store.quiz_items(conn, qid)[0]["status"] == "answered")
check("quiz_id 没被改", store.quiz_items(conn, qid)[0]["quiz_id"] == qid)

# ⑤ update_quiz_status('done') 写 finished_at
store.update_quiz_status(conn, qid, "done")
check("done 写 finished_at", bool(store.get_quiz(conn, qid)["finished_at"]))

# ⑥ problem_pool 排除 inbox 与 node_id 为空的题，且按 cursor 轮转
#    （造 3 条：inbox 一条 / node NULL 一条 / 正常两条）
store.insert_problem(conn, {"subject_id": sid, "node_id": inbox_id, "stem": "落进 inbox 的题"})
store.insert_problem(conn, {"subject_id": sid, "node_id": None, "stem": "没挂知识点的题"})
store.insert_problem(conn, {"subject_id": sid, "node_id": n1, "stem": "把被积函数拆成部分分式"})
store.insert_problem(conn, {"subject_id": sid, "node_id": n2, "stem": "用分部积分求 ∫x e^x dx"})
pool = store.problem_pool(conn, sid, after_id=0, limit=10)
check("pool 不含 inbox", all(p["node_id"] != inbox_id for p in pool))
check("pool 不含 node NULL", all(p["node_id"] is not None for p in pool))
first = store.problem_pool(conn, sid, after_id=pool[0]["id"], limit=10)
check("cursor 之后不再返回它", all(p["id"] != pool[0]["id"] for p in first))

# ⑦ 预算表有 quiz_gen
check("quiz_gen 预算", settings.token_budget("quiz_gen") == 16000)
check("grade 预算仍在", settings.token_budget("grade") == 8000)

conn.close()
raise SystemExit(harness.finish("m3_00_store"))
