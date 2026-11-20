#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T5a：星座（主题）服务层——跨场同名合并、孤儿桶、重命名/合并/归档。

本轮只做服务层（T5a）。路由 `/cards` 默认入口、`/theme/{id}`、`/collections`、
`/api/themes/*`、两个模板与 `theme_view` 事件留到 T5b——涉及它们的断言在对应
位置以「T5b 待恢复」注释保留原文，不静默删除。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
harness.client(settings)  # 只为建库 + 种学科（create_app 跑迁移）；本轮不发任何 HTTP 请求

from app import db, store
from app.services import cards, digest, themes

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])


def _raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


def make_session(title, card_titles):
    sid = store.create_session(conn, mid, title=title)
    ids = []
    for name in card_titles:
        cid = store.insert_card(
            conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": name, "short_title": name[:6]}
        )
        ids.append(cid)
    conn.commit()
    return sid, ids

sync_fail_sid, [sync_fail_card] = make_session("同步失败隔离", ["收据仍可保存"])
harness.set_mock_response(
    settings,
    "digest",
    json.dumps({"themes": [{"name": "同步会失败", "takeaway": "", "card_ids": [sync_fail_card]}]}, ensure_ascii=False),
)
with patch("app.services.themes.sync_from_digest", side_effect=RuntimeError("injected sync failure")):
    isolated = digest.generate(conn, settings, sync_fail_sid)
harness.check("主题同步失败仍返回收据", isolated["items"] and isolated["items"][0]["name"] == "同步会失败", str(isolated))
harness.check("主题同步失败后收据已落库", digest.get(conn, sync_fail_sid) is not None)

print("① 两个会话，各出一个同名主题 → 合并成一个星座")
s1, [a1, a2] = make_session("第一场", ["中值定理甲", "中值定理乙"])
s2, [b1] = make_session("第二场", ["中值定理丙"])
harness.set_mock_response(
    settings,
    "digest",
    json.dumps({"themes": [{"name": "中值定理怎么选", "takeaway": "先问端点", "card_ids": [a1, a2]}]}, ensure_ascii=False),
)
digest.generate(conn, settings, s1)
harness.set_mock_response(
    settings,
    "digest",
    json.dumps({"themes": [{"name": "中值定理 怎么选", "takeaway": "先问端点", "card_ids": [b1]}]}, ensure_ascii=False),
)
digest.generate(conn, settings, s2)

listed = themes.list_themes(conn, mid)
by_name = {t["name"]: t for t in listed}
harness.check("只有一个「中值定理怎么选」", len([t for t in listed if "中值定理" in t["name"]]) == 1, str([t["name"] for t in listed]))
theme = by_name.get("中值定理怎么选")
harness.check("主题存在", theme is not None, str(list(by_name)))
harness.check("三张卡都归进来", theme and theme["card_count"] == 3, str(theme))
# 空守卫补充：card_count 是 list_themes 的 JOIN 计数，理论上可被「数了全学科卡」的
# 实现蒙对。直接看链接表，断言集合恰是两场收据给出的那三张。
link_ids = sorted(
    int(row["card_id"])
    for row in store.rows(conn, "SELECT card_id FROM card_theme_link WHERE theme_id = ?", (theme["id"] if theme else -1,))
)
harness.check("链接表恰是 {a1,a2,b1}（两场都同步了）", link_ids == sorted([a1, a2, b1]), str(link_ids))
# 同一场重复生成收据不能重复链接，也不能因先到项已存在而跳过整场主题。
relink_count = themes.sync_from_digest(
    conn,
    mid,
    [
        {"name": "中值定理怎么选", "takeaway": "先问端点", "card_ids": [a1]},
        {"name": "中值定理 怎么选", "takeaway": "先问端点", "card_ids": [a2]},
    ],
)
harness.check("重复 sync 是幂等的", relink_count == 0, str(relink_count))

