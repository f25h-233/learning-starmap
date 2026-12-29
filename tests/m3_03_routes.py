from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
from harness import check          # brief 只写了 import harness，但下方裸用 check()（同 m3_02）

settings = harness.temp_settings()
client = harness.client(settings)            # ← 触发 db.migrate（main.py:241）
from app import db, store                     # noqa: E402
from app.services import observe, quiz        # noqa: E402

conn = db.connect(settings.db_path)

# 夹具：一个学科 3 个节点各 1 条好题；另建薄学科（2 条题）验「素材不足」
sid = store.ensure_subject(conn, "m3-routes", "M3 路由")
nodes = [store.insert_node(conn, sid, f"路由知识点{i}") for i in range(1, 4)]
sess = store.create_session(conn, sid, title="路由测试")
for node_id, stem in zip(nodes, ["求 ∫x²·e^x dx",
                                 "把 (x²+1)/(x(x−2)²) 拆成部分分式",
                                 "判断级数 ∑1/n² 是否收敛"]):
    store.insert_problem(conn, {"subject_id": sid, "node_id": node_id, "stem": stem,
                                "stuck": "卡住", "breakthrough": "想通了", "origin": "session"})

thin_sid = store.ensure_subject(conn, "m3-routes-thin", "只有两道题")
thin_node = store.insert_node(conn, thin_sid, "唯一知识点")
for stem in ("求 ∫x·ln x dx", "求 ∫e^x·cos x dx"):
    store.insert_problem(conn, {"subject_id": thin_sid, "node_id": thin_node,
                                "stem": stem, "origin": "session"})

# 路由会真的调模型：两个 task 的 mock 都必须配好，否则会抛 LLMError 而不是走到断言
pool = store.problem_pool(conn, sid, limit=3)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": pool[i]["id"], "stem": f"路由变式题 {i + 1}：换数值后的同类题",
     "difficulty": 1, "points": ["要点甲", "要点乙"], "hint": None} for i in range(3)
]}))
harness.set_mock_response(settings, "grade", json.dumps({
    "points": [{"point": "要点甲", "hit": True, "note": "写到了"},
               {"point": "要点乙", "hit": False, "note": "没写"}],
    "alt_correct": False, "unreadable": False, "comment": "路子对，后半截没收尾。",
}))

# ① 创建：n=3 → 200，返回 3 个 item，每个含 item_id/ord/stem，不含 points
r = client.post("/api/quiz/create", json={"subject_id": sid, "n": 3})
check("create 200", r.status_code == 200)
body = r.json()
check("返回 quiz_id", isinstance(body["quiz_id"], int))
check("3 个 item", len(body["items"]) == 3)
check("不泄 points", all("points" not in it for it in body["items"]))
check("DB 里有 quiz 行", db.scalar(conn, "SELECT COUNT(*) FROM quiz WHERE id=?", (body["quiz_id"],)) == 1)

# ② 非法题量 → 400（不是 502：这是请求错误）
check("n=2 → 400", client.post("/api/quiz/create", json={"n": 2}).status_code == 400)

# ③ 缺素材 → 502 且文案可行动（GC46）
thin = client.post("/api/quiz/create", json={"subject_id": thin_sid, "n": 5})
check("素材不足 502", thin.status_code == 502)
check("文案含再点一次", "再点一次" in thin.text)

# ④ GET：形状 + 404
g = client.get(f"/api/quiz/{body['quiz_id']}").json()
check("get 形状", set(g) >= {"ok", "quiz", "items"})
check("不存在的 quiz → 404", client.get("/api/quiz/999999").status_code == 404)

# ⑤ 作答 → 判分落库
a = client.post(f"/api/quiz/{body['quiz_id']}/items/{body['items'][0]['item_id']}/answer",
                json={"text": "先合并指数再套公式"})
