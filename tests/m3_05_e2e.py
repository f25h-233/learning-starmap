from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
from harness import check          # 本套件裸调 check()；harness 不会自动注入

settings = harness.temp_settings()
client = harness.client(settings)
from app import db, store                     # noqa: E402
from app.services import observe, quiz        # noqa: E402

conn = db.connect(settings.db_path)


def raises(exc_type, fn) -> bool:
    try:
        fn()
    except exc_type:
        return True
    except Exception:
        return False
    return False


# 夹具：4 个节点各 1 条好题
sid = store.ensure_subject(conn, "m3-e2e", "M3 端到端")
nodes = [store.insert_node(conn, sid, f"端到端知识点{i}") for i in range(1, 5)]
sess = store.create_session(conn, sid, title="e2e 测试")
for node_id, stem in zip(nodes, ["求 ∫x²·e^x dx", "把 (x²+1)/(x(x−2)²) 拆成部分分式",
                                 "判断级数 ∑1/n² 是否收敛", "求 y=x³−3x 的极值"]):
    store.insert_problem(conn, {"subject_id": sid, "node_id": node_id, "stem": stem,
                                "stuck": "卡住", "breakthrough": "想通了", "origin": "session"})
pool = store.problem_pool(conn, sid, limit=3)

# ① 交错负例先跑（此时 quiz 表干净）：3 题全同一个节点 → 两次都坏 → QuizError
n_quiz_before = db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": pool[0]["id"], "stem": f"同节点第 {i} 题（够长的题干占位）",
     "difficulty": 1, "points": ["要点一"], "hint": None} for i in range(3)
]}))
check("全同节点两次都坏 → QuizError", raises(quiz.QuizError, lambda: quiz.generate(
    conn, settings, subject_id=sid, session_id=sess, n=3)))
check("失败不留半份测验",
      db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0) == n_quiz_before)

# ② 正例：3 题跨 3 个节点
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": pool[i]["id"], "stem": f"端到端变式题 {i + 1}：换数值后的同类题",
     "difficulty": i, "points": ["要点甲", "要点乙"], "hint": None} for i in range(3)
]}))
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "要点甲", "hit": True, "note": "写到了"},
               {"point": "要点乙", "hit": False, "note": "没写"}],
    "alt_correct": False, "unreadable": False, "comment": "路子对，后半截没收尾。",
}))
out = quiz.generate(conn, settings, subject_id=sid, session_id=sess, n=3)
items = store.quiz_items(conn, out["quiz_id"])
check("3 题落地", len(items) == 3)
check("交错是校验出来的：覆盖 ≥2 节点", len({i["node_id"] for i in items}) >= 2)

# ③ 第 1 题：文字作答 → judged，evidence 有 grade
r1 = quiz.judge_item(conn, settings, quiz_id=out["quiz_id"],
                     item_id=items[0]["id"], answer_text="先合并再套公式")
check("文字作答判出结果", r1["status"] == "judged")
check("evidence 有 grade", db.scalar(
    conn, "SELECT grade FROM evidence WHERE id = ?", (r1["evidence_id"],), None) is not None)

# ④ 第 2 题：纯图片作答 → judged，answer_image 归一成 /media/
png = settings.images_dir / "e2e-answer.png"
png.write_bytes(b"fake-png-bytes")     # _encode_image 压不动就原样发，不要求真 PNG
r2 = quiz.judge_item(conn, settings, quiz_id=out["quiz_id"],
                     item_id=items[1]["id"], answer_text="", image_paths=[str(png)])
check("图片作答判出结果", r2["status"] == "judged")
check("answer_image 是 /media/ 路径", db.scalar(
    conn, "SELECT answer_image FROM quiz_item WHERE id = ?", (items[1]["id"],), "") == "/media/e2e-answer.png")

# ⑤ 第 3 题：作答后复议 → disputed / grade NULL / grade_kind='disputed'
r3 = quiz.judge_item(conn, settings, quiz_id=out["quiz_id"],
                     item_id=items[2]["id"], answer_text="我觉得是这样")
quiz.dispute_item(conn, out["quiz_id"], items[2]["id"])
check("复议后 status=disputed", db.scalar(
    conn, "SELECT status FROM quiz_item WHERE id = ?", (items[2]["id"],)) == "disputed")
