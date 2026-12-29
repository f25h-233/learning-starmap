#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T7：文档与 spec 跟上——文档里的说法必须与代码一致。

每条断言都**限定段落**：只查目标行/目标节的内容。
「全文出现某个词」这种检查是恒真的（§6.6 原文早就含这些词），这里一律不用。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
SPEC = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-15-milestone-spec.md").read_text(encoding="utf-8")
SCHEMA = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-15-schema.md").read_text(encoding="utf-8")
# 文档 = README + docs/NOTES.md：2026-12-14 README 瘦身后细节搬去 NOTES，断言两条都认。
NOTES = (ROOT / "docs" / "NOTES.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8") + "\n" + NOTES
EXAMPLE = (ROOT / "config.example.toml").read_text(encoding="utf-8")
CARDS_PY = (ROOT / "app" / "services" / "cards.py").read_text(encoding="utf-8")
MAIN_PY = (ROOT / "app" / "main.py").read_text(encoding="utf-8")

import harness


def section(text: str, start: str, *stops: str) -> str:
    """从 start 起取一段，到第一个 stop 前为止；找不到 start 就返回空串。"""
    i = text.find(start)
    if i < 0:
        return ""
    end = len(text)
    for stop in stops:
        j = text.find(stop, i + len(start))
        if j >= 0:
            end = min(end, j)
    return text[i:end]


def first_line(text: str, prefix: str) -> str:
    for line in text.splitlines():
        if line.startswith(prefix):
            return line
    return ""


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


S3 = section(SPEC, "## §3 已冻结的技术决策", "\n## §4")
S4 = section(SPEC, "## §4 里程碑总览", "\n### 4.1")
S663 = section(SPEC, "### 6.6.3", "### 6.6.4")
S664 = section(SPEC, "### 6.6.4", "### 6.6.5")
S667 = section(SPEC, "### 6.6.7", "\n## §7")
S71 = section(SPEC, "## §7 M2 · 闸门", "### 7.2")
S12 = section(SPEC, "## §12 跨里程碑接口约定", "\n## §13")
SECTION_M15_LOG = section(S12, "**M1.5 变更记录", "\n---") or section(
    S12, "**M1.5 变更记录", "## §13"
)
S15 = section(SPEC, "## §15 变更记录")
SCARD = section(SCHEMA, "### `card`\n", "### `card_node`")
README_TAIL = section(README, "## 已知的坑 / 现状")
TASK_MODELS = section(EXAMPLE, "[task_models]", "\n[embed]")

print("① GC1 有聚类例外的脚注")
GC1 = first_line(SPEC, "| GC1 |")
harness.check("GC1 行取到", bool(GC1), "找不到 `| GC1 |` 表格行")
harness.check("GC1 行仍写「不上云」", "不上云" in GC1, GC1)
harness.check("GC1 行写了收据聚类的例外（M1.5-2）", "例外（M1.5-2）" in GC1 and "收据" in GC1, GC1)
harness.check("GC1 行写明只送短句柄/标题/信号、不送正文", "不送正文" in GC1, GC1)
harness.check("GC1 行承认本机没有可用的本地聚类模型", "没有任何可用的本地聚类模型" in GC1, GC1)

print("② GC9 已改写")
GC9 = first_line(SPEC, "| GC9 |")
harness.check("GC9 行取到", bool(GC9), "找不到 `| GC9 |` 表格行")
harness.check("GC9 行写的是自动收下", "自动收下" in GC9, GC9)
harness.check("GC9 行写 accepted_by='auto'", "accepted_by='auto'" in GC9, GC9)
harness.check("GC9 行写 24 小时内可撤回", "24 小时" in GC9, GC9)
harness.check("GC9 行不再写「人工确认才」", "人工确认才" not in GC9, GC9)
harness.check("旧措辞「卡默认 `draft`，人工确认才 `active`」全文消失", "卡默认 `draft`，人工确认才 `active`" not in SPEC)

print("③ §3 第 7 条已改写，且旧措辞消失")
P7 = first_line(S3, "7. **")
harness.check("§3 段取到第 7 条", bool(P7) and "抽卡" in P7, P7)
harness.check("第 7 条写「自动收下」", "自动收下" in P7, P7)
harness.check("第 7 条写「24 小时撤销」", "24 小时" in P7, P7)
harness.check("第 7 条写一键确认退化为「放回卡库」", "放回卡库" in P7, P7)
harness.check("旧措辞「抽卡默认走自动 + 一键确认」全文消失", "抽卡默认走自动 + 一键确认" not in SPEC)
harness.check("§3 段里不再有「待拍板」", "待拍板" not in S3, S3[-400:])
harness.check("「2026-11-18 待拍板」引用块已删", "> **2026-11-18 待拍板**" not in SPEC)

