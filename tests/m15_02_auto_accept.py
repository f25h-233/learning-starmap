#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T2：新卡自动收下、24h 撤销、归档（Archive 而非 Delete）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import cards
from app.services import search as search_svc

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

print("① 默认收下：insert_card 不再落到 draft")
cid = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "自动卡"})
conn.commit()
row = store.get_card(conn, cid)
harness.check("默认 status = active", row["status"] == "active", str(row.get("status")))
harness.check("accepted_by = auto", row.get("accepted_by") == "auto", str(row.get("accepted_by")))
harness.check("accepted_at 有值", bool(row.get("accepted_at")), str(row.get("accepted_at")))

print("② 显式 draft 仍然尊重（存疑卡 / 手工标记）")
cid_draft = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "存疑卡", "status": "draft"}
)
conn.commit()
harness.check("显式 draft 不被改写", store.get_card(conn, cid_draft)["status"] == "draft")
harness.check(
    "显式 draft 不算自动收下",
    store.get_card(conn, cid_draft).get("accepted_by") is None,
    str(store.get_card(conn, cid_draft).get("accepted_by")),
)

print("②b 显式 active 不再静默获得 accepted_by='auto'（终审 M-b）")
# 调用方亲口说了 status='active'，就意味着它自己知道这张卡是谁收下的；
# 静默补 auto 会让「自动化收下的卡」统计与撤销窗口沾上手工卡。
cid_explicit_active = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "显式 active 卡", "status": "active"}
)
conn.commit()
ea = store.get_card(conn, cid_explicit_active)
harness.check("显式 active 仍是 active", ea["status"] == "active", str(ea["status"]))
harness.check("显式 active 不补 accepted_by", ea.get("accepted_by") is None, str(ea.get("accepted_by")))
harness.check("显式 active 不补 accepted_at", ea.get("accepted_at") is None, str(ea.get("accepted_at")))
harness.check("显式 active 不可撤销（不是 auto 收下的）", cards.can_undo(ea) is False, str(ea.get("accepted_by")))
# 反方向：不传 status 的调用方仍要拿到 auto + accepted_at（否则自动收下的统计全空）
cid_implicit = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "不传 status 卡"}
)
conn.commit()
harness.check(
    "不传 status 仍默认 auto 收下",
    store.get_card(conn, cid_implicit).get("accepted_by") == "auto"
    and bool(store.get_card(conn, cid_implicit).get("accepted_at")),
    str(store.get_card(conn, cid_implicit)),
)
# 调用方自己传的 accepted_by 不能在 active 分支被覆盖成 auto
cid_user_side = store.insert_card(
    conn,
    {"subject_id": mid, "card_type": "move", "title": "带 accepted_by 的卡", "accepted_by": "user", "accepted_at": "2026-11-18T00:00:00Z"},
)
conn.commit()
harness.check(
    "调用方给的 accepted_by / accepted_at 原样保留",
    store.get_card(conn, cid_user_side).get("accepted_by") == "user"
    and store.get_card(conn, cid_user_side).get("accepted_at") == "2026-11-18T00:00:00Z",
    str(store.get_card(conn, cid_user_side)),
)
# extract_from_turn 是唯一的产品级调用方：它显式传 accepted_by='auto'，不受本条改动影响
from app.services import cards as cards_svc  # noqa: PLC0415

EXTRACT_SRC = (Path(__file__).resolve().parent.parent / "app" / "services" / "cards.py").read_text(encoding="utf-8")
harness.check(
    "extract_from_turn 显式传 accepted_by='auto'（M-b 未改变产品路径）",
    '"accepted_by": "auto"' in EXTRACT_SRC and '"status": "active"' in EXTRACT_SRC,
    "cards.py 里没有显式 accepted_by",
)

