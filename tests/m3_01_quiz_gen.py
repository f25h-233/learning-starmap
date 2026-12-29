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
    """`harness` 没有 raises（只有 check/finish/temp_*/client）。本地补一个。"""
    try:
        fn()
    except exc_type:
        return True
    except Exception:
        return False
    return False


# 夹具：4 个节点 × 各 1 条好题，外加 3 条必须被排除的坏数据
sid = store.ensure_subject(conn, "m3-gen", "M3 出题")
inbox_id = store.inbox_node(conn, sid)
nodes = [store.insert_node(conn, sid, f"测试知识点{i}") for i in range(1, 5)]
sess = store.create_session(conn, sid, title="出题测试")

GOOD_STEMS = [
    "计算 ∫(3^x − 2^{2x})/e^x dx",
    "把 (x²−x+1)/(x(x−1)²) 拆成部分分式并求 A、B、C",
    "说明 ∫f(x)g(x)dx 何时该用分部积分",
    "求函数 y=x³−3x 的单调区间与极值点",
]
for node_id, stem in zip(nodes, GOOD_STEMS):
    store.insert_problem(conn, {
        "subject_id": sid, "node_id": node_id, "stem": stem,
        "stuck": "卡在某一步", "breakthrough": "后来想通了", "origin": "session",
    })
store.insert_problem(conn, {"subject_id": sid, "node_id": nodes[0],
                            "stem": "学生要求重新讲清不定积分的含义", "origin": "session"})
store.insert_problem(conn, {"subject_id": sid, "node_id": inbox_id,
                            "stem": "挂在未归类上的题，不该被出题", "origin": "session"})
store.insert_problem(conn, {"subject_id": sid, "node_id": None,
                            "stem": "没有知识点的题，也不该被出题", "origin": "session"})

# ① is_usable_stem 的确定性判据
check("正常题干通过", quiz.is_usable_stem("计算 ∫(3^x − 2^{2x})/e^x dx"))
check("话题式开头拒绝", not quiz.is_usable_stem("学生要求重新讲清不定积分的含义"))
check("学习式开头拒绝", not quiz.is_usable_stem("学习常用基本积分表：幂、指数、三角"))
check("太短拒绝", not quiz.is_usable_stem("emm"))
check("空值拒绝", not quiz.is_usable_stem(None))
check("超长拒绝", not quiz.is_usable_stem("x" * 401))

# ② pick_sources 排除坏数据、轮转
src = quiz.pick_sources(conn, sid, 3)
check("取到 3 条", len(src) == 3)
check("不含 inbox", all(p["node_kind"] != "inbox" for p in src))
check("不含坏题干", all("学生要求" not in p["stem"] for p in src))
check("不含 node_id 为 NULL 的", all(p["node_id"] is not None for p in src))
# `pick_sources` 是**只读**的：游标由 `generate` 成功后才推进（`_advance_cursor`）。
# 所以连续两次调用必然返回同一批——这里断言的是**稳定**，不是「不重复」。
# 写「第二次不重复」是错断言：它会让一个正确的只读实现永远红。
src2 = quiz.pick_sources(conn, sid, 3)
check("重复调用结果稳定（不推进游标）",
      [p["id"] for p in src] == [p["id"] for p in src2])

# ③ generate：mock 返回 3 道变式题
mock = {
    "items": [
        {"source_problem_id": src[0]["id"], "stem": "求 ∫(2^x − 3^{2x})/e^x dx",
         "difficulty": 0, "points": ["合并指数", "套 a^x 公式"], "hint": "先合并"},
        {"source_problem_id": src[1]["id"], "stem": "把 (x²+1)/(x(x−2)²) 拆成部分分式",
         "difficulty": 2, "points": ["写出待定式", "定系数", "处理重根"], "hint": None},
        {"source_problem_id": src[2]["id"], "stem": "说明 ∫f(x)g(x)dx 何时该用分部积分",
         "difficulty": 1, "points": ["判断乘积形态"], "hint": "看是否乘积"},
    ]
}
harness.set_mock_response(settings, "quiz_gen", json.dumps(mock))
out = quiz.generate(conn, settings, subject_id=sid, session_id=sess, n=3)
check("返回 quiz_id", isinstance(out["quiz_id"], int))
check("返回 3 题", len(out["items"]) == 3)
check("不含 points（防泄题）", all("points" not in it for it in out["items"]))
items_db = store.quiz_items(conn, out["quiz_id"])
check("落库 3 个 quiz_item", len(items_db) == 3)
new_pids = [it["problem_id"] for it in items_db]
check("每个 item 都挂了新 problem 行", all(p for p in new_pids))
check("新 problem 行 origin=quiz",
      all(db.scalar(conn, "SELECT origin FROM problem WHERE id = ?", (pid,), "") == "quiz"
          for pid in new_pids))
check("difficulty 0/1/2 → 1100/1200/1300",
      sorted(it["rating"] for it in items_db) == [1100.0, 1200.0, 1300.0])
check("评分要点已落进 judged_json 槽",
      all(json.loads(it["judged_json"]).get("points") for it in items_db))

