#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T5b: constellation routes, SSR pages, and theme APIs."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import observe, themes

conn = db.connect(settings.db_path)
math_id = int(store.get_subject(conn, "math")["id"])
python_id = int(store.get_subject(conn, "python")["id"])
chem_id = int(store.ensure_subject(conn, "chem", "化学"))


def make_card(subject_id: int, title: str, **values) -> int:
    return store.insert_card(
        conn,
        {"subject_id": subject_id, "card_type": "move", "title": title, **values},
    )


def make_theme(subject_id: int, name: str, card_ids: list[int]) -> int:
    themes.sync_from_digest(
        conn,
        subject_id,
        [{"name": name, "takeaway": f"{name} 的触发简述", "card_ids": card_ids}],
    )
    row = store.one(
        conn,
        "SELECT id FROM card_theme WHERE subject_id = ? AND name = ? AND status = 'active'",
        (subject_id, name),
    )
    return int(row["id"])


math_card = make_card(math_id, "积分换元主卡", short_title="换元", trigger_text="看到复合函数")
math_card2 = make_card(math_id, "积分换元配套卡", trigger_text="检查导数关系")
other_math_card = make_card(math_id, "导数边界卡", trigger_text="端点需要验证")
make_card(math_id, "暂未归组卡", trigger_text="孤儿触发说明")
make_card(math_id, "唯一搜索标记QZX", trigger_text="搜索触发")
dormant_id = make_card(math_id, "休眠旧卡")
conn.execute("UPDATE card SET created_at = ? WHERE id = ?", (db.utcnow_offset(-24 * 60), dormant_id))
math_theme_id = make_theme(math_id, "积分换元", [math_card, math_card2])
other_theme_id = make_theme(math_id, "导数边界", [other_math_card])

python_card = make_card(python_id, "Python 列表推导卡", trigger_text="筛选并映射元素")
python_theme_id = make_theme(python_id, "列表推导", [python_card])
conn.commit()

print("① 默认入口与旧平铺查询并存")
default_resp = client.get("/cards?subject=math")
default_html = default_resp.text
harness.check("默认卡库响应 200", default_resp.status_code == 200, str(default_resp.status_code))
harness.check("默认页是学科星座主题页", "高等数学 · 星座" in default_html, default_html[:500])
harness.check("默认页列出主题", "积分换元" in default_html and "导数边界" in default_html, default_html[:700])
harness.check("默认页没有平铺卡片", 'class="card-item"' not in default_html)
harness.check("默认页包含孤儿卡桶", "暂未归组卡" in default_html and "孤儿卡" in default_html, default_html[:700])
harness.check("全部卡入口带 active 状态", "/cards?subject=math&amp;status=active" in default_html, default_html[:700])

alias_resp = client.get("/collections?subject=math")
for content in ("高等数学 · 星座", "积分换元", "导数边界", "暂未归组卡", "/cards?subject=math&amp;status=active"):
    harness.check(f"/collections 包含主题页内容: {content}", content in alias_resp.text, alias_resp.text[:700])
harness.check("/collections 不显示平铺卡片", 'class="card-item"' not in alias_resp.text)

flat_resp = client.get("/cards?subject=math&status=active")
flat_html = flat_resp.text
harness.check("显式 active 仍进入平铺列表", flat_resp.status_code == 200 and 'class="card-item"' in flat_html)
harness.check("平铺页保留卡库搜索控件", 'name="q"' in flat_html and "唯一搜索标记QZX" in flat_html)
harness.check("平铺页提供回星座链接并保留学科", 'href="/cards?subject=math"' in flat_html and "回星座" in flat_html)

search_resp = client.get("/cards?subject=math&q=唯一搜索标记QZX")
harness.check("q 查询仍走平铺搜索路径", 'class="card-item"' in search_resp.text and "唯一搜索标记QZX" in search_resp.text)
dormant_resp = client.get("/cards?subject=math&view=dormant")
harness.check("view=dormant 仍走休眠平铺路径", "休眠旧卡" in dormant_resp.text and "睡着的卡" in dormant_resp.text)

print("② 空学科主题页空态")
empty_resp = client.get("/cards?subject=chem")
empty_html = empty_resp.text
harness.check("空主题页响应 200", empty_resp.status_code == 200, str(empty_resp.status_code))
harness.check("空主题页有明确空态文案", "还没有主题" in empty_html, empty_html[:500])
harness.check("空主题页仍有全部卡入口", "/cards?subject=chem&amp;status=active" in empty_html, empty_html[:500])
harness.check("空主题页没有平铺卡片", 'class="card-item"' not in empty_html)

print("③ 主题详情、404 与主题浏览事件")
theme_resp = client.get(f"/theme/{math_theme_id}")
theme_html = theme_resp.text
harness.check("主题详情响应 200", theme_resp.status_code == 200, str(theme_resp.status_code))
harness.check("主题详情显示主题名", "积分换元" in theme_html, theme_html[:500])
harness.check("主题详情只展示关联卡", "积分换元主卡" in theme_html and "积分换元配套卡" in theme_html and "导数边界卡" not in theme_html, theme_html[:900])
harness.check("主题卡是完整可点击链接", f'href="/card/{math_card}"' in theme_html and f'href="/card/{math_card2}"' in theme_html)
harness.check("主题卡显示触发简述", "看到复合函数" in theme_html and "检查导数关系" in theme_html)
harness.check("回星座链接保留当前 subject", 'href="/cards?subject=math"' in theme_html, theme_html[:700])
harness.check("主题页提供学科切换", 'action="/cards"' in theme_html and 'value="python"' in theme_html)

