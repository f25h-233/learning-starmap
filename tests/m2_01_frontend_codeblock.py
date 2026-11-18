#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-1：前端两处可见缺陷——围栏代码块渲染、侧栏「新建」按钮改成 ＋。

不是端到端 UI 测试（那要真浏览器，见 .superpowers 下的冒烟脚本）：
这里只钉住「源码里该有的实现都在、旧写法已消失」，
真正的渲染由 Playwright 在真浏览器里核过（2026-11-18，Edge headless）：
3 个 ```python 围栏 → 3 个 .code-block，msg 文本里不再有 ```。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
CHAT = (ROOT / "templates" / "chat.html").read_text(encoding="utf-8")

print("① 围栏代码块：解析器存在，且接在行内标记之前")
harness.check("有 FENCE_RE", "const FENCE_RE" in JS)
harness.check("有 OPEN_FENCE_RE（未闭合兜底）", "const OPEN_FENCE_RE" in JS)
harness.check("有 makeCodeBlock", "function makeCodeBlock" in JS)
harness.check("有 extractCodeBlocks", "function extractCodeBlocks" in JS)
# 关键顺序：行内标记会把 ``` 里的第二个反引号当行内 code 吃掉，必须先抽代码块
apply_body = JS.split("function applyInlineMarkdown", 1)[1].split("\n}", 1)[0]
harness.check(
    "applyInlineMarkdown 先调 extractCodeBlocks",
    apply_body.index("extractCodeBlocks(el)") < apply_body.index("createTreeWalker"),
    apply_body[:200],
)
harness.check(
    "围栏两侧换行都剥掉（只剥一边会多出 65px 空档）",
    JS.count(".replace(/^[\\r\\n]+|[\\r\\n]+$/g, '')") >= 2,
)

print("② 代码块样式")
harness.check(".code-block 有样式", ".code-block {" in CSS)
harness.check("块内 white-space: pre", re.search(r"\.code-block pre \{[^}]*white-space:\s*pre;", CSS, re.S) is not None)
harness.check("块内横向滚动", re.search(r"\.code-block pre \{[^}]*overflow-x:\s*auto;", CSS, re.S) is not None)

print("③ 侧栏「新建」→ ＋")
sidebar_head = CHAT.split('class="sidebar-head"', 1)[1].split("</div>", 1)[0]
# 只查按钮的可见文字：aria-label="新建会话" 本来就含「新建」，不能拿它当判据
harness.check("侧栏里没有「新建」按钮文字", ">新建<" not in sidebar_head, sidebar_head[:300])
harness.check("侧栏里有 ＋ 图标按钮", ">＋<" in sidebar_head, sidebar_head[:300])
harness.check(
    "＋ 按钮仍调 newSession",
    "newSession(" in sidebar_head,
    sidebar_head[:300],
)
harness.check("＋ 按钮有无障碍标签", 'aria-label="新建会话"' in sidebar_head)

print("④ 不该被误伤")
harness.check("聊天页顶栏的 ＋ 还在", CHAT.count(">＋<") >= 2, str(CHAT.count(">＋<")))
harness.check("行内 code 规则还在", "`[^`]+`" in JS)
harness.check("加粗规则还在", r"\*\*[^*]+\*\*" in JS)
harness.check("公式忽略 pre/code", "ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code']" in JS)

raise SystemExit(harness.finish("前端代码块 + 新建按钮"))