print("② 归一化：空白/全角差异算同名")
# 先核过 app/textutil.py:20 norm_alias：NFKC + 小写 + _SPACES 去**所有**空白（含 U+3000）+ 去标点。
harness.check("全角空格差异归一", themes.norm_name("中值定理 怎么选") == themes.norm_name("中值定理怎么选"))
# 空守卫补充：brief 那条用的是 ASCII 空格，标签说的「全角」没被覆盖。
harness.check(
    "真·全角空格（U+3000）也归一",
    themes.norm_name("中值定理　怎么选") == themes.norm_name("中值定理怎么选"),
)
harness.check("大小写归一", themes.norm_name("ABC") == themes.norm_name("abc"))
harness.check("不同名不归一", themes.norm_name("中值定理") != themes.norm_name("辅助函数"))

print("③ 孤儿卡：没被任何主题收录的 active 卡")
orphan = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "没人要的卡"})
conn.commit()
orphans = themes.orphan_cards(conn, mid)
harness.check("孤儿桶含它", any(c["id"] == orphan for c in orphans), str([c["id"] for c in orphans]))
harness.check("已归组的卡不在孤儿桶", all(c["id"] != a1 for c in orphans), str([c["id"] for c in orphans]))

print("④ 默认入口的数据源（T5a 只验服务层；HTTP 断言留 T5b）")
feed = themes.list_themes(conn, mid)
harness.check("默认入口的数据源非空", len(feed) >= 1, str([t["name"] for t in feed]))
# 精确集合：数学学科此刻的 active 卡 = a1 a2 b1（已归组）+ orphan + sync_fail_card（未归组）。
harness.check(
    "孤儿桶恰好是两张没归组的卡",
    sorted(c["id"] for c in themes.orphan_cards(conn, mid)) == sorted([orphan, sync_fail_card]),
    str([c["id"] for c in themes.orphan_cards(conn, mid)]),
)
# T5b 待恢复（原文逐字保留）：
#   default_html = client.get("/cards?subject=math").text
#   check("默认页是主题视图", "星座" in default_html or "按主题" in default_html)
#   check("默认页不再平铺全部卡", default_html.count('class="card-item"') == 0)
#   check("默认页有「全部卡」入口", "status=active" in default_html)
#   alias_html = client.get("/collections?subject=math").text
#   flat_html = client.get("/cards?subject=math&status=active").text
#   check("显式 status 才是平铺", flat_html.count('class="card-item"') >= 1)

print("⑤ 空主题页：一张主题都没有也不崩")
empty_subject = store.ensure_subject(conn, "chem", "化学")
sid_empty = store.create_session(conn, empty_subject, title="空")
harness.check("空学科没有主题", themes.list_themes(conn, empty_subject) == [], str(themes.list_themes(conn, empty_subject)))
harness.check("空学科孤儿桶为空且不崩", themes.orphan_cards(conn, empty_subject) == [], str(themes.orphan_cards(conn, empty_subject)))
# 用另一个学科造一张已链接卡，后面验证 theme_cards 按 theme_id 精确过滤，而不是只验「有结果」。
foreign_card = store.insert_card(
    conn, {"subject_id": empty_subject, "card_type": "move", "title": "别的主题的卡"}
)
conn.commit()
themes.sync_from_digest(
    conn,
    empty_subject,
    [{"name": "化学独立主题", "takeaway": "", "kind": "basic", "card_ids": [foreign_card]}],
)
# T5b 待恢复（原文逐字保留）：
#   empty_html = client.get("/cards?subject=chem").text
#   check("空主题页 200", "还没有主题" in empty_html or "全部卡" in empty_html)

