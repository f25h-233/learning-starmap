#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T4：本场收据——LLM 聚类、确定性回退、基础/难点分流、领域模式。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import digest

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
sid = store.create_session(conn, mid, title="收据测试")


def add(title, signal, node=None):
    card_id = store.insert_card(
        conn,
        {
            "subject_id": mid,
            "session_id": sid,
            "card_type": "move",
            "title": title,
            "short_title": title[:8],
            "trigger_text": f"看到 {title}",
            "action": "动手",
        },
    )
    conn.execute("UPDATE card SET signal = ? WHERE id = ?", (signal, card_id))
    if node is not None:
        store.link_card_node(conn, card_id, node)
    conn.commit()
    return card_id


leaf_a = store.insert_node(conn, mid, "中值定理", slug="digest-a", kind="leaf")
leaf_b = store.insert_node(conn, mid, "辅助函数", slug="digest-b", kind="leaf")
c1 = add("看到至少存在一点先看导数", "error_corrected", leaf_a)
c2 = add("端点处处可导才能用罗尔", "stuck_then_solved", leaf_a)
c3 = add("辅助函数先代端点验零", "transferable", leaf_b)
c4 = add("只写转换不提原式", None, leaf_b)

print("① 分流：强信号在前，其余进基础")
strong, basic = digest.split_by_signal([store.get_card(conn, i) for i in (c1, c2, c3, c4)])
harness.check("强信号 2 张", [c["id"] for c in strong] == [c1, c2], str([c["id"] for c in strong]))
harness.check("基础 2 张", sorted(c["id"] for c in basic) == sorted([c3, c4]), str([c["id"] for c in basic]))

print("② 归一化：去重 / 越界丢弃 / 未覆盖进兜底")
cards_by_id = {i: store.get_card(conn, i) for i in (c1, c2, c3, c4)}
raw = [
    {"name": "中值定理怎么选", "takeaway": "先看端点能不能谈", "card_ids": [c1, c2]},
    {"name": "重复进组", "takeaway": "不该发生", "card_ids": [c1]},
    {"name": "越界", "takeaway": "不该出现", "card_ids": [c2, 99999]},
]
items = digest.normalize_items(raw, set(cards_by_id), cards_by_id)
harness.check("主题数 = 2（重复名的并进来，越界组被清空后丢弃）", len(items) == 2, json.dumps(items, ensure_ascii=False))
covered = [cid for it in items for cid in it["card_ids"]]
harness.check("每张卡最多出现一次", len(covered) == len(set(covered)), str(covered))
harness.check("没有越界 id", 99999 not in covered, str(covered))
# 偏差：原断言 sorted(covered) == [c1, c2] 与下一条「其余 = [c3, c4]」自相矛盾
#（covered 把兜底组也算进去了）。按意图改成只看模型给出的主题组。
themed = [cid for it in items if it["name"] != "其余" for cid in it["card_ids"]]
harness.check("两张卡都在", sorted(themed) == [c1, c2], str(themed))
rest = [it for it in items if it["name"] == "其余"]
harness.check("未覆盖的进了「其余」", len(rest) == 1 and sorted(rest[0]["card_ids"]) == [c3, c4], json.dumps(rest, ensure_ascii=False))
harness.check("兜底组是基础", bool(rest) and rest[0]["kind"] == "basic", str(rest[0].get("kind") if rest else None))

