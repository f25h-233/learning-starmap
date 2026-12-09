"""M3 测验与判分（spec §8）。

三条设计线，改之前先读：

1. **入口在聊天页，但测验不是聊天。** 测验的任何内容都不进 `message` 表
   （GC43）：会话上下文只该有真正的对话，把题目塞进去会让下轮回答被题库污染，
   也会让抽卡把「我出的题」当成「他学的题」。
2. **判分只记账、不宣判**（GC44）。界面给的是「抓住了哪些要点」，不是通过/不通过。
   分数写进 `evidence.grade` 供 M4 的 FSRS 用，但不拦人、不锁下一步。
3. **交错是代码校验的**（GC20），不是提示词里的「请尽量交错」。

`difficulty` 是相对难度标签，不是真 Elo（见计划 R-M3-2）。
"""

from __future__ import annotations

import json
from typing import Any

from .. import prompts, store
from ..config import Settings
from ..llm import LLMError, complete_json

QUIZ_SIZES: tuple[int, ...] = (1, 3, 5)

#: 题干长度下限/上限。下限挡「emm」「？」，上限挡整页材料。
MIN_STEM_CHARS = 8
MAX_STEM_CHARS = 400

#: 以这些词开头的题干是「话题/指令」而不是「题」（M3 开工抽样实测的 6 条坏样本）。
TOPIC_PREFIXES = (
    "学生要求", "学生说", "学习", "复习", "请讲", "再讲", "重新讲",
    "介绍", "总结", "梳理", "过一遍", "解释一下",
)

#: 相对难度 → rating。M4 接真 Elo 之前的占位（R-M3-2）。
DIFFICULTY_RATINGS = {0: 1100.0, 1: 1200.0, 2: 1300.0}

#: 游标放在 app_config，出完一轮就往前推，避免每次都从同一道题开始。
CURSOR_KEY = "quiz_cursor"

MIN_POINTS = 1
MAX_POINTS = 6


class QuizError(RuntimeError):
    """出题/判分失败。**不静默降级**（GC46）：路由层要把它翻译成 502 + 明确文案。"""


def is_usable_stem(stem: str | None) -> bool:
    """题干能不能拿去出题。**确定性规则，不调模型**——它要在两处生效：
    抽卡落库前（新数据）与出题选源时（存量兜底）。"""
    text = str(stem or "").strip()   # 模型可能给 dict/list；在 str 上崩比在 .strip 上崩好查
    if len(text) < MIN_STEM_CHARS or len(text) > MAX_STEM_CHARS:
        return False
    return not text.startswith(TOPIC_PREFIXES)


def _media_name(raw: str | None) -> str | None:
    """把三种形态的图片引用归一成**纯文件名**：

    - `/media/xxx.jpg`（历史消息里的存法）
    - `D:/.../data/images/xxx.jpg`（`POST /api/images` 返回的是绝对路径，main.py:1228）
    - `xxx.jpg`（已经是文件名）

    为什么必须归一：`chat._history_image_part` 只认 `/media/` 前缀或纯文件名，
    拿到绝对路径会**返回 None**（chat.py:113-115）→ 图被静默丢弃 → 看图判分成了空转。
    """
    text = str(raw or "").strip()
    if not text:
        return None
    name = text[len("/media/"):] if text.startswith("/media/") else text
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    return name or None


def _cursor(conn) -> int:
    raw = store.get_config(conn, CURSOR_KEY)
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0          # 配置写坏了不静默吞：当作从头轮转，下一次会被覆盖


def _advance_cursor(conn, problem_id: int) -> None:
    store.set_config(conn, CURSOR_KEY, str(int(problem_id)))


def pick_sources(conn, subject_id: int, n: int) -> list[dict]:
    """取 n 条可用源题。先取游标之后的，不够再从头补（轮转）。"""
    usable = [p for p in store.problem_pool(conn, subject_id, after_id=_cursor(conn), limit=max(n * 4, 20))
              if is_usable_stem(p.get("stem"))]
    if len(usable) < n:
        seen = {p["id"] for p in usable}
        usable += [p for p in store.problem_pool(conn, subject_id, after_id=0, limit=n * 4)
                   if p["id"] not in seen and is_usable_stem(p.get("stem"))]
    return usable[:n]