# ④ 交错校验：3 题全同一个 node → 重出；两次都坏 → QuizError
#    `harness.set_mock_response` 是**静态**的（同一 task 每次返回同一份），
#    所以这里只能验「坏响应 → repair 重试一次 → 仍坏 → QuizError」这条真实路径。
#    不要试图写「第二次换好响应」——那需要计数 mock，超出本任务范围。
same_node = {"items": [
    {"source_problem_id": src[0]["id"], "stem": f"同节点第 {i} 题（够长的题干占位）",
     "difficulty": 1, "points": ["要点一"], "hint": None}
    for i in range(3)
]}
harness.set_mock_response(settings, "quiz_gen", json.dumps(same_node))
# 「不留半份测验」= **前后计数不变**，不是硬编码某个期望值：
# ③ 已经成功建过一份，写 `== 0` 会假红；写 `== 1` 则改动前面步骤就静默失真。
n_quiz_before_4 = db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0)
check("全同节点两次都坏 → QuizError", raises(quiz.QuizError, lambda: quiz.generate(
    conn, settings, subject_id=sid, session_id=sess, n=3)))
check("失败不留半份测验",
      db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0) == n_quiz_before_4)
# ⑤ 1 题豁免交错（R-M3-1）。**必须换一份单题 mock**——沿用 ④ 的三题响应会在
#    "要 1 道实际给了 3 道" 上被 `_validate_generation` 打回。
#    ⚠️ source_problem_id **必须从当前池子里取**：③ 的成功已把游标推到前三条之后，
#    再写死 src[0] 会被判「不在候选里」→ 这条断言假红。
one_src = quiz.pick_sources(conn, sid, 1)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": one_src[0]["id"], "stem": "求 ∫2x·e^{x²} dx",
     "difficulty": 1, "points": ["看出凑微分"], "hint": None},
]}))
out1 = quiz.generate(conn, settings, subject_id=sid, session_id=sess, n=1)
check("n=1 允许单节点",
      len({i["node_id"] for i in store.quiz_items(conn, out1["quiz_id"])}) == 1)

# ⑥ 源题不够：另建一个只有 2 道题的学科，n=5 → QuizError（GC46，不静默降级）
thin_sid = store.ensure_subject(conn, "m3-thin", "只有两道题")
thin_node = store.insert_node(conn, thin_sid, "唯一知识点")
for stem in ("求 ∫x·ln x dx", "求 ∫e^x·cos x dx"):
    store.insert_problem(conn, {"subject_id": thin_sid, "node_id": thin_node,
                                "stem": stem, "origin": "session"})
check("源不够抛 QuizError", raises(quiz.QuizError, lambda: quiz.generate(
    conn, settings, subject_id=thin_sid, session_id=sess, n=5)))

# ⑦ 模型编造 source_problem_id（不在候选里）→ 重出；两次都编 → QuizError
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": 999999, "stem": "从石头里蹦出来的题",
     "difficulty": 1, "points": ["无"], "hint": None},
    {"source_problem_id": 888888, "stem": "另一道编造的题，来源也不存在",
     "difficulty": 1, "points": ["无"], "hint": None},
    {"source_problem_id": 777777, "stem": "第三道编造的题，同样不存在来源",
     "difficulty": 1, "points": ["无"], "hint": None},
]}))
n_quiz_before_7 = db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0)
check("编造来源 → QuizError", raises(quiz.QuizError, lambda: quiz.generate(
    conn, settings, subject_id=sid, session_id=sess, n=3)))
check("⑦ 之后仍不留半份测验",
      db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0) == n_quiz_before_7)

# ⑧ difficulty 非法 → 重出一次 → 仍坏 → QuizError，且不留半份测验（Important 1 的回归）
#    `src[0]` 可能已被 ③/⑤ 的游标推进排除；必须用 `pick_sources` 现取一条——
#    写死旧 id 会因「source_problem_id 不在候选里」抛 QuizError，让这条断言
#    对「错的原因」变绿，验不到 difficulty 校验本身。
bad_src = quiz.pick_sources(conn, sid, 1)
n_quiz_before_8 = db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": bad_src[0]["id"], "stem": "难度字段坏掉的题，其余都正常",
     "difficulty": "medium", "points": ["要点一"], "hint": None},
]}))
check("difficulty 非法 → QuizError", raises(quiz.QuizError, lambda: quiz.generate(
    conn, settings, subject_id=sid, session_id=sess, n=1)))