print("③ 归一化：强信号卡被放进 basic 组也要纠正")
raw2 = [{"name": "一股脑", "takeaway": "全放一起", "card_ids": [c1, c2, c3, c4], "kind": "basic"}]
items2 = digest.normalize_items(raw2, set(cards_by_id), cards_by_id)
kinds = {cid: it["kind"] for it in items2 for cid in it["card_ids"]}
harness.check("强信号卡在 main 组", kinds.get(c1) == "main", str(kinds))
# 空守卫修正：上面那条即使删掉「按 signal 重判 kind」也恒绿（item 默认就是 main）。
# 真正能红的是反方向：全基础的组必须被判成 basic。
raw3 = [{"name": "全是基础", "takeaway": "没有强信号", "card_ids": [c3, c4]}]
items3 = digest.normalize_items(raw3, set(cards_by_id), cards_by_id)
kinds3 = {cid: it["kind"] for it in items3 for cid in it["card_ids"]}
harness.check("全基础组判为 basic", kinds3.get(c3) == "basic", str(kinds3))

print("③b 截断绝不丢卡：兜底组自己落进 overflow 时也要把卡接回来")
# 审查 C1：原实现 `if it["name"] != "其余"` 把兜底组自己的卡排除在 spare 之外，
# 而「其余」恒在列表尾部 → 5 个模型主题 + 其余时整组被切掉、卡静默消失。
fake = {100 + i: {"id": 100 + i, "signal": None} for i in range(7)}
raw6 = [{"name": f"主题{i}", "takeaway": "", "card_ids": [100 + i]} for i in range(6)]
items6 = digest.normalize_items(raw6, set(fake), fake)
harness.check(
    "6 主题 + 1 张散卡 → 6 组（5 主题 + 重建的其余）",
    len(items6) == 6 and items6[-1]["name"] == "其余",
    json.dumps(items6, ensure_ascii=False),
)
harness.check(
    "6 主题时一张不丢",
    sorted(cid for it in items6 for cid in it["card_ids"]) == sorted(fake),
    str([it["card_ids"] for it in items6]),
)
raw5 = [{"name": f"主题{i}", "takeaway": "", "card_ids": [100 + i]} for i in range(5)]
items5 = digest.normalize_items(raw5, set(fake), fake)
harness.check(
    "5 主题 + 其余正好 6 组（其余在下标 5）",
    len(items5) == 6 and items5[-1]["name"] == "其余",
    json.dumps(items5, ensure_ascii=False),
)
harness.check(
    "「其余」被切掉后卡全部重新出现",
    sorted(cid for it in items5 for cid in it["card_ids"]) == sorted(fake),
    str([it["card_ids"] for it in items5]),
)
rest5 = [it for it in items5 if it["name"] == "其余"]
harness.check(
    "重建的「其余」收下了被砍的散卡",
    len(rest5) == 1 and sorted(rest5[0]["card_ids"]) == [105, 106],
    json.dumps(rest5, ensure_ascii=False),
)
# 模型自己返回名为「其余」的主题：不能造出两个同名组（否则截断时接不住卡）
raw_dup_rest = [
    {"name": f"主题{i}", "takeaway": "", "card_ids": [100 + i]} for i in range(5)
] + [{"name": "其余", "takeaway": "模型自己写的", "card_ids": [105]}]
items_dup = digest.normalize_items(raw_dup_rest, set(fake), fake)
dup_rests = [it for it in items_dup if it["name"] == "其余"]
harness.check("「其余」只有一组", len(dup_rests) == 1, json.dumps(items_dup, ensure_ascii=False))
harness.check(
    "模型版「其余」吞下了散卡（106）",
    len(dup_rests) == 1 and 106 in dup_rests[0]["card_ids"] and 105 in dup_rests[0]["card_ids"],
    json.dumps(dup_rests, ensure_ascii=False),
)

print("③c 回退分组同样截到 MAX_THEMES，且卡一张不丢")
# 审查附带 #3：fallback_items 原先是「切片 + append 其余」——若被保留的前 5 组里
# 已经有一个叫「其余」的组（节点名就是「其余」），就会冒出第二个同名组。
# 把它放在最前面，保证它落在被保留的那一半里。
fb_nodes = [store.insert_node(conn, mid, "其余", slug="digest-fb-rest", kind="leaf")]
fb_nodes += [
    store.insert_node(conn, mid, f"回退节点{i}", slug=f"digest-fb-{i}", kind="leaf") for i in range(6)
]
fb_ids = []
for i, node_id in enumerate(fb_nodes):
    cid = store.insert_card(
        conn,
        {
            "subject_id": mid,
            "session_id": sid,
            "card_type": "move",
            "title": f"回退卡{i}",
            "short_title": f"回退{i}",
        },
    )
    store.link_card_node(conn, cid, node_id)
    fb_ids.append(cid)
