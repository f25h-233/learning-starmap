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

print("④b 重命名撞已有 active 同名 → 400（终审 I4）")
# 服务层 ValueError 已被端点转 400；这里验「撞名」这条新 ValueError 也走同一条路，
# 而不是被 500 吞掉或被静默改道。
rename_clash_card = make_card(math_id, "撞名测试卡")
clash_theme_id = make_theme(math_id, "撞名对手", [rename_clash_card])
conn.commit()
clash_resp = client.post(f"/api/themes/{clash_theme_id}/rename", json={"name": "积分变量替换"})
harness.check("撞已有 active 同名 → 400", clash_resp.status_code == 400, clash_resp.text[:300])
harness.check("400 文案指向合并", "同名" in clash_resp.text and "合并" in clash_resp.text, clash_resp.text[:300])
harness.check(
    "撞名后库里名字没变",
    store.one(conn, "SELECT name FROM card_theme WHERE id = ?", (clash_theme_id,))["name"] == "撞名对手",
    str(store.one(conn, "SELECT name FROM card_theme WHERE id = ?", (clash_theme_id,))),
)
harness.check(
    "改成自己当前名字 → 200（不算撞名）",
    client.post(f"/api/themes/{math_theme_id}/rename", json={"name": "积分变量替换"}).status_code == 200,
)
# 归一化差异也算同名：空白/全角不同不得绕过查重
harness.check(
    "空白差异的撞名 → 400",
    client.post(f"/api/themes/{clash_theme_id}/rename", json={"name": "积分 变量替换"}).status_code == 400,
)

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

print("⑥ 收据页「基础补给」折叠（终审 I2）")
# spec §6.6.3 M1.5-4 / §6.6.6 出口 6：强信号进主收据，基础步骤进「基础补给」折叠。
# 此前只是给 basic 组换了个 chip，折叠根本没实现。这里用 1 个难点组 + 2 个基础组验证：
# 基础组必须在 <details class="basic-supply"> 里，难点组必须在它外面（主收据保持展开）。
import json as _json

from app.services import digest as digest_svc

fold_sid = store.create_session(conn, math_id, title="折叠验收")
strong_ids, weak_ids = [], []
for title, signal in (
    ("折叠强卡一", "error_corrected"),
    ("折叠弱卡一", None),
    ("折叠弱卡二", None),
):
    cid = make_card(math_id, title, session_id=fold_sid)
    if signal:
        conn.execute("UPDATE card SET signal = ? WHERE id = ?", (signal, cid))
        strong_ids.append(cid)
    else:
        weak_ids.append(cid)
conn.commit()
harness.set_mock_response(
    settings,
    "digest",
    _json.dumps(
        {
            "themes": [
                {"name": "折叠难点组", "takeaway": "强信号", "card_ids": [strong_ids[0]]},
                {"name": "折叠基础组甲", "takeaway": "基础", "card_ids": [weak_ids[0]]},
                {"name": "折叠基础组乙", "takeaway": "基础", "card_ids": [weak_ids[1]]},
            ]
        },
        ensure_ascii=False,
    ),
)
digest_resp = client.post(f"/api/sessions/{fold_sid}/digest")
harness.check("折叠验收收据生成", digest_resp.status_code == 200, digest_resp.text[:300])
fold_page = client.get(f"/session/{fold_sid}/digest").text
harness.check("收据页出现「基础补给」", "基础补给" in fold_page, fold_page[:500])
harness.check(
    "折叠摘要写清组数与张数",
    "基础补给（2 组 / 2 张）" in fold_page,
    fold_page[max(0, fold_page.find("基础补给") - 60):][:200],
)
BASIC_OPEN = '<details class="basic-supply">'
harness.check("有 details.basic-supply 块", BASIC_OPEN in fold_page, fold_page[:800])
if BASIC_OPEN in fold_page:
    before, inside = fold_page.split(BASIC_OPEN, 1)
    harness.check("基础组甲在折叠内", "折叠基础组甲" in inside, inside[:400])
    harness.check("基础组乙在折叠内", "折叠基础组乙" in inside, inside[:400])
    harness.check("难点组不在折叠内", "折叠难点组" not in inside, inside[:400])
    harness.check("难点组在折叠外（主收据保持展开）", "折叠难点组" in before, before[-600:])
    harness.check(
        "主收据是展开的 article（不是 details）",
        before.rstrip().endswith("</article>"),
        before[-300:],
    )
harness.check("基础组的 chip 仍标「基础」", "基础</span>" in fold_page, "")
# 不允许「折叠一份 + 外面又摊一份」：每个基础组名在收据页只许出现一次。
harness.check("基础组甲只出现一次（没有在折叠外重复渲染）", fold_page.count("折叠基础组甲") == 1, str(fold_page.count("折叠基础组甲")))
chat_fold = client.get(f"/chat?subject=math&session_id={fold_sid}").text
harness.check("聊天右栏也折叠基础组", "基础补给" in chat_fold and BASIC_OPEN in chat_fold, chat_fold[:800])
if BASIC_OPEN in chat_fold:
    before_chat, inside_chat = chat_fold.split(BASIC_OPEN, 1)
    harness.check("右栏基础组在折叠内", "折叠基础组甲" in inside_chat, inside_chat[:400])
    harness.check("右栏难点组在折叠外", "折叠难点组" in before_chat, before_chat[-500:])
    # 反方向：主循环若遍历整个 digest_preview，基础组会在折叠外再出现一次
    harness.check(
        "右栏基础组只出现一次（主循环没摊开 basic）",
        before_chat.count("折叠基础组甲") == 0 and chat_fold.count("折叠基础组甲") == 1,
        f"折叠外 {before_chat.count('折叠基础组甲')} 次 / 全文 {chat_fold.count('折叠基础组甲')} 次",
    )

