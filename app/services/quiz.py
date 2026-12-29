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
import re
from typing import Any

from .. import prompts, store
from ..config import Settings
from ..llm import LLMError, complete_json

QUIZ_SIZES: tuple[int, ...] = (1, 3, 5)

#: 题干长度下限/上限。下限挡「emm」「？」，上限挡整页材料。
MIN_STEM_CHARS = 8
MAX_STEM_CHARS = 400

#: 以这些词开头的题干是「话题/指令」而不是「题」（M3 开工抽样实测的 6 条坏样本）。
#: 「复习」曾误伤真实库 #87（复习拉格朗日中值定理，…，求出 Δy−dy）——它是真题不是话题。
TOPIC_PREFIXES = (
    "学生要求", "学生说", "学习", "请讲", "再讲", "重新讲",
    "介绍", "总结", "梳理", "过一遍", "解释一下",
)

#: 动作词白名单：题干以话题词开头但确实在做题（含动作词）时仍算可用。
#: `(?<!要)求` 排掉「学生要求…」——「要求」里的求不是解题动作。
ACTION_VERB_RE = re.compile(r"(?<!要)求|计算|证明|判断|写出|化简|拆|解出|画出|比较")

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
    if not isinstance(stem, str):
        return False          # dict/list/int 都不是「题干」，别强转成一个看似合法的字符串
    text = stem.strip()
    if len(text) < MIN_STEM_CHARS or len(text) > MAX_STEM_CHARS:
        return False
    if text.startswith(TOPIC_PREFIXES) and not ACTION_VERB_RE.search(text):
        return False
    return True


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
    """游标只进不退：回绕池里的 max 可能小于当前游标，写回去会让下一轮重复同一段
    （M3 终审 Important 3）。单调递增，池子耗尽后每次从池首开始轮转。"""
    pid = int(problem_id)
    if pid <= _cursor(conn):
        return
    store.set_config(conn, CURSOR_KEY, str(pid))


def pick_sources(conn, subject_id: int, n: int) -> list[dict]:
    """取 n 条可用源题，**按节点轮转**（round-robin）。

    为什么不是「按 id 顺序取前 n 条」：真实库里同一节点的 problem 常常连号
    （math 学科前 6 条全在「洛必达法则」），顺序取会让源题全同节点，模型照着
    出的变式也全同节点 → `_validate_generation` 的 min_nodes 必然打回 →
    重试一次仍坏 → 502。**喂给模型的输入不跨节点，就不能要求它的输出跨节点**
    （2026-12-09 真实库冒烟实测）。
    """
    cursor = _cursor(conn)
    seen: set[int] = set()
    by_node: dict[int, list[dict]] = {}
    order: list[int] = []

    for pool in (
        store.problem_pool(conn, subject_id, after_id=cursor, limit=max(n * 8, 40)),
        store.problem_pool(conn, subject_id, after_id=0, limit=max(n * 8, 40)),
    ):
        for p in pool:
            pid = int(p["id"])
            if pid in seen or not is_usable_stem(p.get("stem")):
                continue
            seen.add(pid)
            node = int(p["node_id"])
            if node not in by_node:
                by_node[node] = []
                order.append(node)
            by_node[node].append(p)

    picked: list[dict] = []
    depth = 0
    while len(picked) < n:
        added = False
        for node in order:
            bucket = by_node[node]
            if depth < len(bucket) and len(picked) < n:
                picked.append(bucket[depth])
                added = True
        if not added:
            break
        depth += 1
    return picked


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
        diff = item.get("difficulty", 1)
        # bool 是 int 的子类，`True in DIFFICULTY_RATINGS` 会命中 1——先排掉
        if isinstance(diff, bool) or not isinstance(diff, int) or diff not in DIFFICULTY_RATINGS:
            raise ValueError(f"第 {idx + 1} 题的 difficulty 必须是 0/1/2，收到 {diff!r}")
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
    # 源题本身若不够跨节点，模型再怎么变式也过不了 min_nodes 校验——
    # 与其白跑两次再报「模型没出合格的题」，不如直接说清是素材的问题。
    src_nodes = {int(s["node_id"]) for s in sources}
    if len(src_nodes) < min_nodes:
        raise QuizError(
            f"这次能用的 {len(sources)} 道源题只覆盖 {len(src_nodes)} 个知识点，"
            f"凑不出一份跨 {min_nodes} 个知识点的小测。换个学科试试，或者先多聊几轮。"
        )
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
    planned: list[tuple[int, float, dict, dict]] = []
    for seq, raw in enumerate(data["items"]):
        src = by_id[int(raw["source_problem_id"])]
        rating = float(DIFFICULTY_RATINGS.get(int(raw.get("difficulty", 1)), 1200.0))
        planned.append((seq, rating, raw, src))
    # R-M3-2：展示顺序按 (rating, ord) 由易到难（终审 Important 4：rating 曾只存不排）。
    planned.sort(key=lambda row: (row[1], row[0]))

    quiz_id = store.insert_quiz(conn, {"subject_id": subject_id, "session_id": session_id,
                                       "title": f"小测 · {n} 题", "mode": "practice"})
    items: list[dict] = []
    last_source = 0
    for ord_, (_seq, rating, raw, src) in enumerate(planned):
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


