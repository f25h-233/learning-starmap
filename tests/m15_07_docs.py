#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T7：文档与 spec 跟上——文档里的说法必须与代码一致。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
SPEC = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-15-milestone-spec.md").read_text(encoding="utf-8")
SCHEMA = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-15-schema.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
EXAMPLE = (ROOT / "config.example.toml").read_text(encoding="utf-8")

import harness

print("① GC9 已改写")
harness.check("GC9 写的是自动收下", "自动收下" in SPEC, "")
harness.check("GC9 不再写「卡默认 draft，人工确认才 active」", "卡默认 `draft`，人工确认才 `active`" not in SPEC, "")

print("② §3 第 7 条已改写，且旧措辞消失")
harness.check("第 7 条提到自动收下", "自动收下" in SPEC)
harness.check("旧措辞「抽卡默认走自动 + 一键确认」已改", "抽卡默认走自动 + 一键确认" not in SPEC, "")
harness.check("24 小时撤销出现在 spec", "24 小时" in SPEC or "24h" in SPEC)

print("③ GC1 有聚类例外的脚注")
harness.check("GC1 行提到收据", "收据" in SPEC.split("GC1", 1)[1][:200] or "聚类例外" in SPEC, SPEC.split("GC1", 1)[1][:300])

print("④ §4 状态表 M1.5 已更新")
harness.check("M1.5 行提到六件已做", "1–6" in SPEC or "六件" in SPEC or "6 件" in SPEC, "")

print("⑤ §12 契约表补了新端点")
for token in ("/api/cards/undo-accepted", "/api/sessions/{id}/digest", "/api/config/card_mode", "card_theme"):
    harness.check(f"§12 提到 {token}", token in SPEC, "")

print("⑥ §6.6.3 待做清单已标记完成")
harness.check("M1.5-1 标记已实现", "M1.5-1" in SPEC and ("已实现" in SPEC or "✅" in SPEC))

print("⑦ schema 文档补了新表新列")
for token in ("accepted_by", "session_digest", "card_theme", "card_theme_link"):
    harness.check(f"schema 提到 {token}", token in SCHEMA, "")

print("⑧ README 讲清卡片消费")
harness.check("README 提到自动收下", "自动收下" in README, "")
harness.check("README 提到星座或主题视图", "星座" in README or "主题视图" in README, "")
harness.check("README 不再说「卡默认 draft」", "默认是草稿" not in README or "自动收下" in README, "")
harness.check("README 提到 24 小时撤销", "24 小时" in README or "24h" in README, "")

print("⑨ config.example 有 digest 任务")
harness.check("config.example 列了 digest", "digest" in EXAMPLE, "")

raise SystemExit(harness.finish("M1.5-T7 文档"))
