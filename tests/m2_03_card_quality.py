#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-3：抽卡质量的四个反馈——选图即传、卡片粒度、标题可读、「自己悟的」金边。

用户 2026-11-24 的四条反馈逐条对应到断言：
  ① 图片选中就上传 + 环形进度（前端行为，这里钉代码结构与接口契约）
  ② 卡过于原子化 —— 提示词要有换题/操作/粒度三道门，且不再是「拆开写」
  ③ 标题意义不明 —— 短句柄清洗会拒绝抽象动词，理解卡也要有句柄
  ④ 自己悟的没进卡库 —— 学生强调的发现必须成卡，且 source_kind='self' 不被去重丢掉
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import cards as cards_svc

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
PROMPT = (ROOT / "app" / "prompts" / "card_extract.md").read_text(encoding="utf-8")
SELF_PROMPT = (ROOT / "app" / "prompts" / "self_discovery.md").read_text(encoding="utf-8")

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

print("① 选图即上传：接口存在，前端在选中时上传（不是点发送才传）")
img = ROOT / "static" / "icons" / "icon-192.png"
resp = client.post("/api/images", files={"file": ("t.png", img.read_bytes(), "image/png")})
harness.check("POST /api/images 200", resp.status_code == 200, resp.text[:200])
harness.check("返回落库路径", bool(resp.json().get("path")), str(resp.json()))
harness.check("change 事件里直接调用上传", "addFiles(fileInput.files)" in JS)
harness.check("草稿项接受 change 就直接传", "added.forEach(uploadOne)" in JS)
harness.check("发送前不再逐个上传（旧行为已删）", "setHint('上传图片…')" not in JS)
harness.check("有环形进度条 DOM", "thumb-ring" in JS and "thumb-ring" in CSS)
harness.check("进度用 --p 变量驱动 conic-gradient", "--p" in CSS and "conic-gradient" in CSS)
harness.check("上传中/失败都禁用发送", "sendBtn.disabled = blocked" in JS and "failedUploads().length > 0" in JS)
harness.check("失败可重试", "thumb-retry" in JS and "uploadOne(item)" in JS)
harness.check("重试按钮选择器压过 .thumb button（否则跑到右上角跟 × 重叠）",
              ".thumb button.thumb-retry" in CSS)

print("② 粒度：提示词三道门，不再鼓励拆碎")
harness.check("有换题测试", "换题测试" in PROMPT)
harness.check("有操作测试", "操作测试" in PROMPT)
harness.check("有粒度测试", "粒度测试" in PROMPT)
harness.check("明确不拆上下层两张", "不要把上下层拆成两张卡" in PROMPT)
harness.check("列出数学里的常见误抽", "什么不是元知识" in PROMPT)
harness.check("要求宁少勿碎", "宁可 1 张完整的" in PROMPT)

print("③ 标题：抽象动词被拒，理解卡也有句柄")
cases = {
    "分拣定理条件": None,
    "把方程积分回原函数": "把方程积分回原函数",
    "拆对数差凑端点": "拆对数差凑端点",
    "同点含 f 换罗尔": "同点含 f 换罗尔",
    "注意细节": None,
    "理解本质": None,
    "两端相等先验端点": "两端相等先验端点",
    "": None,
    "太长的一整句话用来当句柄是不行的": None,
}
for raw, want in cases.items():
    got = cards_svc.clean_short_title(raw)
    harness.check(f"clean_short_title({raw!r}) → {want!r}", got == want, repr(got))

unders = cards_svc.sanitize_card(
    {
        "card_type": "understand",
        "title": "拉格朗日只吃两个端点，罗尔才管中间那一点",
        "short_title": "两端值相等用罗尔",
        "intuition": "端点相等就能在中间找导数为零的点",
        "boundary": "端点不等时改用拉格朗日",
    }
)
harness.check(
    "理解卡保留 short_title（以前整条丢掉）",
    unders is not None and unders.get("short_title") == "两端值相等用罗尔",
    str(unders),
)
harness.check("提示词给了正反例", "正例：拆对数差凑端点" in PROMPT and "反例：分拣定理条件" in PROMPT)