conn.commit()
fb_cards = [store.get_card(conn, cid) for cid in fb_ids]
fb_items = digest.fallback_items(conn, fb_cards)
# 合同：最多 MAX_THEMES 组、最多一个兜底组、卡一张不丢。
# 本例里节点名本身就叫「其余」，它排在前 5 组内 → 被砍的卡并进这一组，不会另造一组。
harness.check("回退分组不超上限", len(fb_items) <= digest.MAX_THEMES, str(len(fb_items)))
harness.check(
    "回退截断也不丢卡",
    sorted(cid for it in fb_items for cid in it["card_ids"]) == sorted(fb_ids),
    str([it["card_ids"] for it in fb_items]),
)
fb_rests = [it for it in fb_items if it["name"] == "其余"]
harness.check("回退里「其余」只有一组（不造第二个）", len(fb_rests) == 1, str([it["name"] for it in fb_items]))
# 排序后组序 = 卡片插入序（全是 basic、大小相同）→ 被砍的是最后两组各 1 张。
# 那一组「其余」本来就含 fb_ids[0]（节点名就叫「其余」），合并后被砍的卡追加在后面。
# 老实现会冒出两个「其余」：[0] 与 [最后两张]，正是这条要抓的。
harness.check(
    "被砍的卡并进了那唯一一组「其余」",
    len(fb_rests) == 1 and sorted(fb_rests[0]["card_ids"]) == sorted([fb_ids[0], *fb_ids[-2:]]),
    json.dumps(fb_rests, ensure_ascii=False) + " expected " + str([fb_ids[0], *fb_ids[-2:]]),
)
# 收尾：这些回退卡不能留在 sid 里污染后面的收据断言
conn.execute("UPDATE card SET status = 'deprecated' WHERE id IN (%s)" % ",".join("?" for _ in fb_ids), fb_ids)
conn.commit()

print("④ 生成：LLM 正常路径")
mock = {
    "themes": [
        {"name": "中值定理怎么选", "takeaway": "先问端点能不能谈", "card_ids": [c1, c2]},
        {"name": "辅助函数", "takeaway": "写完先代端点验零", "card_ids": [c3]},
    ]
}
harness.set_mock_response(settings, "digest", json.dumps(mock, ensure_ascii=False))
result = digest.generate(conn, settings, sid)
harness.check("status = ok", result["status"] == "ok", str(result))
harness.check("落库成功", db.one(conn, "SELECT id FROM session_digest WHERE session_id = ?", (sid,)) is not None)
harness.check("items 至少 2 组", len(result["items"]) >= 2, json.dumps(result["items"], ensure_ascii=False))
covered = [cid for it in result["items"] for cid in it["card_ids"]]
harness.check("四张卡全被覆盖", sorted(covered) == sorted([c1, c2, c3, c4]), str(covered))

print("⑤ 生成：LLM 输出烂 → 回退确定性分组")
harness.set_mock_response(settings, "digest", "这不是 JSON")
result = digest.generate(conn, settings, sid)
harness.check("status = fallback", result["status"] == "fallback", str(result))
harness.check("回退仍有 4 张卡", sorted(cid for it in result["items"] for cid in it["card_ids"]) == sorted([c1, c2, c3, c4]))
names = [it["name"] for it in result["items"]]
harness.check("回退按主节点命名", "中值定理" in names or "辅助函数" in names, str(names))