# ══════════════════════════════════════════════════════════════════
# 判分与复议（M3-T3）
# ══════════════════════════════════════════════════════════════════


def _validate_judgement(data: Any) -> None:
    if not isinstance(data, dict):
        raise ValueError("判分输出必须是对象")
    points = data.get("points")
    if not isinstance(points, list) or not points:
        raise ValueError("points 必须是非空数组")
    for idx, p in enumerate(points):
        if not isinstance(p, dict):
            raise ValueError(f"第 {idx + 1} 个要点不是对象")
        if not isinstance(p.get("hit"), bool):
            raise ValueError(f"第 {idx + 1} 个要点的 hit 必须是 true/false")
    for key in ("alt_correct", "unreadable"):
        if not isinstance(data.get(key), bool):
            data[key] = False     # 缺省按 False 收，显式补上，别让下游 KeyError
    if not isinstance(data.get("comment"), str):
        data["comment"] = ""


def judge_item(conn, settings, *, quiz_id: int, item_id: int,
               answer_text: str, image_paths: list[str] | None = None) -> dict:
    text = (answer_text or "").strip()
    paths = [p for p in (image_paths or []) if p]
    if not text and not paths:
        raise QuizError("答案还是空的")
    item = store.one(conn, "SELECT * FROM quiz_item WHERE id = ? AND quiz_id = ?", (item_id, quiz_id))
    if item is None:
        raise QuizError("这道题不在本份测验里")
    if item["status"] in ("judged", "disputed"):
        return {"already": True, "item_id": item_id, "status": item["status"],
                "evidence_id": item.get("evidence_id")}
    slot = json.loads(item.get("judged_json") or "{}")
    points = slot.get("points") or []
    problem = store.one(conn, "SELECT * FROM problem WHERE id = ?", (item.get("problem_id"),)) or {}
    from .chat import _history_image_part   # 循环导入：chat 已 import 本模块的兄弟
    # ⚠️ `/api/images` 返回的是**绝对路径**（main.py:1228），而 `_history_image_part`
    # 只认 `/media/<name>` 或**纯文件名**（chat.py:113-115）——直接把绝对路径丢进去
    # 会返回 None，图被**静默丢弃**，看图判分就成了空转。所以先统一成文件名。
    media_names = [n for n in (_media_name(p) for p in paths) if n]
    parts = [p for p in (_history_image_part("/media/" + n, settings) for n in media_names) if p]
    prompt = prompts.render("quiz_judge", stem=problem.get("stem") or "",
                            points="\n".join(f"- {p}" for p in points),
                            answer=text or "（只交了照片，没有文字）")
    content: Any = [{"type": "text", "text": prompt}, *parts] if parts else prompt
    try:
        data, _ = complete_json("grade", [{"role": "user", "content": content}], settings,
                                validate=_validate_judgement,
                                max_tokens=settings.token_budget("grade"),
                                temperature=0.2, conn=conn, session_id=problem.get("session_id"))
    except LLMError as exc:
        # 同 generate()：complete_json 重试一次仍不合格时抛 LLMError，上层统一成 QuizError。
        # **绝不在判分失败时给 0 分**——那会把「模型没给出可用输出」记成「他答错了」（GC7）。
        raise QuizError(f"判分没能给出可用结果：{exc}") from exc

    # ── 折分（unreadable 见 GC7：看不清 ≠ 做错）──────────────────────
    if data.get("unreadable"):
        # 看不清 ≠ 做错（与 GC7 同一条纪律）。整份不折分：grade 为 NULL，
        # status 留在 'answered'（可重交或复议），evidence 仍写一行供事后查判分质量。
        grade, grade_kind, status = None, "none", "answered"
    else:
        hits = sum(1 for p in data["points"] if p.get("hit"))
        grade = hits / len(data["points"])
        if data.get("alt_correct"):
            grade = max(grade, 0.6)   # GC45：别的正确解法不许被判死
        grade_kind = "binary" if grade in (0.0, 1.0) else "partial"
        status = "judged"

    judged = {
        "points": data["points"],
        "comment": data.get("comment") or "",
        "alt_correct": bool(data.get("alt_correct")),
        "unreadable": bool(data.get("unreadable")),
    }
    slot_out = {**slot, "judged": judged}     # 保留 points/hint，补上判分结果

    evidence_id = store.add_evidence(
        conn, "quiz_answer",
        card_id=item.get("card_id"),
        problem_id=item.get("problem_id"),
        node_id=item.get("node_id"),
        session_id=problem.get("session_id"),
        message_id=None,                      # GC43：测验不写 message，也就没有 message_id
        grade=grade,
        grade_kind=grade_kind,
        detail=json.dumps(judged, ensure_ascii=False)[:2000],
    )
    store.update_quiz_item(conn, item_id, {
        "status": status,
        "answer_text": text or None,
        "answer_image": (("/media/" + media_names[0]) if media_names else None),
        "grade": grade,
        "judged_json": json.dumps(slot_out, ensure_ascii=False),
        "answered_at": store.utcnow(),
        "evidence_id": evidence_id,
    })
    return {
        "item_id": item_id, "status": status, "grade": grade, "grade_kind": grade_kind,
        "points": data["points"], "alt_correct": bool(data.get("alt_correct")),
        "unreadable": bool(data.get("unreadable")),
        "comment": judged["comment"], "evidence_id": evidence_id,
    }