print("③ 撤销窗口：24h 内可撤，过点拒绝")
card = store.get_card(conn, cid)
harness.check("新卡可撤销", cards.can_undo(card) is True)
resp = client.post(f"/api/cards/{cid}/undo")
harness.check("撤销 HTTP 200", resp.status_code == 200, resp.text[:300])
back = store.get_card(conn, cid)
harness.check("撤销后回到 draft", back["status"] == "draft", str(back["status"]))
harness.check("撤销后 accepted_by 清空", back.get("accepted_by") is None, str(back.get("accepted_by")))

# 手工造一张 25 小时前的卡
store.update_card(conn, cid, {"status": "active"})
conn.execute(
    "UPDATE card SET accepted_by = 'auto', accepted_at = ? WHERE id = ?",
    (db.utcnow_offset(-25), cid),
)
conn.commit()
stale = store.get_card(conn, cid)
harness.check("25h 的卡不可撤销", cards.can_undo(stale) is False)
resp = client.post(f"/api/cards/{cid}/undo")
harness.check("过窗撤销 HTTP 400", resp.status_code == 400, resp.text[:300])
harness.check("过窗后状态不变", store.get_card(conn, cid)["status"] == "active")

# 恰好 23h59m 仍可撤
conn.execute(
    "UPDATE card SET accepted_by = 'auto', accepted_at = ? WHERE id = ?",
    (db.utcnow_offset(-23), cid),
)
conn.commit()
harness.check("23h 的卡可撤销", cards.can_undo(store.get_card(conn, cid)) is True)

print("④ 异常时间字符串不许 500")
conn.execute(
    "UPDATE card SET accepted_by = 'auto', accepted_at = 'not-a-date' WHERE id = ?", (cid,)
)
conn.commit()
harness.check("坏时间判为不可撤销", cards.can_undo(store.get_card(conn, cid)) is False)
harness.check("坏时间撤销返回 None（端点转 404）", cards.undo_accept(conn, settings, cid) is None)

print("⑤ 用户手工确认的卡不受 24h 窗口约束")
cid_user = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "用户确认卡", "status": "draft"}
)
conn.commit()
cards.confirm_card(conn, settings, cid_user)
uo = store.get_card(conn, cid_user)
harness.check("confirm_card 写 accepted_by = user", uo.get("accepted_by") == "user", str(uo.get("accepted_by")))
harness.check("user 收下的卡不可 undo", cards.can_undo(uo) is False)

print("⑥ 归档 = Archive 而非 Delete")
resp = client.post(f"/api/cards/{cid_user}/archive")
harness.check("归档 HTTP 200", resp.status_code == 200, resp.text[:300])
arch = store.get_card(conn, cid_user)
harness.check("状态 = deprecated", arch["status"] == "deprecated", str(arch["status"]))
found = store.list_cards(conn, subject_id=mid, statuses=("deprecated",))
harness.check("归档卡仍在库里可查", any(c["id"] == cid_user for c in found), str(len(found)))
harness.check("归档卡不在 active 列表", all(c["id"] != cid_user for c in store.list_cards(conn, subject_id=mid)))
resp = client.post(f"/api/cards/{cid_user}/restore")
harness.check("复活 HTTP 200", resp.status_code == 200, resp.text[:300])
rev = store.get_card(conn, cid_user)
harness.check("复活后 active", rev["status"] == "active", str(rev["status"]))
harness.check("复活记为 user 收下", rev.get("accepted_by") == "user", str(rev.get("accepted_by")))

print("⑦ 批量撤销：端点幂等、只撤 24h 内的")
s2 = store.create_session(conn, mid, title="批量撤销")
for i in range(2):
    store.insert_card(conn, {"subject_id": mid, "session_id": s2, "card_type": "move", "title": f"批量{i}"})
