from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
from harness import check

settings = harness.temp_settings()
client = harness.client(settings)            # ← 触发 db.migrate（main.py:241）
from app import db, store                     # noqa: E402
from app.services import quiz                 # noqa: E402

conn = db.connect(settings.db_path)


def raises(exc_type, fn) -> bool:
    try:
        fn()
    except exc_type:
        return True
    except Exception:
        return False
    return False


# 夹具：直接建 quiz + item（不经过 generate——出题由 m3_01 单独验）
sid = store.ensure_subject(conn, "m3-judge", "M3 判分")
node_id = store.insert_node(conn, sid, "一、有理函数的积分")
sess = store.create_session(conn, sid, title="判分测试")
q_problem_id = store.insert_problem(conn, {
    "subject_id": sid, "node_id": node_id, "origin": "quiz",
    "stem": "把 (x²−x+1)/(x(x−1)²) 拆成部分分式并求 A、B、C",
})
qid = store.insert_quiz(conn, {"subject_id": sid, "session_id": sess, "title": "判分小测"})


def mk_item(ord_: int, points: list[str]) -> int:
    """每个断言用**独立**的 item：判过一次就幂等，复用会互相污染。"""
    return store.insert_quiz_item(conn, {
        "quiz_id": qid, "problem_id": q_problem_id, "node_id": node_id, "ord": ord_,
        "judged_json": json.dumps({"points": points, "hint": None}, ensure_ascii=False),
    })


iid = mk_item(0, ["写出待定式", "定系数", "处理重根"])

# ① 正常判分：3 个要点命中 2 个 → grade=0.667 / partial
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [
        {"point": "写出待定式", "hit": True, "note": "三项都写了"},
        {"point": "定系数", "hit": True, "note": "A、C 对了"},
        {"point": "处理重根", "hit": False, "note": "B 没求"},
    ],
    "alt_correct": False,
    "comment": "路子对，重根那一项没收尾。",
}))
res = quiz.judge_item(conn, settings, quiz_id=qid, item_id=iid,
                      answer_text="A/x + B/(x−1) + C/(x−1)²")
check("grade 折分", abs(res["grade"] - 2/3) < 1e-6)
check("grade_kind=partial", res["grade_kind"] == "partial")
check("status=judged", res["status"] == "judged")
ev = db.one(conn, "SELECT * FROM evidence WHERE id = ?", (res["evidence_id"],))
check("evidence kind", ev["kind"] == "quiz_answer")
check("evidence grade", abs(ev["grade"] - 2/3) < 1e-6)
check("evidence node_id 来自题目", ev["node_id"] == node_id)
check("evidence problem_id 指向 quiz 生成的题", ev["problem_id"] == q_problem_id)
check("quiz_item.evidence_id 回指", db.scalar(conn,
      "SELECT evidence_id FROM quiz_item WHERE id = ?", (iid,)) == res["evidence_id"])

# ② 全对 → grade=1.0 / binary；全错 → 0.0 / binary（**真作答过的 0 分**，与 unreadable 的 NULL 不同）
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "写出待定式", "hit": True, "note": "三项都在"}],
    "alt_correct": False, "unreadable": False, "comment": "对。",
}))
all_hit = quiz.judge_item(conn, settings, quiz_id=qid, item_id=mk_item(10, ["写出待定式"]),
                          answer_text="A/x + B/(x−1) + C/(x−1)²")
check("全对 → 1.0", all_hit["grade"] == 1.0)
check("全对 → binary", all_hit["grade_kind"] == "binary")

harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "写出待定式", "hit": False, "note": "通篇没写分解式"}],
    "alt_correct": False, "unreadable": False, "comment": "还没动笔。",
}))
all_miss = quiz.judge_item(conn, settings, quiz_id=qid, item_id=mk_item(11, ["写出待定式"]),
                           answer_text="不知道从哪下手")
check("全错 → 0.0", all_miss["grade"] == 0.0)
check("全错 → binary", all_miss["grade_kind"] == "binary")
check("全错的 evidence.grade 是 0 不是 NULL", db.scalar(
    conn, "SELECT grade FROM evidence WHERE id = ?", (all_miss["evidence_id"],), "missing") == 0.0)

# ③ alt_correct=true 且 overall<0.6 → grade 抬到 0.6（GC45 的下限保护）
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "用换元", "hit": False, "note": "他没换元"},
               {"point": "写出结果", "hit": False, "note": "结果对"}],
    "alt_correct": True,
    "comment": "他用了分部，结果正确。",
}))
res2 = quiz.judge_item(conn, settings, quiz_id=qid, item_id=mk_item(12, ["用换元", "写出结果"]),
                       answer_text="我用分部积分做的，结果是 −x·cos x + sin x + C")
check("替代解法不被判死", res2["grade"] >= 0.6)
check("仍记 partial", res2["grade_kind"] == "partial")

# ③b unreadable：看不清 ≠ 做错（GC7 同型纪律）
iid3 = mk_item(1, ["写出待定式", "定系数"])
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "写出待定式", "hit": False, "note": "图上看不清"},
               {"point": "定系数", "hit": False, "note": "被反光挡住"}],
    "alt_correct": False,
    "unreadable": True,
    "comment": "这张图上有两步看不清，可能是我看错了。",
}))
res3 = quiz.judge_item(conn, settings, quiz_id=qid, item_id=iid3, answer_text="",
                       image_paths=["/media/blurry.jpg"])