print("⑥ 重建幂等：同 session 只有一行，主题不重复")
before = db.scalar(conn, "SELECT COUNT(*) FROM session_digest", (), 0)
# 空守卫修正：原来重建用的是和 ④ 一模一样的 mock，_save 的 UPDATE 分支即使整个不写库
#（if existing: return）也全绿。换成一组只此一次的主题名，证明重建真的覆盖了旧内容。
mock2 = {
    "themes": [
        {"name": "重建后的第一组", "takeaway": "覆盖旧收据", "card_ids": [c1, c2]},
        {"name": "重建后的第二组", "takeaway": "覆盖旧收据", "card_ids": [c3, c4]},
    ]
}
harness.set_mock_response(settings, "digest", json.dumps(mock2, ensure_ascii=False))
digest.generate(conn, settings, sid)
after = db.scalar(conn, "SELECT COUNT(*) FROM session_digest WHERE session_id = ?", (sid,), 0)
harness.check("session_digest 只有一行", after == 1, str(after))
harness.check("总数没变多", db.scalar(conn, "SELECT COUNT(*) FROM session_digest", (), 0) == before)
stored_row = store.one(conn, "SELECT items_json FROM session_digest WHERE session_id = ?", (sid,))
harness.check(
    "重建真的覆盖了内容（UPDATE 分支不是空写）",
    stored_row is not None and "重建后的第一组" in (stored_row.get("items_json") or ""),
    str(stored_row)[:300],
)

print("⑦ 失效卡掉出收据：归档一张，收据里不再出现")
client.post(f"/api/cards/{c3}/archive")
stored = digest.get(conn, sid)
all_ids = [cid for it in stored["items"] for cid in it["card_ids"]]
harness.check("归档卡不在收据", c3 not in all_ids, str(all_ids))
harness.check("其余三张都在", sorted(all_ids) == sorted([c1, c2, c4]), str(all_ids))
harness.check("没有空主题", all(it["card_ids"] for it in stored["items"]), json.dumps(stored["items"], ensure_ascii=False))
client.post(f"/api/cards/{c3}/restore")

print("⑦b 组被整组归档 → 该主题整组消失（『没有空主题』的真样本）")
# 空守卫修正：上面 ⑦ 的归档卡 c3 所在组还有 c4，组不会变空 →「没有空主题」恒真、
# 删掉 get() 里的 `if not ids: continue` 也不会红。这里专造一个单卡主题再归档它。
mock_solo = {
    "themes": [
        {"name": "两张卡的组", "takeaway": "留着", "card_ids": [c1, c2]},
        {"name": "单卡主题", "takeaway": "马上会被归档", "card_ids": [c4]},
    ]
}
harness.set_mock_response(settings, "digest", json.dumps(mock_solo, ensure_ascii=False))
digest.generate(conn, settings, sid)
client.post(f"/api/cards/{c4}/archive")
solo_stored = digest.get(conn, sid)
solo_names = [it["name"] for it in solo_stored["items"]]
harness.check("空掉的主题整组消失", "单卡主题" not in solo_names, str(solo_names))
harness.check("其余主题保留且非空", all(it["card_ids"] for it in solo_stored["items"]), json.dumps(solo_stored["items"], ensure_ascii=False))
client.post(f"/api/cards/{c4}/restore")
harness.set_mock_response(settings, "digest", json.dumps(mock, ensure_ascii=False))