# 超窗样本：只撤 24h 内的，这张 30 小时前的必须留下
stale_id = store.insert_card(
    conn, {"subject_id": mid, "session_id": s2, "card_type": "move", "title": "批量超窗"}
)
conn.execute("UPDATE card SET accepted_at = ? WHERE id = ?", (db.utcnow_offset(-30), stale_id))
conn.commit()
resp = client.post(f"/api/cards/undo-accepted?session_id={s2}")
harness.check("批量撤销 HTTP 200", resp.status_code == 200, resp.text[:300])
harness.check("只撤回 24h 内的 2 张", resp.json().get("undone") == 2, str(resp.json()))
harness.check(
    "两张新的回到 draft",
    db.scalar(conn, "SELECT COUNT(*) FROM card WHERE session_id=? AND status='draft'", (s2,), 0) == 2,
)
harness.check(
    "30h 的那张仍是 active", store.get_card(conn, stale_id)["status"] == "active",
    str(store.get_card(conn, stale_id)["status"]),
)
resp2 = client.post(f"/api/cards/undo-accepted?session_id={s2}")
harness.check("再撤一次是 0（幂等）", resp2.json().get("undone") == 0, str(resp2.json()))

print("⑧ 本场「刚收下」列表只收 24h 内的 auto 卡")
s3 = store.create_session(conn, mid, title="新收下")
new_id = store.insert_card(conn, {"subject_id": mid, "session_id": s3, "card_type": "move", "title": "刚收"})
conn.commit()
listed = cards.session_new_cards(conn, s3)
harness.check("列表含刚才那张", any(c["id"] == new_id for c in listed), str([c["id"] for c in listed]))
conn.execute("UPDATE card SET accepted_at = ? WHERE id = ?", (db.utcnow_offset(-30), new_id))
conn.commit()
harness.check("超过 24h 掉出列表", all(c["id"] != new_id for c in cards.session_new_cards(conn, s3)))

# 偏差（brief 说 X，实际 Y）：brief 的 ⑧ 把 s3 里唯一一张卡推到 30 小时前，
# 紧接着 ⑨ 又要断言「刚收下」区里出现撤回按钮与短句柄——两者不能同时成立。
# 这里把时间戳拨回「刚刚」，让 ⑨ 看到非空的 just_accepted 分区（不改任何断言）。
conn.execute("UPDATE card SET accepted_at = ? WHERE id = ?", (db.utcnow(), new_id))
conn.commit()

print("⑨ 聊天页：收据头版 + 刚收下 + 草稿三分区")
html = client.get(f"/chat?subject=math&session_id={s3}").text
harness.check("有收据区", 'id="session-digest"' in html, html[:200])
harness.check("有「刚收下」区", 'id="just-accepted"' in html, html[:200])
harness.check("有撤回按钮", "undoAccept(" in html, html[:200])
harness.check("不再有「全部收下」按钮", "confirmAllDrafts(" not in html, html[:200])
harness.check("页面仍渲染短句柄", "刚收" in html)

print("⑩ 卡详情页与卡库：丢弃 → 归档")
card_html = client.get(f"/card/{cid_user}").text
harness.check("详情页有归档按钮", "archiveCard(" in card_html, card_html[:200])
harness.check("详情页不再有「丢弃」", ">丢弃<" not in card_html, card_html[:200])
cards_html = client.get("/cards?subject=math&status=active").text
harness.check("卡库有归档按钮", "archiveCard(" in cards_html, cards_html[:200])

print("⑪ 归档卡仍可搜索（Archive 而非 Delete 的字面承诺）")
# ⑥ 里 cid_user 被复活成 active 了，这里重新归档一张，才有无争议的 deprecated 样本
client.post(f"/api/cards/{cid_user}/archive")
# search_all 不传 statuses → 默认必须带上 deprecated，否则「归档可搜索」是假话
found = search_svc.search_all(conn, settings, "用户确认卡", subject_id=mid)
found_ids = [c["id"] for c in found["cards"]]
harness.check("search_all 能搜到归档卡", cid_user in found_ids, str(found_ids))
harness.check(
    "搜到的那张 status = deprecated",
    any(c["id"] == cid_user and c["status"] == "deprecated" for c in found["cards"]),
    str([(c["id"], c["status"]) for c in found["cards"]]),
)
resp = client.get("/search", params={"subject": "math", "q": "用户确认卡"})
harness.check("搜索页给归档卡打「已归档」标记", "已归档" in resp.text, resp.text[:400])