def dispute_item(conn, quiz_id: int, item_id: int) -> dict:
    """一键复议：status → disputed，evidence 的 grade 归 NULL、grade_kind='disputed'。

    **必须把 grade 改成 NULL 而不是 0**（GC7）：复议的语义是「这次的评分不作数」，
    不是「判成 0 分」。写成 0 会让 M4 的 FSRS 把「我怀疑它判错了」算成一次失败提取。
    """
    item = store.one(conn, "SELECT * FROM quiz_item WHERE id = ? AND quiz_id = ?",
                     (item_id, quiz_id))
    if item is None:
        raise QuizError("这道题不在本份测验里")
    if item["status"] == "disputed":
        return {"already": True, "item_id": item_id, "status": "disputed",
                "evidence_id": item.get("evidence_id")}
    if item["status"] != "judged":
        raise QuizError("这道题还没有判分结果，没有可复议的内容")

    evidence_id = item.get("evidence_id")
    if evidence_id is not None:
        store.update_evidence_grade(conn, int(evidence_id), grade=None, grade_kind="disputed")

    slot = json.loads(item.get("judged_json") or "{}")
    judged = dict(slot.get("judged") or {})
    judged["disputed"] = True
    slot["judged"] = judged
    store.update_quiz_item(conn, item_id, {
        "status": "disputed",
        "grade": None,
        "judged_json": json.dumps(slot, ensure_ascii=False),
    })
    return {"item_id": item_id, "status": "disputed", "grade": None,
            "grade_kind": "disputed", "evidence_id": evidence_id}