print("⑦c 撤回的卡也掉出收据（审查 I2：撤回 = 我不认它）")
# 空守卫说明：⑦/⑦b 只覆盖了「归档」。撤回走的是 status='draft' 这条路，
# _session_cards 本来就把 draft 放行 → 原实现里撤回的卡仍留在收据上。
undo_resp = client.post(f"/api/cards/{c2}/undo")
harness.check("撤回 200", undo_resp.status_code == 200, undo_resp.text[:200])
harness.check("撤回后是 draft", store.get_card(conn, c2)["status"] == "draft", str(store.get_card(conn, c2).get("status")))
undone_ids = [cid for it in digest.get(conn, sid)["items"] for cid in it["card_ids"]]
harness.check("撤回的卡不在收据", c2 not in undone_ids, str(undone_ids))
harness.check("同组其他卡还在", c1 in undone_ids, str(undone_ids))
client.post(f"/api/cards/{c2}/confirm")
harness.check(
    "重新收下后回到收据",
    c2 in [cid for it in digest.get(conn, sid)["items"] for cid in it["card_ids"]],
    str([cid for it in digest.get(conn, sid)["items"] for cid in it["card_ids"]]),
)

print("⑧ 页面与 API")
resp = client.post(f"/api/sessions/{sid}/digest")
harness.check("POST digest 200", resp.status_code == 200, resp.text[:400])
body = resp.json()
harness.check("API 返回 items", isinstance(body.get("items"), list) and len(body["items"]) >= 2, str(body)[:300])
page = client.get(f"/session/{sid}/digest")
harness.check("收据全量页 200", page.status_code == 200, str(page.status_code))
harness.check("全量页列出主题名", body["items"][0]["name"] in page.text, page.text[:300])
harness.check("全量页有退回聊天", f"/chat?subject=math&session_id={sid}" in page.text)
chat_html = client.get(f"/chat?subject=math&session_id={sid}").text
harness.check("聊天右栏头版显示收据", body["items"][0]["name"] in chat_html, chat_html[:400])
harness.check("头版最多 4 行", chat_html.count('class="digest-line"') <= 4, str(chat_html.count('class="digest-line"')))
# 空守卫修正：只有 2 个主题时「≤ 4」永远成立。补一条真正验截断的：
# preview(limit=1) 必须只剩 1 组（默认 limit=4 的切片逻辑同源）。
harness.check("preview 的 limit 真的截断", len(digest.preview(conn, sid, limit=1)) == 1, str(digest.preview(conn, sid, limit=1)))
from app.services import observe
harness.check("digest_view 记了一次", observe.summary(conn, mid)["digest_views"] >= 1, str(observe.summary(conn, mid)))

print("⑧b 头版真的截断在 4 行（5 个主题 → 只渲染 4 行）")
# 空守卫修正：上面「头版最多 4 行」在只有 3 个主题时恒真。这里单独造一场 5 张卡、
# 5 个主题的收据，断言第 5 个主题名不进聊天右栏——preview/模板任一环节不截断都会红。
t_sid = store.create_session(conn, mid, title="五主题")
t_ids = []
for i in range(5):
    t_ids.append(
        store.insert_card(
            conn,
            {
                "subject_id": mid,
                "session_id": t_sid,
                "card_type": "move",
                "title": f"五主题卡{i}",
                "short_title": f"卡{i}",
            },
        )
    )
conn.commit()
mock5 = {
    "themes": [
        {"name": f"五主题之{i}", "takeaway": f"第 {i} 条", "card_ids": [t_ids[i]]} for i in range(5)
    ]
}
harness.set_mock_response(settings, "digest", json.dumps(mock5, ensure_ascii=False))
resp5 = client.post(f"/api/sessions/{t_sid}/digest")
harness.check("五主题收据落库", resp5.status_code == 200 and len(resp5.json().get("items", [])) == 5, resp5.text[:300])
five_html = client.get(f"/chat?subject=math&session_id={t_sid}").text
harness.check("头版恰好 4 行", five_html.count('class="digest-line"') == 4, str(five_html.count('class="digest-line"')))
harness.check("第 5 个主题没进头版", "五主题之4" not in five_html)
harness.set_mock_response(settings, "digest", json.dumps(mock, ensure_ascii=False))