print("⑥ 单主题页")
theme_id = theme["id"]
shown = themes.theme_cards(conn, theme_id)
shown_ids = {c["id"] for c in shown}
harness.check("主题页列出卡", shown_ids == {a1, a2, b1}, str(sorted(shown_ids)))
harness.check("404 分支（不存在的主题一律 None / 空）",
              themes.theme_cards(conn, 999999) == []
              and themes.rename(conn, 999999, "随便") is None
              and themes.archive(conn, 999999) is None
              and themes.merge(conn, 999999, theme_id) is None,
              str(themes.theme_cards(conn, 999999)))
# T5b 待恢复（原文逐字保留）：
#   resp = client.get(f"/theme/{theme_id}")
#   check("主题页 200", resp.status_code == 200)
#   check("404 分支", client.get("/theme/999999").status_code == 404)

print("⑦ 归档的卡掉出主题页")
cards.archive_card(conn, settings, a1)
page_cards = themes.theme_cards(conn, theme_id)
harness.check("归档卡不在主题页", all(c["id"] != a1 for c in page_cards), str([c["id"] for c in page_cards]))
counts = {t["id"]: t["card_count"] for t in themes.list_themes(conn, mid)}
harness.check("计数跟着减", counts.get(theme_id) == 2, str(counts))

print("⑦b 星座侧只认 active（终审 I1）：draft 卡不进链接、不进主题页、不计卡数")
# 收据侧（digest.get）早已只认 active；星座侧曾认 active+draft → 撤回的卡在收据里消失、
# 星座页还挂着「收下这张卡」。两边口径必须一致。
draft_sid, [dk_active, dk_draft] = make_session("星座口径场", ["口径活卡", "口径草稿"])
conn.execute("UPDATE card SET status = 'draft' WHERE id = ?", (dk_draft,))
conn.commit()
draft_added = themes.sync_from_digest(
    conn, mid, [{"name": "口径主题", "takeaway": "只看 active", "card_ids": [dk_active, dk_draft]}]
)
harness.check("只链接 active 的 1 张", draft_added == 1, str(draft_added))
kj_theme = next(t for t in themes.list_themes(conn, mid) if t["name"] == "口径主题")
harness.check("主题卡数只数 active", kj_theme["card_count"] == 1, str(kj_theme["card_count"]))
harness.check(
    "theme_cards 不含 draft",
    {c["id"] for c in themes.theme_cards(conn, kj_theme["id"])} == {dk_active},
    str([c["id"] for c in themes.theme_cards(conn, kj_theme["id"])]),
)
# 整组都是 draft 时不该凭空建出一个 0 张的空主题（否则星座页仍有它）
all_draft_added = themes.sync_from_digest(
    conn, mid, [{"name": "全草稿主题", "takeaway": "", "card_ids": [dk_draft]}]
)
harness.check("全 draft 组不建主题也不链接", all_draft_added == 0 and all(
    t["name"] != "全草稿主题" for t in themes.list_themes(conn, mid)
), str([t["name"] for t in themes.list_themes(conn, mid)]))

# 撤回一条已经在组里的卡：主题页与计数都要把它掉出去
withdraw_sid, [wd_card] = make_session("撤回口径场", ["会被撤回的口径卡"])
conn.commit()
themes.sync_from_digest(conn, mid, [{"name": "撤回口径", "takeaway": "", "card_ids": [wd_card]}])
wd_theme = next(t for t in themes.list_themes(conn, mid) if t["name"] == "撤回口径")
harness.check("撤回前在主题页", any(c["id"] == wd_card for c in themes.theme_cards(conn, wd_theme["id"])))
withdrawn = cards.undo_accept(conn, settings, wd_card)
harness.check("撤回成功（status=draft）", withdrawn is not None and withdrawn.get("status") == "draft", str(withdrawn))
harness.check("撤回后不在主题页", all(c["id"] != wd_card for c in themes.theme_cards(conn, wd_theme["id"])))
harness.check(
    "撤回后卡数归零",
    {t["id"]: t["card_count"] for t in themes.list_themes(conn, mid)}.get(wd_theme["id"]) == 0,
    str({t["id"]: t["card_count"] for t in themes.list_themes(conn, mid)}.get(wd_theme["id"])),
)

