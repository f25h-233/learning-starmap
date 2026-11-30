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

审查修复轮次追加（T1 审查 5 条）：
  ⑦  no_cards 改名 no_nodes（名字要与「空学科」的实际语义一致）
  ⑦b dangling primary 边 → node_no_strong_card
  ⑪b Critical：冷却只看**最近一条** assistant；A(带gate) → B(不带) 必须返回 None
  ⑬ related 边不参与出题（只收 primary）
  ⑭ 没命中时 low_cover / low_information / no_node_hit 三种 reason 分得开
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
    role: str = "primary",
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
    store.link_card_node(conn, card_id, node_id, role=role)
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

print("⑦ 空学科（索引里没有任何 leaf/section 节点）→ no_nodes")
empty_subject = store.ensure_subject(conn, "gate-empty", "空学科")
empty_session = store.create_session(conn, empty_subject, title="空库")
d7 = gate.decide(conn, empty_session, QUERY_A)
harness.check("decide → reason=no_nodes", d7.reason == "no_nodes" and d7.matched is False,
              f"{d7.reason}/{d7.matched}")
harness.check("reason 在封闭枚举里", d7.reason in gate.REASONS, d7.reason)
harness.check("no_cards 已从枚举里删掉（名字与实际语义不符）", "no_cards" not in gate.REASONS,
              str(gate.REASONS))
harness.check("low_cover 进了枚举", "low_cover" in gate.REASONS, str(gate.REASONS))

print("⑦b dangling primary 边：节点在索引里，但卡被归档/换学科 → no_node_hit")
# `_build_index` 只把 index.card_text 当作 IDF 语料；真正决定「有没有可递卡」
# 的是 `_eligible_cards` → `store.node_cards`（按 card.status 过滤）。
# 计划的 §5.2 `no_cards`「节点上根本没有 active 招式卡」在这个实现里**到不了**
# ——节点命中但没有 active 卡时先走 `node_no_strong_card`。改名为 `no_nodes`
# 之后，枚举里不再有一个名字与实际不符的 reason。
dangling_subject, dangling_nodes = new_subject("gate-dangling", ("罗尔定理",))
dangling_card = new_card(dangling_subject, dangling_nodes["罗尔定理"])
store.set_card_status(conn, dangling_card, "deprecated")
dangling_session = store.create_session(conn, dangling_subject, title="卡被归档")
d7b = gate.decide(conn, dangling_session, QUERY_A)
harness.check("卡被归档后 → 节点仍命中，但没有可递的卡",
              d7b.reason == "node_no_strong_card" and d7b.matched is False,
              f"{d7b.reason}/{d7b.matched}")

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

print("⑪b【Critical】冷却只看**最近一条** assistant，不是「最近一条带 gate 的」")
# 缺陷形态：查询在 SQL 里就 `json_extract(...) IS NOT NULL` 过滤 → 找的是
# 「最近一条带闸门的 assistant」。链路：拦截(A,带gate) → 用户回话 → cooldown
# 放行 → 模型正常回答(B,不带gate) → 用户再问 → 查询跳过 B 又找到 A → 又 cooldown
# → **此后每次提问都放行，闸门永久失效**。
# 这一条在旧实现下必红：A 之后追加 B（无 gate），必须返回 None。
chain_session = store.create_session(conn, a_subject, title="首次拦截后的下一轮")
gate_a = store.add_message(
    conn, chain_session, "assistant", "先试一步。",
    meta={"gate": {"log_id": 7, "node_title": "一、罗尔定理"}},
)
harness.check("前提：A 带 gate → 认得（冷却成立）",
              store.latest_gate_meta(conn, chain_session) is not None, "")
reply_b = store.add_message(
    conn, chain_session, "assistant", "好。那你继续问 —— 我不打断了。",
    meta={"elapsed_ms": 900},          # 普通一轮：有 meta，但**没有** gate
)
chain_meta = store.latest_gate_meta(conn, chain_session)
harness.check("A(带gate) → B(不带gate) 之后返回 None（不是回头找到 A）",
              chain_meta is None, str(chain_meta))