missing_resp = client.get("/theme/999999")
harness.check("不存在的主题详情真实请求返回 404", missing_resp.status_code == 404, str(missing_resp.status_code))

before_summary = observe.summary(conn, math_id)
before_other = observe.summary(conn, python_id)
before_events = {
    row["kind"]: int(row["n"])
    for row in store.rows(
        conn,
        "SELECT kind, COUNT(*) AS n FROM ui_event WHERE subject_id = ? GROUP BY kind",
        (math_id,),
    )
}
client.get(f"/theme/{other_theme_id}")
after_summary = observe.summary(conn, math_id)
after_other = observe.summary(conn, python_id)
after_events = {
    row["kind"]: int(row["n"])
    for row in store.rows(
        conn,
        "SELECT kind, COUNT(*) AS n FROM ui_event WHERE subject_id = ? GROUP BY kind",
        (math_id,),
    )
}
all_kinds = set(before_events) | set(after_events)
harness.check(
    "打开主题后 theme_views 精确增加 1",
    after_summary.get("theme_views", 0) - before_summary.get("theme_views", 0) == 1,
    str((before_summary, after_summary)),
)
harness.check(
    "主题浏览不影响其它事件计数",
    all(after_events.get(kind, 0) - before_events.get(kind, 0) == (1 if kind == "theme_view" else 0) for kind in all_kinds),
    str((before_events, after_events)),
)
harness.check("主题浏览不改变另一学科计数", after_other == before_other, str((before_other, after_other)))

print("④ 主题管理 API")
rename_resp = client.post(f"/api/themes/{math_theme_id}/rename", json={"name": "积分变量替换"})
harness.check("重命名 API 成功", rename_resp.status_code == 200 and rename_resp.json()["theme"]["name"] == "积分变量替换", rename_resp.text[:300])
harness.check(
    "重命名结果可从数据库读回",
    store.one(conn, "SELECT name FROM card_theme WHERE id = ?", (math_theme_id,))["name"] == "积分变量替换",
)
harness.check("空名称重命名返回 400", client.post(f"/api/themes/{math_theme_id}/rename", json={"name": "  "}).status_code == 400)
harness.check("不存在的主题重命名返回 404", client.post("/api/themes/999999/rename", json={"name": "无效"}).status_code == 404)

merge_src_card = make_card(math_id, "合并源卡")
merge_dst_card = make_card(math_id, "合并目标卡")
merge_src_id = make_theme(math_id, "合并源主题", [merge_src_card])
merge_dst_id = make_theme(math_id, "合并目标主题", [merge_dst_card])
conn.commit()
merge_resp = client.post(f"/api/themes/{merge_src_id}/merge", json={"into": merge_dst_id})
harness.check("主题合并 API 成功", merge_resp.status_code == 200 and int(merge_resp.json()["theme"]["id"]) == merge_dst_id, merge_resp.text[:300])
harness.check(
    "合并后源卡转入目标且源已归档并清空链接",
    {int(c["id"]) for c in themes.theme_cards(conn, merge_dst_id)} == {merge_src_card, merge_dst_card}
    and store.one(conn, "SELECT status FROM card_theme WHERE id = ?", (merge_src_id,))["status"] == "archived"
    and db.scalar(conn, "SELECT COUNT(*) FROM card_theme_link WHERE theme_id = ?", (merge_src_id,), 0) == 0,
)
harness.check("自合并返回 400", client.post(f"/api/themes/{merge_dst_id}/merge", json={"into": merge_dst_id}).status_code == 400)
harness.check("跨学科合并返回 400", client.post(f"/api/themes/{merge_src_id}/merge", json={"into": python_theme_id}).status_code == 400)
harness.check("目标主题不存在时合并返回 404", client.post(f"/api/themes/{merge_src_id}/merge", json={"into": 999999}).status_code == 404)
harness.check("源主题不存在时合并返回 404", client.post("/api/themes/999999/merge", json={"into": merge_dst_id}).status_code == 404)

archive_card = make_card(math_id, "归档主题测试卡")
archive_theme_id = make_theme(math_id, "待归档主题", [archive_card])
conn.commit()
archive_resp = client.post(f"/api/themes/{archive_theme_id}/archive")
harness.check("主题归档 API 成功", archive_resp.status_code == 200 and archive_resp.json()["theme"]["status"] == "archived", archive_resp.text[:300])
harness.check("归档主题不在默认列表", all(int(t["id"]) != archive_theme_id for t in themes.list_themes(conn, math_id)))
harness.check(
    "include_archived 仍可查到归档主题",
    any(int(t["id"]) == archive_theme_id and t["status"] == "archived" for t in themes.list_themes(conn, math_id, include_archived=True)),
)
harness.check("不存在的主题归档返回 404", client.post("/api/themes/999999/archive").status_code == 404)

print("⑤ 重命名前端挂接")
root = Path(__file__).resolve().parent.parent
theme_template_path = root / "templates" / "theme.html"
theme_template = theme_template_path.read_text(encoding="utf-8") if theme_template_path.is_file() else ""
app_js = (root / "static" / "app.js").read_text(encoding="utf-8")
harness.check("主题模板文件存在", bool(theme_template), str(theme_template_path))
harness.check("主题模板按钮触发 renameTheme(id)", 'onclick="renameTheme({{ theme.id }})"' in theme_template)
harness.check(
    "renameTheme 使用 JSON rename API",
    "async function renameTheme(themeId)" in app_js
    and "'/api/themes/' + themeId + '/rename'" in app_js
    and "{ name }" in app_js,
)

conn.close()
raise SystemExit(harness.finish("M1.5-T5b 星座路由与 UI"))
