from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
from harness import check          # brief 只写了 import harness，但下方裸用 check()（同 m3_02/m3_03）

settings = harness.temp_settings()
client = harness.client(settings)            # ← 触发 db.migrate（main.py:241）
from app import db, store                     # noqa: E402
from app.services import quiz                 # noqa: E402

conn = db.connect(settings.db_path)

# 夹具：一个学科 3 个节点各 1 条好题；另建一个学科用来验越权
SLUG = "m3-page"
OTHER_SLUG = "m3-page-other"
sid = store.ensure_subject(conn, SLUG, "M3 面板")
store.ensure_subject(conn, OTHER_SLUG, "别的学科")
nodes = [store.insert_node(conn, sid, f"面板知识点{i}") for i in range(1, 4)]
sess = store.create_session(conn, sid, title="面板测试")
for node_id, stem in zip(nodes, ["求 ∫x²·e^x dx",
                                 "把 (x²+1)/(x(x−2)²) 拆成部分分式",
                                 "判断级数 ∑1/n² 是否收敛"]):
    store.insert_problem(conn, {"subject_id": sid, "node_id": node_id, "stem": stem,
                                "stuck": "卡住", "breakthrough": "想通了", "origin": "session"})

pool = store.problem_pool(conn, sid, limit=3)
# 题干里**必须带 LaTeX**：下面要断言「模板没把公式转义掉」。
# 纯中文题干会让那条断言假红（页面源码里根本没有 $）。
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": pool[i]["id"],
     "stem": "求 $\\int x^2 dx$ 的值（面板变式第 %d 题）" % (i + 1),
     "difficulty": 1, "points": ["要点甲", "要点乙"], "hint": None} for i in range(3)
]}))
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "要点甲", "hit": True, "note": "写到了"},
               {"point": "要点乙", "hit": False, "note": "没写"}],
    "alt_correct": False, "unreadable": False, "comment": "路子对，后半截没收尾。",
}))

# ① 无测验时页面不含面板
html = client.get(f"/chat?subject={SLUG}").text
check("无 quiz 参数不渲染面板", 'id="quiz-panel"' not in html)
check("入口按钮在", 'id="quiz-open"' in html)
check("1/3/5 三个选项在", all(f'data-quiz-size="{n}"' in html for n in (1, 3, 5)))

# ② 有测验时渲染面板，题干与 LaTeX 原文都在
state = quiz.generate(conn, settings, subject_id=sid, session_id=sess, n=3)
quiz_id = state["quiz_id"]
html = client.get(f"/chat?subject={SLUG}&session_id={sess}&quiz={quiz_id}").text
check("面板渲染", 'id="quiz-panel"' in html)
check("data-quiz-id", f'data-quiz-id="{quiz_id}"' in html)
check("三道题都在", html.count('class="quiz-item"') == 3)
check("LaTeX 原文保留（交给 KaTeX）", "$\\int x^2 dx$" in html)

# ③ GC44：判分后没有判决词。先判一题，再**重取**页面。
#    ⚠️ 只能扫面板那一段：整页侧栏本来就有既有的「核查 N 次（通过 X / 不过 Y）」
#    统计文案（chat.html 的 observation 段），扫全页必然假红。
quiz.judge_item(conn, settings, quiz_id=quiz_id, item_id=state["items"][0]["item_id"],
                answer_text="我的做法是先合并再套公式")

# ②b get_quiz_state 的三条直接契约（T3 brief 里零覆盖，在这里补上）
qs = quiz.get_quiz_state(conn, quiz_id)
check("state 带 progress", "progress" in qs and qs["progress"]["total"] == 3)
check("judged 已从 judged_json 解出",
      isinstance(qs["items"][0]["judged"], dict) and qs["items"][0]["judged"].get("points"))
check("item 不含 judged_json 原始键", all("judged_json" not in i for i in qs["items"]))
check("越权 session_id → None",
      quiz.get_quiz_state(conn, quiz_id, session_id=sess + 99999) is None)

html2 = client.get(f"/chat?subject={SLUG}&session_id={sess}&quiz={quiz_id}").text
panel2 = html2.split('id="quiz-panel"')[1].split('id="composer"')[0]
for word in ("通过", "不通过", "不及格", "及格"):
    check(f"面板不含判决词「{word}」", word not in panel2)

# ④ 判分结果按计数呈现（要点正文与程序性提示词都算）
check("显示要点正文", "写到了" in panel2 or "要点甲" in panel2)
check("显示复议入口", "复议" in panel2)

# ⑤ GC43：渲染面板不写 message 表
m_before = db.scalar(conn, "SELECT COUNT(*) FROM message", (), 0)
client.get(f"/chat?subject={SLUG}&session_id={sess}&quiz={quiz_id}")
check("GET 页面不写 message",
      db.scalar(conn, "SELECT COUNT(*) FROM message", (), 0) == m_before)

# ⑥ 越权：quiz 属于别的会话 → 不渲染，且不泄露题干
other_html = client.get(f"/chat?subject={OTHER_SLUG}&quiz={quiz_id}").text
check("跨会话不显示面板", 'id="quiz-panel"' not in other_html)
check("跨会话不泄露题干", state["items"][0]["stem"] not in other_html)

# ⑦ 面板在 messages 容器内、composer 之上
check("面板位置", html.index('id="quiz-panel"') < html.index('id="composer"'))

raise SystemExit(harness.finish("m3_04_page"))
