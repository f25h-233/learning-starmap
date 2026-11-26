#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T11：原话逐字校验、按段切卡、evidence/gate 接线、指标（出口标准 8）。

brief 的 ② 段与「历史卡」断言按实际语义修正，见报告 §5：
  * 金边判据是 `source_kind == 'self' and source_quote_verified != 0`，夹具造的卡必须
    显式带 `source_kind='self'`——brief 的 `store.insert_card` 不传它，默认落成
    'borrowed'，那条「金边还在」必然红。
  * 「历史卡（NULL）」若不带 `source_quote`，卡片页压根不渲染 `.source-quote` 块，
    `"is-unverified" not in page` 恒真——是空守卫。补一句原话才测得到。
  * 「借用卡」的原话不是自述、没有可核对象：它既不该是 `is-self` 也不该被降级成
    `is-unverified`（brief 的 else 分支会把每条老师引语都染成「待核」）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

ROOT = Path(__file__).resolve().parent.parent

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import cards, observe

conn = db.connect(settings.db_path)
# `client` 已在上面建过 → 表已建、学科已种（subject 只在 create_app 里 ensure_subject）
math = store.get_subject(conn, "math")
mid = int(math["id"])

print("① 出口 8：编一句不在 transcript 里的话 → False")
transcript = "学生说：大可以把定理得到的结果代回原式继续做下去"
harness.check("逐字在里面 → True",
              cards.verify_source_quote("大可以把定理得到的结果代回原式继续做下去", transcript) is True)
harness.check("编的话 → False",
              cards.verify_source_quote("我发现了洛必达其实可以反过来用", transcript) is False)
harness.check("空白差异仍算 True（忠实引用，只是换行拉平）",
              cards.verify_source_quote("大可以把定理 得到的结果\n代回原式继续做下去", transcript) is True)
harness.check("没给原话 → None（不写校验位）", cards.verify_source_quote(None, transcript) is None)
harness.check("空串 → None", cards.verify_source_quote("   ", transcript) is None)
# 反方向（R57）：空白归一化不能把「跨句拼出来的假话」判成真
harness.check("跨句拼接仍是 False",
              cards.verify_source_quote("继续做下去我发现了", transcript) is False)

print("② 落库带校验位 → 卡片页金边按校验位降级")
VERBATIM = "大可以把定理得到的结果代回原式继续做下去"
FAKE = "我发现了洛必达其实可以反过来用"
# 金边判据要求 source_kind == 'self'，必须显式给（默认是 borrowed）
c_ok = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "A",
    "trigger_text": "t", "action": "a",
    "source_kind": "self", "source_quote": VERBATIM,
})
conn.execute("UPDATE card SET source_quote_verified = 1 WHERE id = ?", (c_ok,))
c_bad = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "B",
    "trigger_text": "t", "action": "a",
    "source_kind": "self", "source_quote": FAKE,
})
conn.execute("UPDATE card SET source_quote_verified = 0 WHERE id = ?", (c_bad,))
# 历史卡：迁移前入库，校验位 NULL；原话必须有，否则 source-quote 块不渲染（空守卫）
c_hist = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "C",
    "trigger_text": "t", "action": "a",
    "source_kind": "self", "source_quote": VERBATIM,
})
c_borrowed = store.insert_card(conn, {
    "subject_id": mid, "card_type": "move", "title": "D",
    "trigger_text": "t2", "action": "a2",
    "source_kind": "borrowed", "source_quote": VERBATIM,
})
conn.commit()
page_a = client.get(f"/card/{c_ok}")
page_b = client.get(f"/card/{c_bad}")
page_hist = client.get(f"/card/{c_hist}")
page_borrowed = client.get(f"/card/{c_borrowed}")
harness.check("对上号的金边还在", "source-quote is-self" in page_a.text, "")
harness.check("对不上的降级", "source-quote is-unverified" in page_b.text, "")
harness.check("对不上的不显示金边", "source-quote is-self" not in page_b.text, "")
harness.check("对不上的徽标改「原话待核」",
              "我悟的（原话待核）" in page_b.text and 'chip self' not in page_b.text, "")
harness.check("历史卡（NULL）仍显示金边", "source-quote is-self" in page_hist.text, "")
harness.check("历史卡不被降级", "is-unverified" not in page_hist.text, "")
# 偏差（brief 未写）：借用卡的原话从来不是金边，也不该被标成「待核」——它没有可核的自述
harness.check("借用卡原话不套降级样式", "is-unverified" not in page_borrowed.text, "")
# ⚠️ 上一行**单独不够**：借用卡的校验位是 NULL，`NULL != 0` 为真 → 丢掉
# `source_kind == 'self'` 判断时它会被渲染成 `is-self`（金边），而 `is-unverified`
# 仍然不出现 —— 变异存活。真正要钉的是「借用卡的原话不是金边」。
harness.check("借用卡原话也不是金边", "source-quote is-self" not in page_borrowed.text, "")