print("④ §4 状态表 M1.5 已更新")
M15 = first_line(S4, "| **M1.5** |")
M15_CELLS = cells(M15) if M15 else []
harness.check("M1.5 行取到且是 8 列", len(M15_CELLS) == 8, f"{len(M15_CELLS)} 列：{M15}")
if len(M15_CELLS) == 8:
    harness.check("任务列写「5 + 6 已做」", "5 + 6 已做" in M15_CELLS[3], M15_CELLS[3])
    harness.check("任务列不再写「5 已做 + 7 待做」", "5 已做 + 7 待做" not in M15_CELLS[3], M15_CELLS[3])
    harness.check("工程证据列列了 m15_01…07", "m15_01" in M15_CELLS[5], M15_CELLS[5])
    harness.check("状态列写「1–6 已实现」", "1–6 已实现" in M15_CELLS[7], M15_CELLS[7])
    harness.check("状态列写 M1.5-7 未做", "M1.5-7" in M15_CELLS[7] and "未做" in M15_CELLS[7], M15_CELLS[7])

print("⑤ §12 契约表补了新端点")
for token in (
    "/api/cards/undo-accepted",
    "/api/sessions/{session_id}/digest",
    "/api/config/card_mode",
    "card_theme",
    "session_digest",
    "store.insert_card",
):
    harness.check(f"§12 提到 {token}", token in S12, "§12 段里没有")
harness.check(
    "§12 有 GET digest 行（实现同时注册了 GET）",
    "| `GET /api/sessions/{session_id}/digest` |" in S12,
    "只补了 POST，缺 GET",
)
harness.check(
    "§12 有 POST digest 行",
    "| `POST /api/sessions/{session_id}/digest` |" in S12,
    "缺 POST digest 行",
)
# 终审 M-a：`{id}` 是简写，与真实路由 /api/cards/{card_id}/… 对不上，下游 Copier 时会
# 照抄错的参数名。§12 段里不许再出现裸 `{id}`。
harness.check("§12 不再有 {id} 简写", "{id}" not in S12, "§12 里仍有 /{id}/")
this_mile = ""
for name in ("POST /api/themes/{theme_id}/rename", "POST /api/themes/{theme_id}/merge", "POST /api/themes/{theme_id}/archive"):
    # 用「表格行」而不是「子串」判定：光有 `/api/themes/` 这一个词不算数
    line = first_line(S12, f"| `{name}` |")
    harness.check(f"§12 有 `{name}` 行", bool(line), "§12 里没有这条 API")
    this_mile += line
harness.check(
    "三条主题 API 都归 M1.5", all("| M1.5 |" in first_line(S12, f"| `{n}` |") for n in
                                    ("POST /api/themes/{theme_id}/rename", "POST /api/themes/{theme_id}/merge", "POST /api/themes/{theme_id}/archive")),
    this_mile,
)
harness.check(
    "§12 变更记录写了 insert_card 默认值变更（draft → active）",
    "insert_card" in SECTION_M15_LOG and "active" in SECTION_M15_LOG,
    SECTION_M15_LOG[-300:],
)

print("⑥ §6.6.3 只给真正做到的项打勾")
for n in range(1, 7):
    harness.check(f"编号列已打勾：M1.5-{n}", f"✅ M1.5-{n} " in S663, "§6.6.3 里没有 `✅ M1.5-%d `" % n)
harness.check("M1.5-7 没有打勾", "✅ M1.5-7" not in S663, "M1.5-7 未实现，不该有 ✅")
ROW1 = first_line(S663, "| ✅ M1.5-1 |")
harness.check("M1.5-1 写「已拍板」", "已拍板" in ROW1 and "需用户拍板" not in ROW1, ROW1)
ROW5 = first_line(S663, "| ✅ M1.5-5 |")
harness.check("M1.5-5 明说 leech 降级未做", "leech" in ROW5 and "未做" in ROW5, ROW5)
ROW6 = first_line(S663, "| ✅ M1.5-6 |")
harness.check("M1.5-6 写「归档率」而不是「删除率」", "归档率" in ROW6 and "删除率" not in ROW6, ROW6)
# M1.6-T11 改口径：gate_uses 已从 gate_log 真查，「占位」这个词不再是事实。
harness.check("M1.5-6 行说明 gate_uses 已接线（不再是硬编码）",
              "gate_uses" in ROW6 and ("接线" in ROW6 or "真查" in ROW6), ROW6)
harness.check("M1.5-6 明说测验正确率归 M3", "相关测验正确率（M3）" in ROW6, ROW6)
M157 = first_line(S663, "| M1.5-7 |")
harness.check("M1.5-7 行仍写「不是默认」", "不是默认" in M157, M157)
harness.check("表下有实现记录", "2026-11-18 实现记录" in S663, "§6.6.3 末尾缺实现记录")
harness.check("实现记录写 M1.5-7 未实现", "M1.5-7（可选每日三张）未实现" in S663)
harness.check("实现记录写 leech 式降级未实现", "leech 式降级未实现" in S663)

