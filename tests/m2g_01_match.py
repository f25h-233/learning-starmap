#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-1：闸门匹配核心（分词 / IDF / decide）的 12 条断言组。

全部纯本地：不调模型、不联网（GC33）。

夹具按**学科隔离**：每个场景一个 subject，因为 `_build_index` 按 subject
取语料——混在一起会让 IDF 与节点命中互相污染。

IDF 门槛的构造：`idf(g) = ln((N+1)/(df+0.5))`，默认 floor=2.0 要求
`N >= 11`（df=1 时 ln(12/1.5)=2.08）。所以每个夹具学科都铺 11 个无关
填充节点，凑够文档数；**卡片标题/触发文本刻意避开提问里的 gram**，
否则 df 抬高会把命中词的 IDF 压到门槛以下（那是有效的实现行为，
只是夹具会变成在测「上下文不够」而不是在测目标判据）。

对应 brief 步骤 1.5 的 12 条：
  1 core_title / 2 grams / 3-6 is_question / 7 空库 / 8 只有 context_only 卡 /
  9 夹具 A / 10 夹具 C / 11 冷却 / 12 source_kind='self' 不进 cards
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
# 起一次 app 是为了跑迁移 + 种 math/python 两个学科（与 m16_06_gate.py 同装配）。
client = harness.client(settings)

from app import db, store
from app.services import gate

conn = db.connect(settings.db_path)

QUERY_A = "罗尔定理是啥来着"

#: 无关填充节点。它们的 gram 不许与下面任何一条提问重叠——
#: 重叠会改变 df，也会让「只有一个节点命中」的前提不成立。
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


def new_subject(slug: str, titles: tuple[str, ...] = ()) -> tuple[int, dict[str, int]]:
    """一个独立学科：11 个填充节点 + 指定标题的目标节点。"""
    subject_id = store.ensure_subject(conn, slug, slug)
    for title in FILLERS:
        store.insert_node(conn, subject_id, title)
    ids = {title: store.insert_node(conn, subject_id, title) for title in titles}
    return subject_id, ids


def new_card(
    subject_id: int,
    node_id: int,
    *,
    signal: str = "error_corrected",
    source_kind: str = "borrowed",
    title: str = "先验证前提再动手",
    trigger: str = "看到结论就直接套",
) -> int:
    """active + move 卡，挂 primary。字段走 `store.CARD_COLUMNS` 白名单。"""
    card_id = store.insert_card(
        conn,
        {
            "subject_id": subject_id,
            "card_type": "move",
            "title": title,
            "short_title": "验证前提",
            "trigger_text": trigger,
            "action": "逐条核对前提再动笔",
            "product": "一份核对过的前提清单",
            "status": "active",
            "source_kind": source_kind,
            "signal": signal,
            "value_score": 0.8,
        },
    )
    store.link_card_node(conn, card_id, node_id, role="primary")
    return card_id


print("① core_title：去掉序号噪声，留下内容词")
for raw, want in (
    ("一、罗尔定理", "罗尔定理"),
    ("4.4.1 遍历循环：for", "遍历循环：for"),
    ("（一）罗尔定理", "罗尔定理"),
    ("第一节 函数", "函数"),
    ("附录Ⅱ 傅里叶级数", "傅里叶级数"),
):
    got = gate.core_title(raw)
    harness.check(f"core_title({raw!r}) == {want!r}", got == want, repr(got))

print("② grams：中文 bigram（跳过停用词/虚词）+ ASCII 单词")
g2 = gate.grams("罗尔定理")
harness.check("grams('罗尔定理') 含 罗尔/尔定/定理", {"罗尔", "尔定", "定理"} <= set(g2), str(g2))
g2b = gate.grams("这个函数的导数")
harness.check("停用 bigram「这个」被丢掉", "这个" not in g2b, str(g2b))
harness.check("含虚词的 bigram「数的」「的导」被丢掉", not ({"数的", "的导"} & set(g2b)), str(g2b))
harness.check("内容 bigram「函数」保留", "函数" in g2b, str(g2b))
harness.check("ASCII 3+ 字符词小写入 grams（for）", "for" in gate.grams("遍历循环：for"),
              str(gate.grams("遍历循环：for")))

print("③ is_question：疑问标记（啥）")
harness.check(f"is_question({QUERY_A!r}) 为 True", gate.is_question(QUERY_A) is True,
              str(gate.is_question(QUERY_A)))

print("④ is_question：DONE 标记在前半段 → 不是提问")
for text in ("我懂了，既然已知 f′(ξ)>0", "我明白了，所以这一步成立"):
    harness.check(f"is_question({text!r}) 为 False", gate.is_question(text) is False,
                  str(gate.is_question(text)))

print("⑤ is_question：DONE 否定守卫")
harness.check("「我不懂了，为什么 X」为 True（为什么是疑问标记）",
              gate.is_question("我不懂了，为什么 X") is True,
              str(gate.is_question("我不懂了，为什么 X")))