print("②b 落库前真校验（接线，不只是纯函数）")
harness.set_mock_response(
    settings,
    "extract",
    json.dumps(
        {
            "worth_recording": True,
            "reason": "两张卡：一张逐字引用，一张编的",
            "cards": [
                {
                    "card_type": "move", "title": "逐字引用的那张",
                    "trigger": "看到要证式里 f 与 f′ 在同一点",
                    "action": "换成罗尔并构造乘积型辅助函数",
                    "source_kind": "self", "source_quote": VERBATIM, "source_role": "student",
                    "signal": "self_derived", "value": 0.8,
                },
                {
                    "card_type": "move", "title": "编造原话的那张",
                    "trigger": "看到 0/0 型未定式",
                    "action": "反过来套一次洛必达",
                    "source_kind": "self", "source_quote": FAKE, "source_role": "student",
                    "signal": "self_derived", "value": 0.8,
                },
            ],
        },
        ensure_ascii=False,
    ),
)
sid_wire = store.create_session(conn, mid, title="校验接线")
store.add_message(conn, sid_wire, "user", f"学生说：{VERBATIM}")
store.add_message(conn, sid_wire, "assistant", "对，这条路是通的。")
conn.commit()
result = cards.extract_from_turn(conn, settings, sid_wire, force=True)
stored = {}
for item in result.get("cards") or []:
    row = store.get_card(conn, item["id"])
    if row:
        stored[row["title"]] = row
harness.check("两张都落库", len(stored) == 2, str(list(stored)))
ok_row = stored.get("逐字引用的那张") or {}
bad_row = stored.get("编造原话的那张") or {}
harness.check("逐字原话 → 1", ok_row.get("source_quote_verified") == 1, str(ok_row.get("source_quote_verified")))
harness.check("编的原话 → 0", bad_row.get("source_quote_verified") == 0, str(bad_row.get("source_quote_verified")))

print("②c 列表页也降级（金边不只卡片页）")
list_page = client.get("/cards?subject=math&status=active").text


def article_class_for(card_id: int, html: str) -> str:
    pattern = (
        r'<article class="card-item([^"]*)"[^>]*>\s*<div class="card-item-head">\s*'
        r'<a href="/card/' + str(card_id) + r'"'
    )
    match = re.search(pattern, html)
    return match.group(1) if match else "（没找到那张卡）"


harness.check("列表页：对上号的是 is-self", "is-self" in article_class_for(c_ok, list_page),
              article_class_for(c_ok, list_page))
harness.check("列表页：对不上的没有 is-self", "is-self" not in article_class_for(c_bad, list_page),
              article_class_for(c_bad, list_page))
harness.check("列表页：历史卡仍是 is-self", "is-self" in article_class_for(c_hist, list_page),
              article_class_for(c_hist, list_page))

print("②d 四个模板的判据逐处统一（数出现次数，不靠存在性）")
EXPECT_VERIFIED = {"card.html": 2, "cards.html": 2, "chat.html": 4, "node.html": 2}
for name, want in EXPECT_VERIFIED.items():
    text = (ROOT / "templates" / name).read_text(encoding="utf-8")
    got = text.count("source_quote_verified != 0")
    harness.check(f"{name}：{want} 处判据都带上校验位", got == want, f"{got} 处")
for name in ("cards.html", "chat.html", "node.html"):
    text = (ROOT / "templates" / name).read_text(encoding="utf-8")
    harness.check(
        f"{name} 不再有只按 source_kind 的 is-self",
        "{{ ' is-self' if c.source_kind == 'self' else '' }}" not in text
        and "{% if c.source_kind == 'self' %}" not in text,
        "",
    )
harness.check(
    "card.html 不再有只按 source_kind 的原话金边",
    "{{ ' is-self' if card.source_kind == 'self' else '' }}" not in
    (ROOT / "templates" / "card.html").read_text(encoding="utf-8"),
    "",
)

print("②e 降级样式只作用于原话条，且引用主题变量")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
quote_rule = re.search(r"\.source-quote\.is-unverified\s*\{([^}]*)\}", CSS)
harness.check("有 .source-quote.is-unverified 规则", quote_rule is not None, "")
if quote_rule:
    body = quote_rule.group(1)
    harness.check("降级把左边线退回 --line", "border-left-color: var(--line)" in body, body)
    harness.check("降级清掉金底", "background: transparent" in body, body)
    harness.check("降级压透明度", "opacity: .85" in body, body)