print("⑦「待拍板」不再残留")
D0 = first_line(S664, "| D0 |")
harness.check("§6.6.4 D0 写已拍板", "已拍板" in D0 and "待用户拍板" not in D0, D0)
harness.check("§7.1 不再写「若未拍板」", "若未拍板" not in S71, S71[-300:])
harness.check("§7.1 写 M1.5-1 已拍板", "已拍板" in S71, S71[-300:])
harness.check("全文不再有「待拍板」", "待拍板" not in SPEC)
harness.check("全文不再有「未拍板」", "未拍板" not in SPEC)

print("⑧ §6.6.7 四条硬结论")
harness.check("§6.6.7 节存在", "实现后的四条硬结论" in S667, "找不到 §6.6.7")
for n in range(1, 5):
    harness.check(f"§6.6.7 有第 {n} 条", f"{n}. **" in S667, f"缺 `{n}. **`")
harness.check("第 1 条讲撤销窗口按 accepted_at 算", "accepted_at" in S667, "")
harness.check("第 2 条讲「按场」不是「按日」", "按场" in S667, "")
harness.check("第 3 条讲 404 死链", "404" in S667, "")
harness.check("第 4 条讲不做语义相似度合并", "不做语义相似度合并" in S667, "")

print("⑨ §15 变更记录")
harness.check("§15 有 v1.3 行", "| 2026-11-18 | v1.3：" in S15, "§15 缺 v1.3")
harness.check("v1.3 行提到 §6.6.7", "§6.6.7" in S15, "")

print("⑩ schema 文档补了新表新列")
harness.check("card 表提到 accepted_by", "accepted_by" in SCARD, "card 段里没有 accepted_by")
harness.check("card 表提到 accepted_at", "accepted_at" in SCARD, "card 段里没有 accepted_at")
harness.check("schema 写明撤销窗口按 accepted_at 算", "撤销窗口按它算（不是 created_at）" in SCHEMA, "")
harness.check("schema 有 session_digest 小节", "### session_digest（0007）" in SCHEMA, "")
harness.check("schema 有 card_theme 小节", "### card_theme（0007）" in SCHEMA, "")
harness.check("schema 有 card_theme_link 小节", "### card_theme_link（0007）" in SCHEMA, "")
harness.check("ui_event kind 含 digest_view", "digest_view" in SCHEMA, "")
harness.check("ui_event kind 含 theme_view", "theme_view" in SCHEMA, "")
harness.check("schema 不再写「status 默认 draft」", "`status` 默认 `draft`" not in SCHEMA, "")
harness.check("schema 不再有「待拍板」", "待拍板" not in SCHEMA, "")

print("⑪ README 讲清卡片消费")
harness.check("README 流程图写自动收下", "自动收下（24 小时内可撤回）" in README, "")
harness.check("README 不再说「你点「记下」才转正」", "你点「记下」才转正" not in README, "")
harness.check("README 现状节提到自动收下", "自动收下" in README_TAIL, "现状节里没有")
harness.check("README 现状节提到 24 小时撤回", "24 小时内能在聊天右栏「刚收下」里撤回" in README_TAIL, "")
harness.check("README 现状节提到星座/主题视图", "星座" in README_TAIL or "主题视图" in README_TAIL, README_TAIL[:300])
harness.check("README 现状节提到归档可放回", "归档" in README_TAIL and "已归档" in README_TAIL, "")
harness.check("README 草稿过期按「建了…天」说", "建了 14 天还没处理的 draft" in README_TAIL, "")

print("⑫ config.example 有 digest 任务")
harness.check("config.example 的 [task_models] 列了 digest", "digest" in TASK_MODELS, "[task_models] 段里没有 digest")
DIGEST_LINE = first_line(TASK_MODELS, "digest")
harness.check("digest 行给了模型", "deepseek:deepseek-chat" in DIGEST_LINE, DIGEST_LINE)

print("⑬ 文档里的数字与端点与代码一致")
harness.check("代码里撤回窗口 = 24 小时", "ACCEPT_WINDOW_HOURS = 24" in CARDS_PY, "")
harness.check("代码里 draft 过期 = 14 天", "DRAFT_EXPIRE_DAYS = 14" in CARDS_PY, "")
harness.check("代码里休眠 = 30 天", "DORMANT_DAYS = 30" in CARDS_PY, "")
harness.check("README 的 30 天与 DORMANT_DAYS 对上", "30 天没被打开过" in README_TAIL, "")
for route in (
    "/api/cards/{card_id}/undo",
    "/api/cards/{card_id}/archive",
    "/api/cards/{card_id}/restore",
    "/api/cards/undo-accepted",
    "/api/sessions/{session_id}/digest",
    "/api/config/card_mode",
):
    harness.check(
        f"代码里注册了 {route}",
        f'"{route}"' in MAIN_PY,
        "app/main.py 里找不到这个路由",
    )

raise SystemExit(harness.finish("M1.5-T7 文档"))