check("unreadable → grade 为 NULL", res3["grade"] is None)
check("unreadable → grade_kind='none'", res3["grade_kind"] == "none")
check("unreadable → status 留 answered（可重交）", res3["status"] == "answered")
ev3 = db.one(conn, "SELECT grade, grade_kind FROM evidence WHERE id = ?", (res3["evidence_id"],))
check("evidence.grade 也是 NULL（GC7）", ev3["grade"] is None)
# 重交：'answered' 不幂等，可以再判一次并得到真实分数
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "写出待定式", "hit": True, "note": "三项都写了"}],
    "alt_correct": False, "unreadable": False, "comment": "这次清楚了。",
}))
again3 = quiz.judge_item(conn, settings, quiz_id=qid, item_id=iid3, answer_text="A/x + B/(x−1) + C/(x−1)²")
check("重交拿到分", again3["grade"] == 1.0)
check("重交后 status=judged", again3["status"] == "judged")

# ④ 幂等：同一个 item 再判一次 → already=True，不新增 evidence
n_before = db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind='quiz_answer'")
again = quiz.judge_item(conn, settings, quiz_id=qid, item_id=iid, answer_text="改了")
check("重复判分 already", again.get("already") is True)
check("没有新增 evidence", db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind='quiz_answer'") == n_before)

# ⑤ 空答案 → QuizError，且不写 evidence
blank_id = mk_item(13, ["任意要点"])
n_before_blank = db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind='quiz_answer'")
check("空答案拒绝", raises(quiz.QuizError, lambda: quiz.judge_item(
    conn, settings, quiz_id=qid, item_id=blank_id, answer_text="  ")))
check("空答案没写 evidence",
      db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind='quiz_answer'") == n_before_blank)

# ⑥ 复议：status=disputed + evidence.grade=NULL + grade_kind='disputed'
d = quiz.dispute_item(conn, qid, iid)
check("status", d["status"] == "disputed")
ev2 = db.one(conn, "SELECT grade, grade_kind FROM evidence WHERE id = ?", (res["evidence_id"],))
check("复议后 grade 归 NULL（GC7）", ev2["grade"] is None)
check("复议后 grade_kind", ev2["grade_kind"] == "disputed")
# 复议幂等
check("重复复议 already", quiz.dispute_item(conn, qid, iid).get("already") is True)

# ⑥b 复议不是死路：撤销复议恢复评分与 judged（终审 Important 1）
u = quiz.undispute_item(conn, qid, iid)
check("撤销复议 status=judged", u["status"] == "judged")
check("撤销复议 grade 恢复", abs(u["grade"] - 2/3) < 1e-6)
ev_restored = db.one(conn, "SELECT grade, grade_kind FROM evidence WHERE id = ?", (res["evidence_id"],))
check("撤销后 evidence.grade 恢复", abs(ev_restored["grade"] - 2/3) < 1e-6)
check("撤销后 evidence.grade_kind=partial", ev_restored["grade_kind"] == "partial")
check("重复撤销 already", quiz.undispute_item(conn, qid, iid).get("already") is True)
# 复原成 disputed，让下面 ⑦ 的 avg 断言保持原意
quiz.dispute_item(conn, qid, iid)

# ⑦ disputed 不进「已掌握」统计
prog = quiz.quiz_progress(store.quiz_items(conn, qid))
check("avg 不含 disputed", prog["disputed"] == 1)

# ⑧ 判分带图：`/api/images` 给的是绝对路径，落库必须归一成 /media/<name>；
#    纯图片作答（无文字）也必须进得去——不能被「答案还是空的」挡回来。
#    这里不写真 PNG：`_encode_image` 压不动就原样发（chat.py:70-71），
#    本断言验的是**路径归一**与**纯图作答不报错**，与图片能否解码无关。
png = settings.images_dir / "answer-test.png"
png.write_bytes(b"fake-png-bytes")
iid_img = mk_item(2, ["看出凑微分"])
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "看出凑微分", "hit": True, "note": "照片上写了"}],
    "alt_correct": False, "unreadable": False, "comment": "看见了。",
}))
res_img = quiz.judge_item(conn, settings, quiz_id=qid, item_id=iid_img, answer_text="",
                          image_paths=[str(png)])          # 绝对路径，模拟 /api/images
check("纯图片作答能判", res_img["status"] == "judged")
check("answer_image 归一成 /media/<name>", db.scalar(
    conn, "SELECT answer_image FROM quiz_item WHERE id = ?", (iid_img,), "") == "/media/answer-test.png")

# ⑨ 判分输出形状不合格 → repair 重试一次 → 仍坏则 QuizError（不静默给 0 分）
harness.set_mock_response(settings, "grade", json.dumps({"points": "不是数组", "comment": "坏"}))
iid_bad = mk_item(3, ["要点"])
check("判分形状坏 → QuizError", raises(quiz.QuizError, lambda: quiz.judge_item(
    conn, settings, quiz_id=qid, item_id=iid_bad, answer_text="随便写点")))
check("形状坏没写 evidence", db.scalar(
    conn, "SELECT evidence_id FROM quiz_item WHERE id = ?", (iid_bad,)) is None)

raise SystemExit(harness.finish("m3_02_judge"))
