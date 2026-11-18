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

conn.close()
raise SystemExit(harness.finish("M1.5-T4 本场收据"))