check("answer 200", a.status_code == 200)
check("answer 含 grade", isinstance(a.json()["grade"], float))
check("evidence 落库", db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind='quiz_answer'") == 1)
first_item = body["items"][0]["item_id"]
a2 = client.post(f"/api/quiz/{body['quiz_id']}/items/{first_item}/answer",
                 json={"text": "换个说法再交一次"})
check("重复 answer → already", a2.json().get("already") is True)
check("重复 answer 不多写 evidence",
      db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind='quiz_answer'") == 1)
check("空答案 → 400",
      client.post(f"/api/quiz/{body['quiz_id']}/items/{first_item}/answer",
                  json={"text": "   "}).status_code == 400)

# ⑥ 复议
d = client.post(f"/api/quiz/{body['quiz_id']}/items/{body['items'][0]['item_id']}/dispute")
check("dispute 200", d.status_code == 200)
check("grade 归 NULL", db.scalar(conn, "SELECT grade FROM evidence WHERE kind='quiz_answer'") is None)
check("grade_kind=disputed", db.scalar(conn, "SELECT grade_kind FROM evidence WHERE kind='quiz_answer'") == "disputed")

# ⑦ 指标
s = observe.summary(conn, sid)
check("quiz_answered 计数", s["quiz_answered"] == 1)
check("quiz_disputed 计数", s["quiz_disputed"] == 1)
# ⑦b 跨学科夹具：别的学科的测验不能混进本学科计数（终审 Minor 4）
other_sid = store.ensure_subject(conn, "m3-routes-other", "别的学科")
other_sess = store.create_session(conn, other_sid)
other_q = store.insert_quiz(conn, {"subject_id": other_sid, "session_id": other_sess,
                                   "title": "别的学科小测"})
other_node = store.insert_node(conn, other_sid, "别的学科节点")
other_p = store.insert_problem(conn, {"subject_id": other_sid, "node_id": other_node,
                                      "stem": "别的学科的题，题干够长", "origin": "session"})
other_i = store.insert_quiz_item(conn, {"quiz_id": other_q, "problem_id": other_p,
                                        "node_id": other_node, "ord": 0,
                                        "status": "answered", "evidence_id": 1})
store.update_quiz_item(conn, other_i, {"status": "disputed", "grade": None})
s2 = observe.summary(conn, sid)
check("⑦ 别的学科的 quiz_disputed 不算进本学科", s2["quiz_disputed"] == 1, str(s2["quiz_disputed"]))
s_other = observe.summary(conn, other_sid)
check("⑦ 别的学科自己数得到", s_other["quiz_disputed"] == 1, str(s_other["quiz_disputed"]))

# ⑧ **GC43 核心断言**：整条链路走完（建题→作答→复议→查询），message 表一行没多
# ⚠️ 必须换一份 mock：① 的成功已把游标推过最初 3 条源题，而它新建的 3 条
# origin='quiz' 题也正是下一轮的候选（`problem_pool` 不按 origin 过滤）。
# 静态 mock 还指着旧 id → `_validate_generation` 判「不在候选里」→ 502。
src2 = quiz.pick_sources(conn, sid, 3)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": src2[i]["id"], "stem": f"第二轮变式题 {i + 1}：再换一次数值",
     "difficulty": 1, "points": ["要点甲", "要点乙"], "hint": None} for i in range(3)
]}))
m_before = db.scalar(conn, "SELECT COUNT(*) FROM message", (), 0)
r2 = client.post("/api/quiz/create", json={"subject_id": sid, "n": 3})
qid2 = r2.json()["quiz_id"]
iid2 = r2.json()["items"][0]["item_id"]
r_a = client.post(f"/api/quiz/{qid2}/items/{iid2}/answer", json={"text": "整条链路走一遍"})
check("⑧ 作答 200", r_a.status_code == 200, str(r_a.status_code))
r_d = client.post(f"/api/quiz/{qid2}/items/{iid2}/dispute")
check("⑧ 复议 200", r_d.status_code == 200, str(r_d.status_code))
r_g = client.get(f"/api/quiz/{qid2}")
check("⑧ 查询 200", r_g.status_code == 200, str(r_g.status_code))
check("message 表零新增（GC43）",
      db.scalar(conn, "SELECT COUNT(*) FROM message", (), 0) == m_before)

# ⑨ session_id 归属：传了本学科会话就挂它；传别的学科会话则回落
# ⚠️ 与原 brief 的差异：brief 的夹具里 sid 只有一个会话，`list_sessions()[0]` 恰好
#    就是 `cur`，第一条断言在旧实现下也恒真（空守卫）。这里先把一个「更新的会话」
#    顶到最前（updated_at +1h），让回落目标 ≠ `cur`，断言才真的能变红。断言本身不变。
newer_sess = store.create_session(conn, sid, title="更新的会话")
conn.execute("UPDATE session SET updated_at = ? WHERE id = ?",
             (db.utcnow_offset(1), newer_sess))
conn.commit()
cur = db.scalar(conn, "SELECT id FROM session WHERE subject_id = ? ORDER BY id LIMIT 1", (sid,))
# 两次 create 各自推进游标，静态 mock 的 source_problem_id 会过期 → 每次现取单题重设
src9 = quiz.pick_sources(conn, sid, 1)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": src9[0]["id"], "stem": "⑨ 单题变式：换数值后的同类题",
     "difficulty": 1, "points": ["要点甲"], "hint": None}
]}))
r_s = client.post("/api/quiz/create", json={"subject_id": sid, "n": 1, "session_id": cur})
check("⑨ create 200", r_s.status_code == 200)
check("⑨ 挂到指定会话",
      db.scalar(conn, "SELECT session_id FROM quiz WHERE id = ?", (r_s.json()["quiz_id"],)) == cur)
other_sess = store.create_session(conn, thin_sid)
src9b = quiz.pick_sources(conn, sid, 1)
harness.set_mock_response(settings, "quiz_gen", json.dumps({"items": [
    {"source_problem_id": src9b[0]["id"], "stem": "⑨ 单题变式：再换一次数值",
     "difficulty": 1, "points": ["要点甲"], "hint": None}
]}))
r_o = client.post("/api/quiz/create", json={"subject_id": sid, "n": 1, "session_id": other_sess})
check("⑨ 别的学科会话被拒（回落）",
      db.scalar(conn, "SELECT session_id FROM quiz WHERE id = ?", (r_o.json()["quiz_id"],)) != other_sess)

raise SystemExit(harness.finish("m3_03_routes"))