harness.check(
    "降级把粗体降成 muted",
    re.search(r"\.source-quote\.is-unverified\s+b\s*\{[^}]*var\(--muted\)", CSS) is not None,
    "",
)

print("③ 按六段切卡")
six = ("【当前板块】判型\n【本步目标】先判型再动手\n【请执行】1. 代 0\n2. 看是不是 0/0\n"
       "【预期结果】确定型别\n【合格标准】你能说出为什么不能直接代\n"
       "【核查结果】不通过\n【原因】漏了前提三条\n【建议】下次先验前提")
sec = cards._tutor_sections(six)
harness.check("触发 ← 本步目标 + 合格标准",
              sec["trigger_text"] and "先判型再动手" in sec["trigger_text"]
              and "为什么不能直接代" in sec["trigger_text"],
              str(sec["trigger_text"]))
harness.check("动作 ← 请执行", "代 0" in sec["action"], str(sec["action"]))
harness.check("失效 ← 不通过 + 原因", sec["failure"] and "不通过" in sec["failure"] and "漏了前提" in sec["failure"],
              str(sec["failure"]))
harness.check("建议 ← 建议段", "先验前提" in (sec["advice"] or ""), str(sec["advice"]))
harness.check("自由对话 → None", cards._tutor_sections("随便聊聊") is None)
# 反方向（R57）：核查「通过」时不该硬造一条「失效」
six_pass = six.replace("【核查结果】不通过", "【核查结果】通过")
harness.check("核查通过 → 失效为空", cards._tutor_sections(six_pass)["failure"] is None,
              str(cards._tutor_sections(six_pass)["failure"]))

print("③b sanitize_card 的按段兜底只在空字段上用")
plain = cards.sanitize_card({"card_type": "move", "title": "x", "trigger": "t", "action": "a"})
sections = {"trigger_text": "区段的触发", "action": "区段的动作", "failure": "不通过：漏了前提"}
filled = cards.sanitize_card(
    {"card_type": "move", "title": "x", "trigger": "t", "action": "a"}, sections=sections,
)
rescued = cards.sanitize_card({"card_type": "move", "title": "只有标题"}, sections=sections)
harness.check("不传 sections 行为不变", plain is not None and plain.get("failure") is None, str(plain))
harness.check("空 failure 用区段补上", filled is not None and filled.get("failure") == "不通过：漏了前提",
              str(filled))
harness.check("已有 trigger/action 不被区段覆盖",
              filled is not None and filled.get("trigger_text") == "t" and filled.get("action") == "a",
              str(filled))
harness.check("模型没给触发/动作时由区段补上（不让六段卡丢掉）",
              rescued is not None and rescued.get("trigger_text") == "区段的触发"
              and rescued.get("action") == "区段的动作",
              str(rescued))
# 反方向（R57）：卡片类型推断没有正反两个入口
understand_six = cards.sanitize_card(
    {"title": "理解卡", "intuition": "它在干什么"}, sections=sections,
)
harness.check("有理解字段时不被区段判成招式卡（intuition 不许丢）",
              understand_six is not None and understand_six.get("card_type") == "understand"
              and understand_six.get("intuition") == "它在干什么",
              str(understand_six))
# ⚠️ 上面三条测的是**下游字段**，trigger 那条守卫被 `sanitize_card` 的
# `raw.get("trigger") or raw.get("trigger_text")` 掩盖了（变异「去掉守卫」存活）。
# 直接钉 `_fill_from_sections` 的契约：已有的一个都不许覆盖。
merged_trigger = cards._fill_from_sections({"trigger": "原文触发"}, sections)
harness.check("已有 trigger → 不写 trigger_text", "trigger_text" not in merged_trigger, str(merged_trigger))
merged_action = cards._fill_from_sections({"action": "原文动作"}, sections)
harness.check("已有 action 原样保留", merged_action.get("action") == "原文动作", str(merged_action))
merged_failure = cards._fill_from_sections({"failure": "原文失效"}, sections)
harness.check("已有 failure 原样保留", merged_failure.get("failure") == "原文失效", str(merged_failure))
harness.check("没有 sections 时原样返回（同一个对象，不改调用方输入）",
              cards._fill_from_sections({"trigger": "t"}, None) == {"trigger": "t"}, "")