print("⑧ 重命名与合并")
renamed = themes.rename(conn, theme_id, "端点能不能谈")
harness.check("重命名返回新名字", renamed is not None and renamed["name"] == "端点能不能谈", str(renamed))
harness.check("名字变了", any(t["name"] == "端点能不能谈" for t in themes.list_themes(conn, mid)))
other = themes.sync_from_digest(
    conn, mid, [{"name": "辅助函数", "takeaway": "", "kind": "basic", "card_ids": [orphan]}]
)
harness.check("sync 建了新链接", other == 1, str(other))
dst = next(t for t in themes.list_themes(conn, mid) if t["name"] == "辅助函数")
# 目标已有相同卡时再合并，INSERT OR IGNORE 必须消除碰撞，不得双计数或整体失败。
themes.sync_from_digest(
    conn, mid, [{"name": "端点能不能谈", "takeaway": "", "kind": "basic", "card_ids": [orphan]}]
)
merged = themes.merge(conn, dst["id"], theme_id)  # URL=源（辅助函数），into=目标（端点能不能谈）
harness.check("合并返回目标主题", merged is not None and int(merged["id"]) == theme_id, str(merged))
merged_cards = themes.theme_cards(conn, theme_id)
merged_ids = {c["id"] for c in merged_cards}
harness.check("合并后卡片都在", {a2, b1, orphan} <= merged_ids, str(sorted(merged_ids)))
harness.check("合并后目标主题卡集合无丢失", merged_ids == {a2, b1, orphan}, str(sorted(merged_ids)))
# 空守卫修正：原断言 `all(t["id"] != dst["id"] for t in themes.list_themes(conn, mid))` 恒真——
# list_themes 默认只返回 active，源主题一归档天然不在列表里。改用 include_archived=True。
archived_view = {t["id"]: t for t in themes.list_themes(conn, mid, include_archived=True)}
harness.check("源主题已归档", archived_view.get(dst["id"], {}).get("status") == "archived", str(archived_view.get(dst["id"])))
# 「挪」不是「拷贝」：源的链接必须清空，否则同一张卡会同时挂在两个主题下。
harness.check(
    "源的链接已清空",
    db.scalar(conn, "SELECT COUNT(*) FROM card_theme_link WHERE theme_id = ?", (dst["id"],), 0) == 0,
    str(db.scalar(conn, "SELECT COUNT(*) FROM card_theme_link WHERE theme_id = ?", (dst["id"],), 0)),
)
harness.check("同名再 sync 不会复活已归档主题", themes.sync_from_digest(
    conn, mid, [{"name": "辅助函数", "takeaway": "", "kind": "basic", "card_ids": [orphan]}]
) == 0)
# 不复活 = 也没有新的 active「辅助函数」冒出来（sync 的 upsert 分支若忽略 status 就会建新的）。
harness.check(
    "没有新的「辅助函数」主题",
    all(t["name"] != "辅助函数" for t in themes.list_themes(conn, mid)),
    str([t["name"] for t in themes.list_themes(conn, mid)]),
)

print("⑧b 归一化重名时优先复用 active 主题")
archived_seed_card = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "旧主题种子卡"}
)
conn.commit()
harness.check(
    "先创建旧主题",
    themes.sync_from_digest(conn, mid, [{"name": "优先复用测试", "takeaway": "", "card_ids": [archived_seed_card]}]) == 1,
)
old_theme = next(t for t in themes.list_themes(conn, mid) if t["name"] == "优先复用测试")
old_theme_archived = themes.archive(conn, old_theme["id"])
harness.check("旧主题先归档", old_theme_archived is not None and old_theme_archived["status"] == "archived")