check("复议后 evidence.grade 为 NULL", db.scalar(
    conn, "SELECT grade FROM evidence WHERE id = ?", (r3["evidence_id"],), "missing") is None)
check("复议后 grade_kind='disputed'", db.scalar(
    conn, "SELECT grade_kind FROM evidence WHERE id = ?", (r3["evidence_id"],)) == "disputed")

# ⑥ 指标：answered 3 / disputed 1
prog = quiz.quiz_progress(store.quiz_items(conn, out["quiz_id"]))
check("3 题都交过答案", prog["answered"] == 3)
check("其中 1 题复议", prog["disputed"] == 1)
summary = observe.summary(conn, sid)
check("observe.quiz_answered = 3", summary["quiz_answered"] == 3)
check("observe.quiz_disputed = 1", summary["quiz_disputed"] == 1)

# ⑦ 「已掌握」只算 judged 且未 disputed：avg 是**这两道**的均值，不含 disputed 那道
expected_avg = (r1["grade"] + r2["grade"]) / 2
check("avg 来自 2 道有效题",
      prog["avg"] is not None and abs(prog["avg"] - expected_avg) < 1e-9)

# ⑦b get_quiz_state 的三条补充契约
#     T3 审查指出：stem 映射、unreadable 映射、dispute_item 对未判分题的拒绝，
#     在 T3 brief 与 T5 brief 里都**没有任何断言**——这里补上，否则它们是空守卫。
st = quiz.get_quiz_state(conn, out["quiz_id"])
check("state 的每题都带 stem", all(i["stem"] for i in st["items"]))
check("已清晰判分的题 unreadable 为 False",
      all(i["unreadable"] is False for i in st["items"]))
check("state 的 item 不含 judged_json 原始键",
      all("judged_json" not in i for i in st["items"]))
pending_id = store.insert_quiz_item(conn, {
    "quiz_id": out["quiz_id"], "problem_id": items[0]["problem_id"],
    "node_id": items[0]["node_id"], "ord": 9,
})
check("未判分的题不能复议（QuizError）",
      raises(quiz.QuizError, lambda: quiz.dispute_item(conn, out["quiz_id"], pending_id)))

# ⑦c 模板的「看不清」分支（D-D：看不清不算做错，必须给重交入口）。
#     T5 审查指出这条分支零覆盖——它守的是「不许把看不清判成错」这个用户决策。
#     直接造一条 unreadable 的判分记录，比走模型更确定（模型未必每次都给 unreadable）。
store.insert_quiz_item(conn, {
    "quiz_id": out["quiz_id"], "problem_id": items[0]["problem_id"],
    "node_id": items[0]["node_id"], "ord": 10,
    "judged_json": json.dumps({"points": ["要点甲"], "hint": None, "judged": {
        "points": [{"point": "要点甲", "hit": False, "note": "图上看不清"}],
        "comment": "这张图上有两步看不清。", "alt_correct": False, "unreadable": True,
    }}, ensure_ascii=False),
})
html_b = client.get(f"/chat?subject=m3-e2e&session_id={sess}&quiz={out['quiz_id']}").text
check("看不清的题渲染出重交入口",
      "quiz-unreadable" in html_b and "再交一次" in html_b,
      "模板里的 unreadable 分支没生效")

# ⑧ GC43：**测验操作**不新增 message（不是「整个系统从没写过消息」）。
#    用前后对比而不是裸 `== 0`：后者把「别的功能写了消息」也算进来，
#    将来谁给会话创建加一句欢迎语，这条会红在一个与测验无关的地方。
m_before = db.scalar(conn, "SELECT COUNT(*) FROM message", (), 0)
qa = quiz.judge_item(conn, settings, quiz_id=out["quiz_id"],
                     item_id=store.insert_quiz_item(conn, {
                         "quiz_id": out["quiz_id"], "problem_id": items[0]["problem_id"],
                         "node_id": items[0]["node_id"], "ord": 8,
                     }), answer_text="再答一遍看看会不会写消息")
quiz.dispute_item(conn, out["quiz_id"], qa["item_id"])
quiz.get_quiz_state(conn, out["quiz_id"])
check("message 表零新增（GC43）",
      db.scalar(conn, "SELECT COUNT(*) FROM message", (), 0) == m_before)

raise SystemExit(harness.finish("m3_05_e2e"))