print("④ 自己悟的：识别、不被去重、能落库")
transcript = (
    "[学生] 啊，我注意到了！若引用完定理后不知怎么做了，大可以把定理得到的结果代回原式继续做下去。\n"
    "[老师] 对，结论和主线都对。你那个心得也确实是中通法。"
)
claims = cards_svc._self_claims(transcript)
harness.check("认出学生的自悟句", len(claims) == 1 and "我注意到了" in claims[0], str(claims))
note = cards_svc._self_note(transcript)
harness.check("自悟提示进了提示词", "必须至少抽出一张卡" in note, note[:80])
harness.check("空对话不给提示", cards_svc._self_note("[老师] 讲了一堆") == "")

DUPE_TITLE = "套完定理把结论代回原式，卡住时从这一步继续"
self_card = {
    "title": DUPE_TITLE,
    "trigger_text": "定理给出等式后不知道往哪走",
    "action": "把定理结论代回要证的式子",
    "source_kind": "self",
}
sid = store.create_session(conn, mid, title="自悟测试")
for i in range(3):
    store.insert_card(
        conn,
        {
            "subject_id": mid,
            "session_id": sid,
            "card_type": "move",
            "title": DUPE_TITLE,
            "trigger_text": "定理给出等式后不知道往哪走",
            "action": "把定理结论代回要证的式子",
        },
    )
conn.commit()
harness.check(
    "自悟卡不被字符相似度去重（旧卡再多也留）",
    cards_svc._is_duplicate(conn, mid, self_card) is False,
)
borrowed_same = dict(self_card, source_kind="borrowed")
harness.check(
    "非自悟卡仍然去重（对照）",
    cards_svc._is_duplicate(conn, mid, borrowed_same) is True,
)

print("⑤ 来源原话落库 + 迁移 0008")
cols = {row["name"] for row in conn.execute("PRAGMA table_info(card)")}
harness.check("card.source_quote 存在", "source_quote" in cols, str(sorted(cols)))
harness.check("card.source_role 存在", "source_role" in cols, str(sorted(cols)))
raw = cards_svc.sanitize_card(
    {
        "card_type": "move",
        "title": "套完定理把结论代回原式，卡住时从这一步继续",
        "short_title": "结论代回原式",
        "trigger": "定理给出等式后不知道往哪走",
        "action": "把定理结论代回要证的式子",
        "source_kind": "self",
        "source_quote": "大可以把定理得到的结果代回原式继续做下去",
        "source_role": "student",
    }
)
harness.check("sanitize 保留 source_quote", raw and raw.get("source_quote"), str(raw))
harness.check("sanitize 保留 source_role=student", raw and raw.get("source_role") == "student", str(raw))
cid = store.insert_card(conn, dict(raw, subject_id=mid, session_id=sid))
conn.commit()
row = store.get_card(conn, cid)
harness.check("落库后可读回", row.get("source_quote") and row.get("source_role") == "student", str(row.get("source_quote")))
harness.check("source_kind=self 落库", row.get("source_kind") == "self", str(row.get("source_kind")))

print("⑥ 金边：模板与 CSS")
page = client.get(f"/card/{cid}")
harness.check("卡片页 200", page.status_code == 200, str(page.status_code))
harness.check("卡片页 200", page.status_code == 200, str(page.status_code))
harness.check("卡片页显示来源原话", "定理得到的结果代回原式" in page.text)
harness.check("卡片页标「他当时说」", "他当时说" in page.text)
harness.check("卡片页有金边标记 class", "chip self" in page.text)
cards_page = client.get(f"/cards?subject=math&status=active")
harness.check("卡库有 is-self 金边 class", "card-item is-self" in cards_page.text, cards_page.text[:0])
harness.check("CSS 定义了金色", "--gold:" in CSS)
harness.check("CSS 有 .card-item.is-self", ".card-item.is-self" in CSS)
harness.check("CSS 有 .draft-card.is-self", ".draft-card.is-self" in CSS)
harness.check("聊天页草稿卡也会标金", "draft-card{{ ' is-self'" in (ROOT / "templates" / "chat.html").read_text(encoding="utf-8"))