def _format_sources(sources: list[dict]) -> str:
    blocks: list[str] = []
    for p in sources:
        lines = [
            f"[#{p['id']}] 知识点：{p.get('node_title') or '（未标注）'}",
            f"  题干：{(p.get('stem') or '').strip()}",
            f"  卡在哪：{(p.get('stuck') or '').strip() or '（没记录）'}",
            f"  怎么过去的：{(p.get('breakthrough') or '').strip() or '（没记录）'}",
        ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _validate_generation(data: Any, sources: list[dict], n: int, min_nodes: int) -> None:
    items = (data or {}).get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != n:
        raise ValueError(f"要 {n} 道题，实际给了 {len(items) if isinstance(items, list) else '非数组'}")
    by_id = {int(s["id"]): s for s in sources}
    nodes = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"第 {idx + 1} 题不是对象")
        src_id = item.get("source_problem_id")
        if src_id not in by_id:
            raise ValueError(f"第 {idx + 1} 题的 source_problem_id={src_id!r} 不在候选里")
        if not is_usable_stem(item.get("stem")):
            raise ValueError(f"第 {idx + 1} 题的题干不合格：{item.get('stem')!r}")
        pts = item.get("points")
        if not isinstance(pts, list) or not (MIN_POINTS <= len(pts) <= MAX_POINTS):
            raise ValueError(f"第 {idx + 1} 题的评分要点应为 {MIN_POINTS}–{MAX_POINTS} 条")
        nodes.add(int(by_id[src_id]["node_id"]))
    if len(nodes) < min_nodes:
        raise ValueError(f"要覆盖至少 {min_nodes} 个知识点，实际只有 {len(nodes)} 个")


def generate(conn, settings, *, subject_id: int, session_id: int, n: int,
             request_text: str = "") -> dict:
    if n not in QUIZ_SIZES:
        raise QuizError(f"题量只能是 {'/'.join(map(str, QUIZ_SIZES))}")
    sources = pick_sources(conn, subject_id, n)
    if len(sources) < n:
        raise QuizError(
            f"可出题的素材不够：要 {n} 道，只有 {len(sources)} 道。"
            "再聊几轮、多栽几次，题就攒出来了。"
        )
    min_nodes = min(2, n)          # R-M3-1
    subject = store.get_subject(conn, subject_id) or {}   # 已核实：store.py:38，签名为 ref: int | str
    prompt = prompts.render(
        "quiz_gen",
        subject_name=subject.get("name") or "",
        sources=_format_sources(sources),
        n=str(n),
        min_nodes=str(min_nodes),
        request_note=f"\n另外：他刚说「{request_text}」——尽量往这上面靠。\n" if request_text else "",
    )
    try:
        data, _ = complete_json(
            "quiz_gen",
            [{"role": "user", "content": prompt}],
            settings,
            validate=lambda obj: _validate_generation(obj, sources, n, min_nodes),
            max_tokens=settings.token_budget("quiz_gen"),
            temperature=0.4,
            conn=conn,
            session_id=session_id,
        )
    except LLMError as exc:
        # `complete_json` 在「重试一次仍不合格」时抛的是 LLMError（llm.py:395）。
        # 对上层统一成 QuizError：路由层只认一种失败，且**不许静默降级成原题重放**（GC46）。
        raise QuizError(f"模型没能出合格的题：{exc}") from exc

    by_id = {int(s["id"]): s for s in sources}
    quiz_id = store.insert_quiz(conn, {"subject_id": subject_id, "session_id": session_id,
                                       "title": f"小测 · {n} 题", "mode": "practice"})
    items: list[dict] = []
    last_source = 0
    for ord_, raw in enumerate(data["items"]):
        src = by_id[int(raw["source_problem_id"])]
        rating = DIFFICULTY_RATINGS.get(int(raw.get("difficulty", 1)), 1200.0)
        problem_id = store.insert_problem(conn, {
            "subject_id": subject_id,
            "node_id": int(src["node_id"]),
            "session_id": session_id,
            "anchor_message_id": None,
            "stem": str(raw["stem"]).strip(),
            "stuck": None,
            "breakthrough": None,
            "origin": "quiz",
            "rating": rating,
        })
        item_id = store.insert_quiz_item(conn, {
            "quiz_id": quiz_id, "problem_id": problem_id,
            "node_id": int(src["node_id"]), "ord": ord_, "rating": rating,
            # 评分要点没有独立列，先存进 judged_json 的 "points" 槽；判分时整体覆盖并补 "judged"。
            # **不写这一行 T3 就没有要点可对照**——这是 T2→T3 的数据契约。
            "judged_json": json.dumps(
                {"points": raw["points"], "hint": raw.get("hint")}, ensure_ascii=False
            ),
        })
        items.append({"item_id": item_id, "ord": ord_, "stem": str(raw["stem"]).strip(),
                      "node_title": src.get("node_title") or "", "rating": rating})
        last_source = max(last_source, int(src["id"]))
    _advance_cursor(conn, last_source)
    return {"quiz_id": quiz_id, "items": items}