print("⑦ 新模板类都有样式（终审 I3）")
import re

css = (root / "static" / "app.css").read_text(encoding="utf-8")
css_no_comments = re.sub(r"/\*[^*]*\*+([^/*][^*]*\*+)*/", " ", css)


def css_rule(selector: str) -> str:
    """取 `selector { … }` 的块内容；没有这条规则返回空串。

    先剥掉注释：注释黏在选择器前面时，`([^{}]+)` 会把注释当成选择器的一部分。
    """
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css_no_comments):
        heads = [h.strip() for h in match.group(1).split(",")]
        if selector in heads:
            return match.group(2)
    return ""


for name in (
    "digest-item",
    "digest-line",
    "digest-name",
    "digest-takeaway",
    "theme-list",
    "theme-row",
    "theme-cards",
    "orphan-section",
    "basic-supply",
    "session-digest",
):
    harness.check(f".{name} 有样式", bool(css_rule(f".{name}")), "static/app.css 里没有这条规则")
harness.check("digest-line 用 flex 排版", "display: flex" in css_rule(".digest-line"), css_rule(".digest-line")[:200])
harness.check("digest-name 加粗", "font-weight: 600" in css_rule(".digest-name"), css_rule(".digest-name")[:200])
harness.check(
    "digest-takeaway 是次要色",
    "var(--muted)" in css_rule(".digest-takeaway"),
    css_rule(".digest-takeaway")[:200],
)
harness.check(
    "长文本不溢出（有省略号/裁剪）",
    "text-overflow: ellipsis" in css_rule(".digest-line .digest-takeaway")
    or "text-overflow: ellipsis" in css_rule(".digest-takeaway")
    or "-webkit-line-clamp" in css_rule(".digest-takeaway"),
    css_rule(".digest-line .digest-takeaway")[:200] + " | " + css_rule(".digest-takeaway")[:200],
)
harness.check(
    "digest-line 里 takeaway 能收缩（min-width: 0）",
    "min-width: 0" in css_rule(".digest-line .digest-takeaway") or "min-width: 0" in css_rule(".digest-line"),
    css_rule(".digest-line")[:200],
)
harness.check("theme-row 有分隔线", "border-bottom" in css_rule(".theme-row"), css_rule(".theme-row")[:200])
harness.check("theme-row 有 hover", bool(css_rule(".theme-row:hover)") or css_rule(".theme-row:hover")), "没有 .theme-row:hover")
harness.check(
    "theme-cards 用网格或堆叠",
    "display: grid" in css_rule(".theme-cards") or "display: flex" in css_rule(".theme-cards"),
    css_rule(".theme-cards")[:200],
)
harness.check("主题卡在网格里不额外留底边距", "margin-bottom: 0" in css_rule(".theme-cards .card-item"), css_rule(".theme-cards .card-item")[:200])
harness.check("basic-supply 的 summary 可点", "cursor: pointer" in css_rule(".basic-supply summary"), css_rule(".basic-supply summary")[:200])
harness.check(
    "basic-supply 有收起箭头",
    "▸" in css_rule(".basic-supply summary::before") and "▾" in css_rule(".basic-supply[open] summary::before"),
    "",
)
harness.check("orphan-section 与主题列表分开", "border-top" in css_rule(".orphan-section"), css_rule(".orphan-section")[:200])
# 空守卫：模板里用到的字面类名不能漏样式。Jinja 表达式先剥掉（否则会把 `item.kind`
# 这类表达式碎片当成类名），只查静态写死的那些。判定用「这个类名在样式表里作为
# 某个选择器的一部分出现过」——`.chip.ghost` 也算 `.ghost` 有样式。
for tpl in ("session_digest.html", "themes.html", "theme.html", "chat.html"):
    text = (root / "templates" / tpl).read_text(encoding="utf-8")
    text = re.sub(r"{{[^}]*}}", " ", text)
    text = re.sub(r"{%[^%]*%}", " ", text)
    for cls in re.findall(r'class="([^"]*)"', text):
        for token in cls.split():
            styled = re.search(r"\." + re.escape(token) + r"(?![-A-Za-z0-9_])", css) is not None
            harness.check(f"{tpl} 的 .{token} 有样式", styled, "模板里用到了但没有规则")
# 条件类名（模板表达式里挑出来的那两个）单独验：digest-item 的 main/basic 变体
harness.check("digest-item.main 有强调样式", "border-left" in css_rule(".digest-item.main"), css_rule(".digest-item.main")[:200])
harness.check("digest-item.basic 有弱化样式", bool(css_rule(".digest-item.basic")), "没有 .digest-item.basic")

conn.close()
raise SystemExit(harness.finish("M1.5-T5b 星座路由与 UI"))
