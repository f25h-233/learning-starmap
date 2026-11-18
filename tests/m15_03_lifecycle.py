#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T3：生命周期——draft 过期归档、休眠视图、归档卡可达可复活。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import cards, observe

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

print("① draft 过期：14 天前的 draft 归档，新的不动，active 不动")
old = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "老草稿", "status": "draft"}
)
fresh = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "新草稿", "status": "draft"}
)
live = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "在用的卡"})
conn.execute(
    "UPDATE card SET created_at = ? WHERE id = ?", (db.utcnow_offset(-24 * 20), old)
)
conn.commit()
harness.check("过期前有 2 张 draft", db.scalar(conn, "SELECT COUNT(*) FROM card WHERE status='draft'", (), 0) == 2)
undone = cards.expire_drafts(conn, settings)
harness.check("只归档了 1 张", undone == 1, str(undone))
harness.check("老草稿 → deprecated", store.get_card(conn, old)["status"] == "deprecated", str(store.get_card(conn, old)["status"]))
harness.check("新草稿还在 draft", store.get_card(conn, fresh)["status"] == "draft")
harness.check("active 不受影响", store.get_card(conn, live)["status"] == "active")
harness.check("第二次是 0（幂等）", cards.expire_drafts(conn, settings) == 0)

print("② 休眠：30 天没被打开过的 active 卡")
sid = store.create_session(conn, mid, title="休眠测试")
dorm = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "睡了很久"})
awake = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "昨天看过"})
conn.execute("UPDATE card SET created_at = ? WHERE id IN (?, ?)", (db.utcnow_offset(-24 * 60), dorm, awake))
conn.commit()
observe.record(conn, "card_view", subject_id=mid, card_id=awake)
# 负例：新建的卡不该出现在休眠页。没有它，dormant 分支失效退回平铺 active 时
# 「睡了很久」照样在页面上，休眠页的 HTTP 路径等于没被验证。
recent = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "新近的卡"})
conn.commit()
sleeping = cards.dormant_cards(conn, mid)
ids = [c["id"] for c in sleeping]
harness.check("休眠列表含睡了很久的", dorm in ids, str(ids))
harness.check("休眠列表不含刚看过的", awake not in ids, str(ids))
harness.check("休眠列表不含新建的卡", live not in ids, str(ids))
dorm_html = client.get(f"/cards?subject=math&view=dormant").text
harness.check("休眠页 200 且列出它", "睡了很久" in dorm_html, dorm_html[:200])
harness.check("休眠页不含新建的卡（dormant 分支真的生效）", "新近的卡" not in dorm_html, dorm_html[:300])
harness.check("休眠页说明口径", "睡着的卡" in dorm_html, dorm_html[:300])

print("③ 归档可达：status=deprecated 列出归档卡，能复活")
client.post(f"/api/cards/{dorm}/archive")
arch_html = client.get("/cards?subject=math&status=deprecated").text
harness.check("归档页列出这张卡", "睡了很久" in arch_html, arch_html[:300])
harness.check("归档页有放回按钮", "restoreCard(" in arch_html, arch_html[:300])
harness.check("归档页没有归档按钮", "archiveCard(" not in arch_html, arch_html[:300])
client.post(f"/api/cards/{dorm}/restore")
harness.check("复活后回到 active", store.get_card(conn, dorm)["status"] == "active")

print("④ status=all 含归档卡（旧行为扩展，不是回归）")
client.post(f"/api/cards/{dorm}/archive")
all_html = client.get("/cards?subject=math&status=all").text
harness.check("all 列出归档卡", "睡了很久" in all_html, all_html[:300])

print("⑤ 启动时跑一次过期，不会把新卡误伤")
conn.close()
settings2 = harness.temp_settings()
harness.client(settings2)   # 先建库：create_app 跑迁移 + 种学科
conn2 = db.connect(settings2.db_path)
mid2 = int(store.get_subject(conn2, "math")["id"])
fresh_id = store.insert_card(conn2, {"subject_id": mid2, "card_type": "move", "title": "启动前一刻"})
# 守卫样本：库里必须真有一张超期 draft，否则「启动后没有超期 draft」恒为真，
# 把 boot 段的 expire_drafts 整行删掉测试也照样绿。
old_id = store.insert_card(
    conn2, {"subject_id": mid2, "card_type": "move", "title": "启动前就该归档", "status": "draft"}
)
conn2.execute(
    "UPDATE card SET created_at = ? WHERE id = ?", (db.utcnow_offset(-24 * 20), old_id)
)
conn2.commit()
harness.check("启动前有一张超期 draft", store.get_card(conn2, old_id)["status"] == "draft")
conn2.close()
harness.client(settings2)   # 再 create_app 一次：boot 段会 expire_drafts
conn3 = db.connect(settings2.db_path)
harness.check("超期 draft 被启动清理归档", store.get_card(conn3, old_id)["status"] == "deprecated", str(store.get_card(conn3, old_id)["status"]))
harness.check("新卡没被启动清理误伤", store.get_card(conn3, fresh_id)["status"] == "active")
harness.check("启动后库里没有超期 draft", db.scalar(
    conn3,
    "SELECT COUNT(*) FROM card WHERE status='draft' AND created_at < ?",
    (db.utcnow_offset(-24 * cards.DRAFT_EXPIRE_DAYS),),
    0,
) == 0)
conn3.close()

raise SystemExit(harness.finish("M1.5-T3 生命周期"))