active_seed_card = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "活动主题种子卡"}
)
conn.commit()
themes.sync_from_digest(conn, mid, [{"name": "活动主题初名", "takeaway": "", "card_ids": [active_seed_card]}])
active_theme = next(t for t in themes.list_themes(conn, mid) if t["name"] == "活动主题初名")
active_theme = themes.rename(conn, active_theme["id"], "优先 复用测试")
new_card = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "收据新卡"}
)
conn.commit()
# SELECT 没有 ORDER BY，结果顺序不是契约；强制 worst-case archived-first 来覆盖早停缺陷。
list_rows = themes.store.rows
same_name_candidates = [
    row
    for row in list_rows(conn, "SELECT * FROM card_theme WHERE subject_id = ?", (mid,))
    if themes.norm_name(row["name"]) == themes.norm_name("优先复用测试")
]
archived_first = sorted(same_name_candidates, key=lambda row: row["status"] != "archived")

def rows_archived_first(conn_arg, sql, params=()):
    if sql == "SELECT * FROM card_theme WHERE subject_id = ?" and tuple(params) == (mid,):
        return archived_first
    return list_rows(conn_arg, sql, params)

with patch("app.services.themes.store.rows", side_effect=rows_archived_first):
    linked = themes.sync_from_digest(
        conn, mid, [{"name": "优先复用测试", "takeaway": "", "card_ids": [new_card]}]
    )
harness.check(
    "测试确实以 archived 同名项先于 active 项运行",
    len(archived_first) == 2
    and archived_first[0]["status"] == "archived"
    and archived_first[1]["status"] == "active",
    str([(row["id"], row["status"]) for row in archived_first]),
)
harness.check("归一化重名命中后新增 1 条链接", linked == 1, str(linked))
harness.check(
    "链接落到 active 同名主题",
    any(c["id"] == new_card for c in themes.theme_cards(conn, active_theme["id"])),
    str([c["id"] for c in themes.theme_cards(conn, active_theme["id"])]),
)
harness.check(
    "较早的 archived 同名主题保持 archived 且不收新卡",
    db.one(conn, "SELECT status FROM card_theme WHERE id = ?", (old_theme["id"],))["status"] == "archived"
    and all(c["id"] != new_card for c in themes.theme_cards(conn, old_theme["id"])),
)

print("⑧c 只有 archived 同名主题时不复活、不新建")
archived_only_seed = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "仅归档主题种子卡"}
)
conn.commit()
themes.sync_from_digest(conn, mid, [{"name": "仅归档匹配", "takeaway": "", "card_ids": [archived_only_seed]}])
archived_only = next(t for t in themes.list_themes(conn, mid) if t["name"] == "仅归档匹配")
themes.archive(conn, archived_only["id"])
archived_only_new_card = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "不应链接的卡"}
)
conn.commit()
count_before_archived_sync = db.scalar(
    conn, "SELECT COUNT(*) FROM card_theme WHERE subject_id = ?", (mid,), 0
)
archived_only_added = themes.sync_from_digest(
    conn, mid, [{"name": "仅 归档匹配", "takeaway": "", "card_ids": [archived_only_new_card]}]
)
count_after_archived_sync = db.scalar(
    conn, "SELECT COUNT(*) FROM card_theme WHERE subject_id = ?", (mid,), 0
)
harness.check("只有 archived 同名命中时新增链接数为 0", archived_only_added == 0, str(archived_only_added))
harness.check(
    "只有 archived 同名命中时不复活也不创建重复主题",
    db.one(conn, "SELECT status FROM card_theme WHERE id = ?", (archived_only["id"],))["status"] == "archived"
    and count_after_archived_sync == count_before_archived_sync
    and all(c["id"] != archived_only_new_card for c in themes.theme_cards(conn, archived_only["id"])),
    f"theme_count={count_before_archived_sync}->{count_after_archived_sync}",
)