harness.check("last_was_gate 为 False（冷却解除）",
              gate.last_was_gate(conn, chain_session) is False, "")
chain_reason = gate.decide(conn, chain_session, QUERY_A).reason
harness.check("冷却解除后重新参与匹配（不再是 cooldown）", chain_reason != "cooldown",
              chain_reason)
# 旧实现下这一问仍报 cooldown → 闸门在这一场里永久失效。上面两条就是它的守卫。
harness.check("B 之后闸门仍会拦（这条在旧实现下必红）",
              gate.decide(conn, chain_session, QUERY_A).matched is True,
              gate.decide(conn, chain_session, QUERY_A).reason)
# B 没有 meta_json 的对照组：NULL 也不能让查询抛错或回退到 A
null_session = store.create_session(conn, a_subject, title="B 无 meta")
store.add_message(conn, null_session, "assistant", "x", meta={"gate": {"log_id": 8}})
store.add_message(conn, null_session, "assistant", "y")       # meta_json IS NULL
harness.check("B 的 meta_json 是 NULL → 也返回 None（不回退到更早的 A）",
              store.latest_gate_meta(conn, null_session) is None,
              str(store.latest_gate_meta(conn, null_session)))
# 本场**唯一**一条 assistant 带 gate 时，冷却照常生效（⑪ 已测，这里钉反向的
# 「B 带 gate、A 不带」：取最近那条，所以仍认得）
late_gate_session = store.create_session(conn, a_subject, title="B 带 gate")
store.add_message(conn, late_gate_session, "assistant", "a", meta={"elapsed_ms": 1})
late_gate = store.add_message(
    conn, late_gate_session, "assistant", "b", meta={"gate": {"log_id": 11}},
)
harness.check("最近一条带 gate（更早那条不带）→ 认得最近这条",
              (store.latest_gate_meta(conn, late_gate_session) or {}).get("message_id")
              == int(late_gate["id"]),
              str(store.latest_gate_meta(conn, late_gate_session)))

# 键名精确匹配（json_extract 顶层 `$.gate`）：嵌套键不算，非 dict 不算，
# 键名里带 gate 的其它键不算。`LIKE '%"gate"%'` 会被 `"gateway"` 之类误命中。
note_session = store.create_session(conn, a_subject, title="gate_note 不误命中")
store.add_message(conn, note_session, "assistant", "x", meta={"gate_note": {"log_id": 9}})
harness.check("meta 键是 gate_note 时不算闸门记录（json_extract 精确键）",
              store.latest_gate_meta(conn, note_session) is None,
              str(store.latest_gate_meta(conn, note_session)))
nested_session = store.create_session(conn, a_subject, title="嵌套 gate 键")
store.add_message(conn, nested_session, "assistant", "x", meta={"route": {"gate": 0}})
harness.check("嵌套键 {\"route\": {\"gate\": 0}} 不算（只看顶层 $.gate）",
              store.latest_gate_meta(conn, nested_session) is None,
              str(store.latest_gate_meta(conn, nested_session)))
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
harness.check("脏 meta_json 不让查询抛错（json.loads 有 try）",
              dirty_error == "" and dirty_meta is None, dirty_error or str(dirty_meta))
# 合法 JSON 但不是对象：`"[]"` 能 loads，但 `meta.get` 会 AttributeError。
# 这条在缺 `isinstance(meta, dict)` 守卫时会炸在查询里（整轮聊天 500）。
for raw_json in ("[]", "123", '"gate"', "null"):
    notobj_session = store.create_session(conn, a_subject, title=f"非对象 JSON {raw_json}")
    conn.execute(
        "INSERT INTO message(session_id, seq, role, content, meta_json, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (notobj_session, 1, "assistant", "x", raw_json, db.utcnow()),
    )
    conn.commit()
    try:
        notobj_meta = store.latest_gate_meta(conn, notobj_session)
        notobj_error = ""
    except Exception as exc:  # noqa: BLE001
        notobj_meta, notobj_error = None, f"{type(exc).__name__}: {exc}"
    harness.check(f"非对象 JSON {raw_json} → 返回 None 不抛错",
                  notobj_error == "" and notobj_meta is None,
                  notobj_error or str(notobj_meta))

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