# ⚠️ 上面那句字面里其实**没有**「我懂了」子串（不字隔在中间），守卫没被考到。
# 这条才是真正考守卫的夹具：DONE「搞清楚了」前两个字是「我没」。
harness.check("「我没搞清楚了，为什么 X」为 True（否定前缀挡住 DONE）",
              gate.is_question("我没搞清楚了，为什么 X") is True,
              str(gate.is_question("我没搞清楚了，为什么 X")))
# 反方向：无否定的 DONE 即使句尾有语气词，也不当提问。
harness.check("「我算出来了，下一步呢」为 False（DONE 无否定 → 陈述）",
              gate.is_question("我算出来了，下一步呢") is False,
              str(gate.is_question("我算出来了，下一步呢")))

print("⑥ is_question：「原来」不在 DONE 表里")
text6 = "原来表达式的运算结果不是相等的吗"
harness.check(f"is_question({text6!r}) 为 True", gate.is_question(text6) is True,
              str(gate.is_question(text6)))

print("⑦ 空库：没有节点 → no_cards")
empty_subject = store.ensure_subject(conn, "gate-empty", "空学科")
empty_session = store.create_session(conn, empty_subject, title="空库")
d7 = gate.decide(conn, empty_session, QUERY_A)
harness.check("decide → reason=no_cards", d7.reason == "no_cards" and d7.matched is False,
              f"{d7.reason}/{d7.matched}")
harness.check("reason 在封闭枚举里", d7.reason in gate.REASONS, d7.reason)

print("⑧ 只有 context_only 卡：节点命中，但没有可递的强信号卡")
ctx_subject, ctx_nodes = new_subject("gate-ctx", ("罗尔定理",))
ctx_node = ctx_nodes["罗尔定理"]
ctx_card = new_card(ctx_subject, ctx_node, signal="context_only")
ctx_session = store.create_session(conn, ctx_subject, title="context_only")
d8 = gate.decide(conn, ctx_session, QUERY_A)
harness.check("decide → reason=node_no_strong_card",
              d8.reason == "node_no_strong_card" and d8.matched is False,
              f"{d8.reason}/{d8.matched}")
harness.check("节点确实命中了（node_id 是目标节点，不是 None）", d8.node_id == ctx_node,
              str(d8.node_id))
harness.check("cards 为空", d8.cards == [], str(d8.cards))
harness.check("context_only 卡的 id 不在结果里",
              ctx_card not in [c.get("id") for c in d8.cards], str(ctx_card))

print("⑨ 夹具 A：节点 + 强信号卡 + 真问句 → 拦")
a_subject, a_nodes = new_subject("gate-a", ("一、罗尔定理",))
a_node = a_nodes["一、罗尔定理"]
stuck_id = new_card(a_subject, a_node, signal="stuck_then_solved", title="先回想当时的绕法")
err_id = new_card(a_subject, a_node, signal="error_corrected", title="先找当初错在哪")
a_session = store.create_session(conn, a_subject, title="夹具A")
d9 = gate.decide(conn, a_session, QUERY_A)
harness.check("夹具 A matched=True / reason=blocked",
              d9.matched is True and d9.reason == "blocked", f"{d9.matched}/{d9.reason}")
harness.check("node_title 是原节点标题（序号没被抹进结果）", d9.node_title == "一、罗尔定理",
              str(d9.node_title))
harness.check("cards[0] 是 error_corrected（优先级最高）",
              bool(d9.cards) and d9.cards[0]["signal"] == "error_corrected",
              str([c.get("signal") for c in d9.cards]))
harness.check("两张强信号卡都在，顺序 = 错过的 > 卡过的",
              [c["id"] for c in d9.cards] == [err_id, stuck_id],
              str([c["id"] for c in d9.cards]))
harness.check("score = 1.0（query 覆盖节点全部 gram）", d9.score == 1.0, str(d9.score))
harness.check("默认档位随结果返回（medium / 0.5 / 2.0）",
              (d9.strictness, d9.node_cover, d9.idf_floor) == ("medium", 0.5, 2.0),
              str((d9.strictness, d9.node_cover, d9.idf_floor)))

print("⑩ 夹具 C：两个节点分数接近 → ambiguous")
c_subject, c_nodes = new_subject("gate-c", ("泰勒公式", "泰勒展开"))
c_session = store.create_session(conn, c_subject, title="夹具C")
d10 = gate.decide(conn, c_session, "泰勒公式和泰勒展开有什么区别")
harness.check("decide → reason=ambiguous", d10.reason == "ambiguous" and d10.matched is False,
              f"{d10.reason}/{d10.matched}")
harness.check("歧义时不给节点", d10.node_id is None, str(d10.node_id))