check("difficulty 非法不留半份测验",
      db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE session_id = ?", (sess,), 0) == n_quiz_before_8)

# ⑨ 非字符串题干不许通过质量门（Minor 1 的回归）
check("dict 题干拒绝", not quiz.is_usable_stem({"a": 1}))
check("数字题干拒绝", not quiz.is_usable_stem(12345678))

# ⑩ 抽卡落库前过质量门（spec M3-1 的接线回归）
from app.services import cards as cards_svc
store.add_message(conn, sess, "user", "这道题怎么做")
harness.set_mock_response(settings, "extract", json.dumps({
    "worth_recording": True, "reason": "测试用",
    "problem": {"stem": "学生要求重新讲清不定积分的含义", "stuck": "x",
                "breakthrough": "y", "node_slug": None},
    "cards": [],
}))
res_x = cards_svc.extract_from_turn(conn, settings, sess)
check("坏题干不建 problem 行（M3-1）", res_x.get("problem_id") is None)

# ⑪ 源题跨节点：真实库里同节点连号时，pick_sources 也要跨节点
#    造一个「前 6 条全在同一节点、第 7-9 条在另外两个节点」的学科
dense_sid = store.ensure_subject(conn, "m3-dense", "连号源题")
dense_a = store.insert_node(conn, dense_sid, "A 节点")
dense_b = store.insert_node(conn, dense_sid, "B 节点")
dense_c = store.insert_node(conn, dense_sid, "C 节点")
for i in range(6):
    store.insert_problem(conn, {"subject_id": dense_sid, "node_id": dense_a,
                                "stem": f"A 节点的第 {i + 1} 道题，题干够长可判",
                                "origin": "session"})
store.insert_problem(conn, {"subject_id": dense_sid, "node_id": dense_b,
                            "stem": "B 节点的一道题，题干也够长", "origin": "session"})
store.insert_problem(conn, {"subject_id": dense_sid, "node_id": dense_c,
                            "stem": "C 节点的一道题，题干也够长", "origin": "session"})
picked = quiz.pick_sources(conn, dense_sid, 3)
check("⑪ 连号同节点也不全挤在一处",
      len({int(p["node_id"]) for p in picked}) >= 2,
      f"实际节点 {[int(p['node_id']) for p in picked]}")
check("⑪ A 节点只取了一条",
      sum(1 for p in picked if int(p["node_id"]) == dense_a) == 1)

# ⑫ 终审 Important 2：变式题（origin='quiz'）回流入源题池
quiz_only_sid = store.ensure_subject(conn, "m3-quiz-only", "只有变式题")
qn = store.insert_node(conn, quiz_only_sid, "唯一节点")
store.insert_problem(conn, {"subject_id": quiz_only_sid, "node_id": qn,
                            "stem": "会话里卡过的真题，题干够长", "origin": "session"})
store.insert_problem(conn, {"subject_id": quiz_only_sid, "node_id": qn,
                            "stem": "自己出的变式题，不该再当源题", "origin": "quiz"})
pool_after = store.problem_pool(conn, quiz_only_sid, after_id=0, limit=10)
check("⑫ 源题池不含 origin='quiz'",
      all(p["origin"] != "quiz" for p in pool_after), str([p["origin"] for p in pool_after]))

# ⑬ 终审 Important 3：游标只进不退
store.set_config(conn, quiz.CURSOR_KEY, "100")
quiz._advance_cursor(conn, 5)
check("⑬ 游标不会被更小的 id 写退",
      int(store.get_config(conn, quiz.CURSOR_KEY)) == 100,
      store.get_config(conn, quiz.CURSOR_KEY))

# ⑭ 终审 Important 4：出题按 rating 由易到难（乱序返回也要排）
order_sid = store.ensure_subject(conn, "m3-order", "难度排序")
on = [store.insert_node(conn, order_sid, f"排序节点{i}") for i in range(3)]
for i, stem in enumerate(("求 ∫x dx 的值", "计算定积分 ∫₀¹ x² dx", "证明 ∫1/x dx = ln|x|+C")):
    store.insert_problem(conn, {"subject_id": order_sid, "node_id": on[i], "stem": stem,
                                "stuck": "卡住", "breakthrough": "想通", "origin": "session"})
osrc = quiz.pick_sources(conn, order_sid, 3)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": osrc[0]["id"], "stem": "难的那道变式题，题干够长", "difficulty": 2,
     "points": ["要点一"], "hint": None},
    {"source_problem_id": osrc[1]["id"], "stem": "易的那道变式题，题干够长", "difficulty": 0,
     "points": ["要点一"], "hint": None},
    {"source_problem_id": osrc[2]["id"], "stem": "中等的那道变式题，题干够长", "difficulty": 1,
     "points": ["要点一"], "hint": None},
]}))
oout = quiz.generate(conn, settings, subject_id=order_sid, session_id=store.create_session(conn, order_sid), n=3)
ratings = [i["rating"] for i in store.quiz_items(conn, oout["quiz_id"])]
check("⑭ quiz_item 按 rating 升序（由易到难）", ratings == sorted(ratings), str(ratings))
check("⑭ 首题是最易的 1100", ratings[0] == 1100.0, str(ratings))

# ⑮ 「复习」误伤真题（终审 Minor）：真题带动作词仍可用，纯话题词仍拒绝
check("⑮ 复习+求… 算真题",
      quiz.is_usable_stem("复习拉格朗日中值定理，并用它把增量 Δy 表示成导数 × dx，求出 Δy−dy。"))
check("⑮ 纯话题开头仍拒绝", not quiz.is_usable_stem("总结一下导数的概念，随便聊聊"))
check("⑮ 要求里的求不算动作词", not quiz.is_usable_stem("学生要求重新讲清不定积分的含义"))

raise SystemExit(harness.finish("m3_01_quiz_gen"))