print("⑬ related 边不参与出题（只收 role='primary'）")
# `store.node_cards` 返回 primary + related。相关边是给星图连线用的：
# 真实库有 27 条 related 强信号边，会让《6.2.3 列表操作》借到 len()/for/return
# 这些**不属于列表操作**的卡。这里造「卡 primary 挂在 Y、related 挂在 X」，
# 断言 X 命中时它不被递出。
rel_subject, rel_nodes = new_subject("gate-related", ("列表操作", "循环结构"))
rel_x, rel_y = rel_nodes["列表操作"], rel_nodes["循环结构"]
rel_card = new_card(rel_subject, rel_y, role="primary", signal="stuck_then_solved",
                    title="先初始化再往末尾追加", trigger="看到没有 append 报错")
store.link_card_node(conn, rel_card, rel_x, role="related")
rel_session = store.create_session(conn, rel_subject, title="related")
d13 = gate.decide(conn, rel_session, "列表操作是啥")
harness.check("节点命中但只有 related 边 → node_no_strong_card",
              d13.reason == "node_no_strong_card", f"{d13.reason}/{d13.matched}")
harness.check("related 卡的 id 不在 cards 里（旧实现会递出去）",
              rel_card not in [c["id"] for c in d13.cards], str(rel_card))
# 反方向：把同一条边改成 primary → 立刻可递（证明挡的是 role，不是卡本身）。
# ⚠️ 不能再用 link_card_node 加一条：card_node 的 UNIQUE(card_id, node_id)
#    会让第二条 INSERT OR IGNORE 静默失效，测试就成了空断言。
conn.execute(
    "UPDATE card_node SET role = 'primary' WHERE card_id = ? AND node_id = ?",
    (rel_card, rel_x),
)
conn.commit()
d13b = gate.decide(conn, rel_session, "列表操作是啥")
harness.check("补上 primary 边后同一张卡可递（挡的是 role，不是卡）",
              d13b.matched is True and [c["id"] for c in d13b.cards] == [rel_card],
              f"{d13b.reason}/{[(c['id'], c.get('role')) for c in d13b.cards]}")

print("⑭ 没命中时的三种 reason 分得开（调参方向不同）")
# low_cover：命中了有信息量的词，但覆盖率没到阈值（阈值高低问题）。
# 目标节点 3 个 gram 里只命中 1 个 → cover = 1/3 < 0.5，而该词 idf ≥ 2。
lc_subject, lc_nodes = new_subject("gate-lowcover", ("泰勒公式",))
lc_session = store.create_session(conn, lc_subject, title="low_cover")
d14 = gate.decide(conn, lc_session, "泰勒是啥")
harness.check("只覆盖 1/3 且命中词有信息量 → low_cover",
              d14.reason == "low_cover" and d14.matched is False,
              f"{d14.reason}/{d14.matched}")
# low_information：有重叠，但**所有**重叠词的 IDF 都低于门槛（泛词）。
# 让「函数」出现在 7 个节点里 → idf = ln(19/7.5) ≈ 0.93 < 2.0。
li_subject = store.ensure_subject(conn, "gate-lowinfo", "low_information")
for title in FILLERS:
    store.insert_node(conn, li_subject, title)
for title in ("函数的定义", "函数的性质", "函数的极限", "函数的连续性",
              "函数的图像", "复合函数", "函数的单调性"):
    store.insert_node(conn, li_subject, title)
li_session = store.create_session(conn, li_subject, title="low_information")
d14b = gate.decide(conn, li_session, "函数是什么意思")
harness.check("有重叠但全是泛词 → low_information",
              d14b.reason == "low_information" and d14b.matched is False,
              f"{d14b.reason}/{d14b.matched}")
# no_node_hit：一个 gram 都不重叠（话题完全不在知识树里）
d14c = gate.decide(conn, li_session, "量子色动力学是什么")
harness.check("零重叠 → no_node_hit", d14c.reason == "no_node_hit", d14c.reason)

conn.close()
sys.exit(harness.finish("m2g_01_match"))
