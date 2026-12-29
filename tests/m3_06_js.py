from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import check, finish   # 纯静态检查，不需要临时库/客户端

js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
css = (ROOT / "static" / "app.css").read_text(encoding="utf-8")

for fn in ("toggleQuizSizes", "startQuiz", "submitQuizAnswer", "disputeQuizItem",
           "undisputeQuizItem", "quizAttach", "focusComposer"):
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

# 集成缺口守卫（M3 fix wave）
check("startQuiz 传 session_id", "session_id: window.STARMAP_SESSION_ID" in js)
check("renderQuizItem 有 unreadable 分支", "judged.unreadable" in js)
check("renderQuizItem 有 already 分支", "judged.already" in js)
# 作者样式的 display 会盖掉 UA 的 [hidden]，必须有一条独立的隐藏规则
check("quiz-sizes 的 [hidden] 真的藏得住",
      re.search(r"\.quiz-sizes\[hidden\]\s*\{[^}]*display:\s*none", css) is not None)
check("交卷有防重入", "quizJudging" in js)
check("判分后清理图片缓存", "quizImages.delete" in js)
check("出题失败后恢复 1/3/5 选择行", "row.hidden = false" in js)
check("撤销复议走 undispute 路由", "/undispute" in js)
check("模板有撤销复议按钮", "undisputeQuizItem" in (ROOT / "templates" / "chat.html").read_text(encoding="utf-8"))

raise SystemExit(finish("m3_06_js"))
