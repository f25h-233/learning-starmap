#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T6：指标改造——退役确认率，新增归档率 / 收据展开率 / 主题打开数。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import observe

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

print("① 确认率已退役")
summary = observe.summary(conn, mid)
harness.check("confirm_rate 不再存在", "confirm_rate" not in summary, str(sorted(summary)))
harness.check("confirm_pct 不再存在", "confirm_pct" not in summary, str(sorted(summary)))

print("② 归档率 = deprecated / 曾收下的总数")
sid = store.create_session(conn, mid, title="指标")
a = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "在用的"})
b = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "归档的"})
c = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "存疑的", "status": "draft"})
# 第二张 draft：让 draft 数与 deprecated 数不相等。否则「分母误取 cards_total
# (active+draft)」与正确口径 (active+deprecated) 在这组数据上恰好都得 0.5，
# 「归档率 = 1/2」这条断言就杀不掉那个变异（空守卫）。
d = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "待定的", "status": "draft"})
conn.commit()
client.post(f"/api/cards/{b}/archive")
summary = observe.summary(conn, mid)
harness.check("cards_active = 1", summary["cards_active"] == 1, str(summary["cards_active"]))
harness.check("cards_draft = 2", summary["cards_draft"] == 2, str(summary["cards_draft"]))
harness.check("cards_archived = 1", summary["cards_archived"] == 1, str(summary["cards_archived"]))
harness.check("cards_total = active + draft（不含 archived）", summary["cards_total"] == 3, str(summary["cards_total"]))
harness.check("归档率 = 1/2（不含 draft）", abs(summary["archive_rate"] - 0.5) < 1e-9, str(summary["archive_rate"]))
harness.check("归档率显示 50%", summary["archive_pct"] == "50%", str(summary["archive_pct"]))

print("②b 归档计数只数 deprecated，不把 active 混进来")
# 守卫：上一组 active 与 archived 都是 1，把 archived 的 SUM 条件误写成
# status='active' 也恰好得 1，测试仍绿。这里再收一张 active 把两个数掰开。
store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "第二张在用的"})
conn.commit()
summary = observe.summary(conn, mid)
harness.check("cards_active = 2", summary["cards_active"] == 2, str(summary["cards_active"]))
harness.check(
    "cards_archived 仍是 1（不数 active）", summary["cards_archived"] == 1, str(summary["cards_archived"])
)
harness.check(
    "归档率变成 1/3", abs(summary["archive_rate"] - 0.3333) < 1e-9, str(summary["archive_rate"])
)
harness.check("归档率显示 33%", summary["archive_pct"] == "33%", str(summary["archive_pct"]))

print("③ 收据展开率 = 有 digest_view 的会话数 / 有收据的会话数")
harness.check("没有收据时是 None", summary["digest_open_rate"] is None, str(summary["digest_open_rate"]))
harness.check("显示为破折号", summary["digest_pct"] == "—", summary["digest_pct"])
s2 = store.create_session(conn, mid, title="有收据")
store.insert_card(conn, {"subject_id": mid, "session_id": s2, "card_type": "move", "title": "收据里的卡"})
conn.commit()
client.post(f"/api/sessions/{s2}/digest")
summary = observe.summary(conn, mid)
harness.check("有收据未展开 = 0%", summary["digest_open_rate"] == 0.0, str(summary["digest_open_rate"]))
client.get(f"/session/{s2}/digest")
summary = observe.summary(conn, mid)
harness.check("展开一次 = 100%", summary["digest_open_rate"] == 1.0, str(summary["digest_open_rate"]))
harness.check("digest_views 计数", summary["digest_views"] >= 1, str(summary["digest_views"]))