def _grade_from_judged(judged: dict) -> tuple[float, str]:
    """从判分快照重算折分——与 `judge_item` 的折分公式逐字同源（撤销复议用）。"""
    points = judged.get("points") or []
    if not points:
        raise QuizError("判分快照里没有要点，无法恢复评分")
    hits = sum(1 for p in points if p.get("hit"))
    grade = float(hits) / len(points)
    if judged.get("alt_correct"):
        grade = max(grade, 0.6)
    kind = "binary" if grade in (0.0, 1.0) else "partial"
    return grade, kind


def undispute_item(conn, quiz_id: int, item_id: int) -> dict:
    """撤销复议：status → judged，evidence 恢复评分。

    没有它就是死路（M3 终审 Important 1）：`judge_item` 对 disputed 早返回、
    `dispute_item` 自己幂等，误点一下复议这道题既不能重答也不能撤回。
    """
    item = store.one(conn, "SELECT * FROM quiz_item WHERE id = ? AND quiz_id = ?",
                     (item_id, quiz_id))
    if item is None:
        raise QuizError("这道题不在本份测验里")
    if item["status"] != "disputed":
        return {"already": True, "item_id": item_id, "status": item["status"],
                "grade": item.get("grade"), "evidence_id": item.get("evidence_id")}
    slot = json.loads(item.get("judged_json") or "{}")
    judged = dict(slot.get("judged") or {})
    grade, grade_kind = _grade_from_judged(judged)
    evidence_id = item.get("evidence_id")
    if evidence_id is not None:
        store.update_evidence_grade(conn, int(evidence_id), grade=grade, grade_kind=grade_kind)
    judged["disputed"] = False
    slot["judged"] = judged
    store.update_quiz_item(conn, item_id, {
        "status": "judged",
        "grade": grade,
        "judged_json": json.dumps(slot, ensure_ascii=False),
    })
    return {"item_id": item_id, "status": "judged", "grade": grade,
            "grade_kind": grade_kind, "evidence_id": evidence_id}


def get_quiz_state(conn, quiz_id: int, *, session_id: int | None = None) -> dict | None:
    """面板渲染用的完整状态。**T5 只认这个函数**，不要自己去查表。"""
    quiz = store.get_quiz(conn, quiz_id)
    if quiz is None:
        return None
    if session_id is not None and quiz.get("session_id") != session_id:
        return None                        # 越权：不泄露别的会话的题目

    items: list[dict] = []
    for row in store.quiz_items(conn, quiz_id):
        item = dict(row)
        raw = item.pop("judged_json", None)    # 原始槽结构不外泄给前端
        try:
            slot = json.loads(raw or "{}")
        except Exception:
            slot = {}
        judged = slot.get("judged")
        problem = store.one(conn, "SELECT stem FROM problem WHERE id = ?",
                            (item.get("problem_id"),)) or {}
        item["stem"] = problem.get("stem") or ""
        item["judged"] = judged
        item["unreadable"] = bool((judged or {}).get("unreadable"))
        items.append(item)
    return {"quiz": quiz, "items": items, "progress": quiz_progress(items)}


def quiz_progress(items: list[dict]) -> dict:
    """`avg` **只算 judged 且未 disputed** 的题——spec §8.3 出口 3。

    `answered` 数「交过答案的」，含 `unreadable` 留在 `answered` 那批。
    """
    total = len(items)
    answered = sum(1 for i in items if i.get("status") in ("answered", "judged", "disputed"))
    disputed = sum(1 for i in items if i.get("status") == "disputed")
    scored = [i["grade"] for i in items
              if i.get("status") == "judged" and i.get("grade") is not None]
    avg = round(sum(scored) / len(scored), 4) if scored else None
    return {"answered": answered, "total": total, "disputed": disputed, "avg": avg}
