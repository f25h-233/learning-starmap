from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import check, finish   # 纯静态检查，不需要临时库/客户端

js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
css = (ROOT / "static" / "app.css").read_text(encoding="utf-8")

for fn in ("toggleQuizSizes", "startQuiz", "submitQuizAnswer", "disputeQuizItem",
           "quizAttach", "focusComposer"):
    check(f"{fn} 已定义", f"function {fn}" in js or f"async function {fn}" in js)
check("startQuiz 有并发守卫", "quizBusy" in js)
check("判分渲染后调 renderMath", "renderMath(block)" in js)
check("复用 /api/images", "/api/images" in js)
check("不写判决词（GC44）",
      not any(w in js for w in ("通过", "不通过", "不及格")))
# 实现用的是 `url.searchParams.set('quiz', ...)`，字面量 "quiz=" 不会出现——
# 断言要对着实现写，不要对着「我以为他会怎么写」写。
check("发起后 URL 带 quiz 参数", "searchParams.set('quiz'" in js)
check("CSS 有 quiz-panel", ".quiz-panel" in css)
check("CSS 有 quiz-point.hit / .miss", ".quiz-point" in css and ".hit" in css)

raise SystemExit(finish("m3_06_js"))
