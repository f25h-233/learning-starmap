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
conn.commit()
resp = client.post(f"/api/cards/undo-accepted?session_id={s2}")
harness.check("批量撤销 HTTP 200", resp.status_code == 200, resp.text[:300])
harness.check("撤回了 2 张", resp.json().get("undone") == 2, str(resp.json()))
harness.check(
    "本场无 active",
    db.scalar(conn, "SELECT COUNT(*) FROM card WHERE session_id=? AND status='active'", (s2,), 0) == 0,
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
cards_html = client.get("/cards?subject=math").text
harness.check("卡库有归档按钮", "archiveCard(" in cards_html, cards_html[:200])

conn.close()
raise SystemExit(harness.finish("M1.5-T2 自动收下 + 撤销"))