print("④ 提示词写明了按段取")
PROMPT = (ROOT / "app" / "prompts" / "card_extract.md").read_text(encoding="utf-8")
harness.check("含六段取字段表", "【本步目标】+【合格标准】" in PROMPT, "")
harness.check("明写「请执行」取动作", "【请执行】" in PROMPT, "")
harness.check("明写逐字与系统核对", "逐字" in PROMPT and ("核对" in PROMPT or "校验" in PROMPT), "")

print("⑤ 指标：gate_uses 真查、tutor 三态")
before = observe.summary(conn, mid)
harness.check("gate_uses 存在且为 0", before["gate_uses"] == 0, str(before["gate_uses"]))
harness.check("tutor_verifies 存在", "tutor_verifies" in before, str(sorted(before)))
harness.check("空表时三态都是 0",
              before["tutor_verdicts"] == {"pass": 0, "fail": 0, "undecided": 0},
              str(before["tutor_verdicts"]))
sid = store.create_session(conn, mid, title="接线")
store.add_evidence(conn, "tutor_verify", session_id=sid, grade=1.0, grade_kind="binary")
store.add_evidence(conn, "tutor_verify", session_id=sid, grade=0.0, grade_kind="binary")
store.add_evidence(conn, "tutor_verify", session_id=sid, grade=None, grade_kind="none")
after = observe.summary(conn, mid)
harness.check("tutor_verifies = 3", after["tutor_verifies"] == 3, str(after["tutor_verifies"]))
harness.check("三态各 1", after["tutor_verdicts"] == {"pass": 1, "fail": 1, "undecided": 1},
              str(after["tutor_verdicts"]))
harness.check("GC7：无法判断没被算成 fail", after["tutor_verdicts"]["fail"] == 1, str(after["tutor_verdicts"]))

print("⑤b 学科过滤靠会话归属（evidence / gate_log 都没有 subject_id 列）")
python = store.get_subject(conn, "python")
pid = int(python["id"])
sp = store.create_session(conn, pid, title="别科核查")
store.add_evidence(conn, "tutor_verify", session_id=sp, grade=1.0, grade_kind="binary")
store.add_evidence(conn, "tutor_verify", session_id=None, grade=0.0, grade_kind="binary")
conn.commit()
harness.check("别科的核查不计入 math", observe.summary(conn, mid)["tutor_verifies"] == 3,
              str(observe.summary(conn, mid)["tutor_verifies"]))
harness.check("别科自己数得到", observe.summary(conn, pid)["tutor_verifies"] == 1,
              str(observe.summary(conn, pid)["tutor_verifies"]))
harness.check("会话列为 NULL 的也计入总数（不按学科过滤时）",
              observe.summary(conn, None)["tutor_verifies"] == 5,
              str(observe.summary(conn, None)["tutor_verifies"]))

print("⑤c gate_log 有行后 gate_uses = 1（真查，不是占位）")
conn.execute("INSERT INTO gate_log (session_id, decision, score, threshold, phase, created_at) "
             "VALUES (?, 'block', 0.9, 0.8, 'WAIT_FEEDBACK', '2026-11-25T00:00:00Z')", (sid,))
conn.commit()
harness.check("gate_log 有行后 gate_uses = 1", observe.summary(conn, mid)["gate_uses"] == 1,
              str(observe.summary(conn, mid)["gate_uses"]))
conn.execute("INSERT INTO gate_log (session_id, decision, score, threshold, phase, created_at) "
             "VALUES (?, 'pass', 0.1, 0.8, 'WAIT_FEEDBACK', '2026-11-25T00:00:01Z')", (sp,))
conn.commit()
harness.check("别科的闸门不计入 math", observe.summary(conn, mid)["gate_uses"] == 1,
              str(observe.summary(conn, mid)["gate_uses"]))
harness.check("「放行」也算一次闸门使用", observe.summary(conn, pid)["gate_uses"] == 1,
              str(observe.summary(conn, pid)["gate_uses"]))
harness.check("不按学科过滤时数全部", observe.summary(conn, None)["gate_uses"] == 2,
              str(observe.summary(conn, None)["gate_uses"]))

print("⑥ 聊天页观察行显示核查与三态（值，不是存在性）")
chat_html = client.get(f"/chat?subject=math&session_id={sid}").text
harness.check("显示核查次数 = 3", "核查 3 次" in chat_html, chat_html[:400])
harness.check("显示通过 1", "（通过 1 / 不过 1 /" in chat_html, "")
harness.check("显示无法判断 1", "无法判断 1）" in chat_html, "")

conn.close()
sys.exit(harness.finish("m16_11_cards_wire"))