print("⑧d 重命名查归一同名（终审 I4）")
# 两个主题改成同名后，sync 只命中第一个，第二个变僵尸 → 必须在 rename 时就拦住。
seed_a = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "改名甲种子"})
seed_b = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "改名乙种子"})
conn.commit()
themes.sync_from_digest(conn, mid, [{"name": "改名甲", "takeaway": "", "card_ids": [seed_a]}])
themes.sync_from_digest(conn, mid, [{"name": "改名乙", "takeaway": "", "card_ids": [seed_b]}])
rename_a = next(t for t in themes.list_themes(conn, mid) if t["name"] == "改名甲")
rename_b = next(t for t in themes.list_themes(conn, mid) if t["name"] == "改名乙")
try:
    themes.rename(conn, rename_b["id"], "改名甲")
    harness.check("改成已有 active 同名 → ValueError", False, "没有抛 ValueError")
except ValueError as exc:
    harness.check("改成已有 active 同名 → ValueError", "同名" in str(exc) and "合并" in str(exc), str(exc))
harness.check(
    "撞名失败后名字没被改掉",
    store.one(conn, "SELECT name FROM card_theme WHERE id = ?", (rename_b["id"],))["name"] == "改名乙",
    str(store.one(conn, "SELECT name FROM card_theme WHERE id = ?", (rename_b["id"],))),
)
harness.check(
    "撞名判定按归一化（空白差异也算同名）",
    _raises(lambda: themes.rename(conn, rename_b["id"], "改名 甲")),
    "全角/空格差异没被当成同名",
)
harness.check(
    "改成自己原名 → 允许",
    themes.rename(conn, rename_a["id"], "改名甲") is not None,
    "改成自己原名被拒",
)
harness.check(
    "与已归档主题同名 → 允许（归档的不占名字）",
    themes.rename(conn, rename_b["id"], "辅助函数") is not None,
    "归档主题的旧名挡住了重命名",
)
# 清理：把两个改名主题归档，不给后面的「全学科计数」留下多余 active 主题
themes.archive(conn, rename_a["id"])
themes.archive(conn, next(t for t in themes.list_themes(conn, mid) if t["name"] == "辅助函数")["id"])

# 补齐 archive() 的有效路径覆盖（上面的 404 分支只覆盖不存在的主题）。
archive_links = themes.sync_from_digest(
    conn,
    mid,
    [{"name": "待手工归档", "takeaway": "", "kind": "basic", "card_ids": [orphan]}],
)
archive_theme = next(t for t in themes.list_themes(conn, mid) if t["name"] == "待手工归档")
archived = themes.archive(conn, archive_theme["id"])
archived_themes = {t["id"]: t for t in themes.list_themes(conn, mid, include_archived=True)}
harness.check("archive() 真实归档主题", archived is not None and archived["status"] == "archived", str(archived))
harness.check(
    "归档主题从默认列表消失但可包含归档查回",
    all(t["id"] != archive_theme["id"] for t in themes.list_themes(conn, mid))
    and archived_themes.get(archive_theme["id"], {}).get("status") == "archived",
    str(archived_themes.get(archive_theme["id"])),
)
harness.check("归档主题保留已有卡链接", archive_links == 1 and any(
    c["id"] == orphan for c in themes.theme_cards(conn, archive_theme["id"])
), str(themes.theme_cards(conn, archive_theme["id"])))

print("⑨ theme_view 事件（T5b 待恢复）")
# 事件由 `/theme/{id}` 路由写入，observe.summary 的 theme_views 键也是 T5b 的 Step 8。
# T5b 待恢复（原文逐字保留）：
#   harness.check("打开主题记 theme_view", observe.summary(conn, mid)["theme_views"] >= 1, ...)
# 本轮能验的前提：T1 已把 theme_view 写进 EVENT_KINDS（服务层不写事件，不重复验）。
from app.services import observe
harness.check("theme_view 是已知事件类型（T1 前提仍在）", "theme_view" in observe.EVENT_KINDS, str(observe.EVENT_KINDS))

conn.close()
raise SystemExit(harness.finish("M1.5-T5a 星座服务层"))