print("⑫ 前端轮询看 new 而不是 drafts（答完自动冒卡）")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
poll_body = js.split("async function pollDrafts", 1)[1].split("\n  }", 1)[0]
harness.check("pollDrafts 读 data.new", "data.new" in poll_body, poll_body[:400])
harness.check("pollDrafts 不再读 data.drafts", "data.drafts" not in poll_body, poll_body[:400])
chat_tpl = (Path(__file__).resolve().parent.parent / "templates" / "chat.html").read_text(encoding="utf-8")
harness.check("页面注入 STARMAP_NEW_COUNT", "STARMAP_NEW_COUNT" in chat_tpl, chat_tpl[:300])
# 划重点（capture）走的是同一个坑：抽出来的卡也在 new 里，按 drafts 重渲染会清空面板
harness.check(
    "capture 成功后不再按 data.drafts 重渲染",
    "renderDrafts(data.drafts" not in js,
    "app.js 里仍有 renderDrafts(data.drafts…)",
)

print("⑬ 撤销错误二分：user 收下的卡不该报「超过 24 小时」")
cid_user2 = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "用户卡二号", "status": "draft"}
)
conn.commit()
cards.confirm_card(conn, settings, cid_user2)
err = cards.undo_accept(conn, settings, cid_user2)
harness.check(
    "user 收下 → error = not_auto",
    isinstance(err, dict) and err.get("error") == "not_auto",
    str(err),
)
resp = client.post(f"/api/cards/{cid_user2}/undo")
harness.check("端点 400 且不报超窗文案", resp.status_code == 400 and "超过 24 小时" not in resp.text, resp.text[:300])

print("⑭ 归档 / 撤销必须删向量（GC14 守卫）")
fake = harness.FakeOllama()
esettings = harness.temp_settings(
    embed={"enabled": True, "base_url": fake.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
harness.client(esettings)  # 建库 + 种学科
from app import embed  # noqa: PLC0415  —— 放在这里以便上面的 settings 先就位

econn = db.connect(esettings.db_path)
emid = int(store.get_subject(econn, "math")["id"])
embed.reset_health_cache()
arch_id = store.insert_card(econn, {"subject_id": emid, "card_type": "move", "title": "极限归档卡"})
undo_id = store.insert_card(econn, {"subject_id": emid, "card_type": "move", "title": "极限撤销卡"})
econn.commit()
# 归档样本走 confirm_card（用户收下 → 有向量）；撤销样本必须保持 auto 才能撤，
# 所以直接手动建索引（等价于 extract_from_turn 的自动收下 + 建索引）。
cards.confirm_card(econn, esettings, arch_id)
embed.index_item(econn, esettings, f"card:{undo_id}", "极限撤销卡", timeout=10)
keys_before = {key for key, _ in embed.search(econn, esettings, "极限", k=50)}
harness.check(
    "两张卡都进了向量索引",
    f"card:{arch_id}" in keys_before and f"card:{undo_id}" in keys_before,
    str(sorted(keys_before)),
)
cards.archive_card(econn, esettings, arch_id)
keys_after_archive = {key for key, _ in embed.search(econn, esettings, "极限", k=50)}
harness.check("归档后向量已删", f"card:{arch_id}" not in keys_after_archive, str(sorted(keys_after_archive)))
cards.undo_accept(econn, esettings, undo_id)
keys_after_undo = {key for key, _ in embed.search(econn, esettings, "极限", k=50)}
harness.check("撤销后向量已删", f"card:{undo_id}" not in keys_after_undo, str(sorted(keys_after_undo)))
harness.check(
    "remove_item 对不存在的向量也返回 True",
    embed.remove_item(econn, esettings, "card:999999") is True,
)
econn.close()
fake.stop()

conn.close()
raise SystemExit(harness.finish("M1.5-T2 自动收下 + 撤销"))