print("③b 展开率按不同会话计（不按点击次数），且按学科隔离")
# 守卫：分子是 COUNT(DISTINCT session_id) 不是 COUNT(*)。
# 再立一份没打开的收据，并把 s2 的收据点第二次：
#   会话计数 → 1 个已打开会话 / 2 份收据 = 0.5；
#   点击计数 → 2 次点击 / 2 份收据 = 1.0。两者可区分。
s3 = store.create_session(conn, mid, title="有收据没展开")
store.insert_card(conn, {"subject_id": mid, "session_id": s3, "card_type": "move", "title": "第三场的卡"})
conn.commit()
client.post(f"/api/sessions/{s3}/digest")
client.get(f"/session/{s2}/digest")
# 守卫：别的学科的收据不能混进分母。python 立一份并打开。
python = store.get_subject(conn, "python")
pid = int(python["id"])
sp = store.create_session(conn, pid, title="别科的收据")
store.insert_card(conn, {"subject_id": pid, "session_id": sp, "card_type": "move", "title": "python 的卡"})
conn.commit()
client.post(f"/api/sessions/{sp}/digest")
client.get(f"/session/{sp}/digest")
summary = observe.summary(conn, mid)
harness.check("同一场点两次只算一个会话 = 1/2", summary["digest_open_rate"] == 0.5, str(summary["digest_open_rate"]))
harness.check("digest_views = 2（点击次数与会话数不同）", summary["digest_views"] == 2, str(summary["digest_views"]))
harness.check(
    "别科的收据不计入 math",
    observe.summary(conn, pid)["digest_open_rate"] == 1.0,
    str(observe.summary(conn, pid)),
)

print("④ 主题打开数")
harness.check("theme_views 存在", "theme_views" in summary, str(sorted(summary)))

print("⑤ gate_uses 已是真查（M1.6-12 接线），M2 之前表里没行所以是 0")
# M1.6-T11 改口径：这行原来断言的是「硬编码 0 占位」。现在 gate_uses 从 gate_log
# 真查（`m16_11_cards_wire.py` ⑤c 用「插一行就变 1」钉住它真在查），
# 这里的 0 变成「这张表目前确实没有行」，而不是「这个键是常量」。
harness.check("gate_uses = 0（真查 gate_log；M2 之前表里没行）",
              summary["gate_uses"] == 0, str(summary["gate_uses"]))
harness.check("tutor 三态计数齐全",
              set(summary["tutor_verdicts"]) == {"pass", "fail", "undecided"}, str(summary["tutor_verdicts"]))

print("⑥ 侧栏不再显示确认率，显示新的三个数")
html = client.get(f"/chat?subject=math&session_id={s2}").text
harness.check("没有「确认率」", "确认率" not in html, html[:300])
harness.check("有「回看」", "回看" in html)
harness.check("有「十秒找回」", "十秒找回" in html)
# 偏差：brief 原断言是 `"归档" in html`——侧栏抽屉里每个卡都有 title="归档" 的 × 按钮，
# 这条恒真，删掉侧栏这一行也不会红。改成比对侧栏真正渲染出的数值。
sidebar_summary = observe.summary(conn, mid)
harness.check(
    "侧栏渲染归档率数值",
    f"归档 {sidebar_summary['archive_pct']}" in html,
    html[:600],
)
harness.check(
    "侧栏渲染收据展开数值",
    f"收据展开 {sidebar_summary['digest_pct']}" in html,
    html[:600],
)

print("⑦ 空学科不崩；历史卡/accepted_by 不参与口径")
empty_sub = store.ensure_subject(conn, "geo", "地质")
harness.check("空学科 summary 不崩", observe.summary(conn, int(empty_sub))["archive_rate"] is None)
harness.check("空学科显示破折号", observe.summary(conn, int(empty_sub))["archive_pct"] == "—")
# 守卫：只有 draft 时不产生归档率（draft 不进分母，分母为 0）。
only_draft = store.ensure_subject(conn, "solo", "独科")
store.insert_card(conn, {"subject_id": int(only_draft), "card_type": "move", "title": "只有存疑", "status": "draft"})
conn.commit()
harness.check("只有 draft 时 archive_rate 为 None",
              observe.summary(conn, int(only_draft))["archive_rate"] is None,
              str(observe.summary(conn, int(only_draft))))
harness.check("只有 draft 时 archive_pct 为破折号",
              observe.summary(conn, int(only_draft))["archive_pct"] == "—",
              str(observe.summary(conn, int(only_draft))))

conn.close()
raise SystemExit(harness.finish("M1.5-T6 指标"))