print("⑪ 冷却：上一条 assistant 消息带 gate meta → 本轮放行")
a2_session = store.create_session(conn, a_subject, title="冷却")
gate_msg = store.add_message(
    conn,
    a2_session,
    "assistant",
    "先别急着看 —— 你先想想当时是怎么绕过去的。",
    meta={"gate": {"log_id": 1, "node_title": "一、罗尔定理"}},
)
meta11 = store.latest_gate_meta(conn, a2_session)
harness.check("latest_gate_meta 返回 {message_id, gate}",
              meta11 == {"message_id": int(gate_msg["id"]),
                         "gate": {"log_id": 1, "node_title": "一、罗尔定理"}},
              str(meta11))
harness.check("last_was_gate 为 True", gate.last_was_gate(conn, a2_session) is True, "")
d11 = gate.decide(conn, a2_session, QUERY_A)
harness.check("decide → reason=cooldown", d11.reason == "cooldown" and d11.matched is False,
              f"{d11.reason}/{d11.matched}")
d11b = gate.decide(conn, a2_session, "嗯")
harness.check("冷却先于问句判据（非问句也报 cooldown）", d11b.reason == "cooldown",
              d11b.reason)

# 反 LIKE：`latest_tutor_meta` 用子串匹配，键名里带 tutor 就会误命中；
# gate 这边必须精确匹配 `$.gate`。
# ⚠️ 光造「只有 gate_note」的消息区分不了两种实现（都返回 None）。真正的
# R14 形态是：**更晚**一条消息的 JSON 里有 `"gate"` 这个子串（嵌套键或数组值），
# 而**更早**一条才是真闸门。LIKE 会把水位线跳到那条无状态消息 → 冷却丢了；
# json_extract 只看顶层 `$.gate`，继续往前找。
# （实测过：写进**值**里的 "gate" 会被 json.dumps 转义成 \"gate\"，LIKE 反而
#  不中——那种夹具测不出东西。嵌套键 `{"route": {"gate": 0}}` 才是能区分的。）
like_session = store.create_session(conn, a_subject, title="LIKE 会踩的形态")
real_gate_msg = store.add_message(
    conn, like_session, "assistant", "先试一步。", meta={"gate": {"log_id": 3}},
)
store.add_message(conn, like_session, "assistant", "x", meta={"route": {"gate": 0}})
like_meta = store.latest_gate_meta(conn, like_session)
harness.check("更晚消息里有嵌套 \"gate\" 键 → 仍找到更早那条真闸门（不是返回 None）",
              like_meta is not None
              and like_meta["message_id"] == int(real_gate_msg["id"]),
              str(like_meta))
harness.check("该会话的冷却生效（LIKE 实现下这里会是 blocked）",
              gate.decide(conn, like_session, QUERY_A).reason == "cooldown",
              gate.decide(conn, like_session, QUERY_A).reason)

note_session = store.create_session(conn, a_subject, title="gate_note 不误命中")
store.add_message(conn, note_session, "assistant", "x", meta={"gate_note": {"log_id": 9}})
harness.check("meta 键是 gate_note 时不算闸门记录（json_extract 精确键）",
              store.latest_gate_meta(conn, note_session) is None,
              str(store.latest_gate_meta(conn, note_session)))
str_session = store.create_session(conn, a_subject, title="gate 不是 dict")
store.add_message(conn, str_session, "assistant", "x", meta={"gate": "abc"})
harness.check("gate 值不是 dict 时返回 None",
              store.latest_gate_meta(conn, str_session) is None,
              str(store.latest_gate_meta(conn, str_session)))
dirty_session = store.create_session(conn, a_subject, title="脏 meta_json")
conn.execute(
    "INSERT INTO message(session_id, seq, role, content, meta_json, created_at) "
    "VALUES (?,?,?,?,?,?)",
    (dirty_session, 1, "assistant", "x", "{oops json", db.utcnow()),
)
conn.commit()
try:
    dirty_meta = store.latest_gate_meta(conn, dirty_session)
    dirty_error = ""
except Exception as exc:  # noqa: BLE001
    dirty_meta, dirty_error = None, f"{type(exc).__name__}: {exc}"
harness.check("脏 meta_json 不让查询抛错（json_valid 前置）",
              dirty_error == "" and dirty_meta is None, dirty_error or str(dirty_meta))

print("⑫ source_kind='self' 的卡不进 cards")
e_subject, e_nodes = new_subject("gate-self", ("罗尔定理",))
e_node = e_nodes["罗尔定理"]
borrowed_id = new_card(e_subject, e_node, signal="error_corrected", title="先补前提清单")
self_id = new_card(e_subject, e_node, signal="error_corrected", source_kind="self",
                   title="先看自己卡过的地方")
e_session = store.create_session(conn, e_subject, title="self 卡")
d12 = gate.decide(conn, e_session, QUERY_A)
harness.check("decide matched=True", d12.matched is True, f"{d12.matched}/{d12.reason}")
harness.check("cards 只有 borrowed 那张",
              [c["id"] for c in d12.cards] == [borrowed_id],
              str([c["id"] for c in d12.cards]))
harness.check("self 卡的 id 不在 cards 里", self_id not in [c["id"] for c in d12.cards],
              str(self_id))

conn.close()
sys.exit(harness.finish("m2g_01_match"))