print("⑦ 自悟兜底：常规抽卡一张 self 都没有时，单独再问一次")
harness.set_mock_response(
    settings,
    "extract_self",
    """
{
  "worth_recording": true,
  "reason": "他自己先发现了「把定理结论代回原式」这条路",
  "cards": [
    {
      "card_type": "move",
      "title": "定理套完卡住时，把结论代回要证的式子继续走",
      "short_title": "结论代回原式",
      "trigger": "套完中值定理后不知道下一步该干什么",
      "action": "把定理给出的等式代回要证的目标式，剩下的就是估计 ξ 的范围",
      "product": "一个只含 ξ 的不等式",
      "layer": "middle",
      "source_kind": "self",
      "source_quote": "大可以把定理得到的结果代回原式继续做下去",
      "source_role": "student",
      "signal": "self_derived",
      "value": 0.8,
      "value_reason": "他自己先发现并说出来的通法",
      "node_slug": null
    }
  ]
}
""",
)
# 主路 mock 只给 borrowed 卡
harness.set_mock_response(
    settings,
    "extract",
    """
{
  "worth_recording": true,
  "reason": "老师讲了拆对数",
  "cards": [
    {
      "card_type": "move",
      "title": "商的对数先拆成同一函数在两端点的差",
      "short_title": "拆对数差凑端点",
      "trigger": "看到 ln(a/b)",
      "action": "拆成 ln a - ln b，认成同一函数两点的差",
      "product": "拉格朗日能直接套的形状",
      "layer": "middle",
      "source_kind": "borrowed",
      "signal": "transferable",
      "value": 0.7,
      "value_reason": "可迁移",
      "node_slug": null
    }
  ]
}
""",
)
sid2 = store.create_session(conn, mid, title="自悟兜底")
anchor = store.add_message(conn, sid2, "user", transcript.splitlines()[0])
store.add_message(conn, sid2, "assistant", "对，你那个心得也确实是通法。")
conn.commit()
conn.close()

result = cards_svc.extract_from_turn(
    db.connect(settings.db_path), settings, sid2
)
conn2 = db.connect(settings.db_path)
kinds = [(c["title"], c["source_kind"]) for c in result.get("cards") or []]
harness.check("主路照常出 borrowed 卡", any(k == "borrowed" for _, k in kinds), str(kinds))
harness.check("兜底补上 self 卡", any(k == "self" for _, k in kinds), str(kinds))
harness.check("self_rescued 计数", result.get("self_rescued") == 1, str(result.get("self_rescued")))
rescued = [c for c in result["cards"] if c["source_kind"] == "self"]
if rescued:
    row = store.get_card(conn2, rescued[0]["id"])
    harness.check("兜底卡带原话", bool(row.get("source_quote")), str(row.get("source_quote")))
    harness.check("兜底卡 signal=self_derived", row.get("signal") == "self_derived", str(row.get("signal")))
conn2.close()

print("⑧ 自悟提示词本身")
harness.check("自悟提示词存在", "把学生自己在对话里说出来的那条发现" in SELF_PROMPT)
harness.check("自悟提示词要求逐字引用", "逐字" in SELF_PROMPT)
harness.check("自悟提示词只认 self", "source_kind = \"self\"" in SELF_PROMPT)
harness.check("注册了 extract_self 任务回落", "task_models" in (ROOT / "app" / "config.py").read_text(encoding="utf-8"))

raise SystemExit(harness.finish("M2-3 抽卡质量四修"))