print("⑨ 领域模式：新学保留基础卡，复习只留强信号")
harness.check("默认模式 = new", digest.get_mode(conn) == "new", digest.get_mode(conn))
resp = client.post("/api/config/card_mode", json={"mode": "review"})
harness.check("切换 200", resp.status_code == 200, resp.text[:200])
harness.check("模式已存", digest.get_mode(conn) == "review")
review_items = digest.get(conn, sid)["items"]
review_ids = [cid for it in review_items for cid in it["card_ids"]]
harness.check("复习模式只留强信号卡", sorted(review_ids) == sorted([c1, c2]), str(review_ids))
resp = client.post("/api/config/card_mode", json={"mode": "new"})
back_items = digest.get(conn, sid)["items"]
harness.check("切回新学，四张卡回来", sorted(cid for it in back_items for cid in it["card_ids"]) == sorted([c1, c2, c3, c4]))
try:
    resp = client.post("/api/config/card_mode", json={"mode": "bogus"})
    harness.check("未知模式 400", resp.status_code == 400, str(resp.status_code))
except Exception as exc:  # TestClient 在 raise_server_exceptions 下可能直接抛
    harness.check("未知模式 400", False, f"抛了异常而不是 400：{exc}")

print("⑩ 空场：没有卡时不出收据也不崩")
empty_sid = store.create_session(conn, mid, title="空场")
resp = client.post(f"/api/sessions/{empty_sid}/digest")
harness.check("空场 200", resp.status_code == 200, resp.text[:300])
harness.check("空场 items = 0", resp.json().get("items") == [], str(resp.json())[:200])

print("⑪ 全 draft 的会话：空收据是明确状态，且绝不白花一次模型调用")
# 真实库 session 11 抓到的缺陷（不是审查臆测）：_session_cards 放行 active+draft，
# generate 把 17 张历史 draft 全送给模型并落库，而 get() 又回头看 status=='active'
# 全部过滤掉 → 页面显示「本场还没有卡」，一次 LLM 调用白花。两种读法必须同口径。
draft_only_sid = store.create_session(conn, mid, title="全草稿场")
draft_only_ids = [
    store.insert_card(
        conn,
        {
            "subject_id": mid,
            "session_id": draft_only_sid,
            "card_type": "move",
            "title": f"草稿卡{i}",
            "short_title": f"草稿{i}",
            "status": "draft",  # 显式 draft：存疑/撤回，还没被收下
        },
    )
    for i in range(3)
]
conn.commit()
# mock 故意只引用 draft 卡：只要 generate 真把卡发给模型，items 就非空、llm_call 就多一行。
harness.set_mock_response(
    settings,
    "digest",
    json.dumps(
        {"themes": [{"name": "不该出现的主题", "takeaway": "", "card_ids": [draft_only_ids[0]]}]},
        ensure_ascii=False,
    ),
)
calls_before = db.scalar(conn, "SELECT COUNT(*) FROM llm_call", (), 0)
empty_result = digest.generate(conn, settings, draft_only_sid)
calls_after = db.scalar(conn, "SELECT COUNT(*) FROM llm_call", (), 0)
harness.check("全草稿场 generate 返回空 items", empty_result["items"] == [], json.dumps(empty_result, ensure_ascii=False))
harness.check(
    "全草稿场没调模型（llm_call 无新增）",
    calls_after == calls_before,
    f"{calls_before} -> {calls_after}",
)
stored_empty = digest.get(conn, draft_only_sid)
harness.check(
    "get() 同样是空收据（与 generate 同口径）",
    stored_empty is not None and stored_empty["items"] == [],
    json.dumps(stored_empty, ensure_ascii=False),
)
harness.check(
    "空收据是明确状态（session_digest 有一行）",
    db.scalar(conn, "SELECT COUNT(*) FROM session_digest WHERE session_id = ?", (draft_only_sid,), 0) == 1,
    "没有落库行 = 页面分不清「没生成」和「没有卡」",
)

conn.close()
raise SystemExit(harness.finish("M1.5-T4 本场收据"))
