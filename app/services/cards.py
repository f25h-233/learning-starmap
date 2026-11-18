"""抽卡：从真实学习过程里长出元知识卡（设计 §8.2）。

它是整个系统唯一的知识入口——卡不能批量生成，只能从真实学习里长出来。

流程：
  一段对话 → LLM 判断「值不值得记」→ 抽出 0~3 张卡（草稿）
  → 每张卡挂到一个知识点（对不上就进「未归类」）→ 用户一键确认后转正

为什么默认是草稿：设计 §8.2 要求「默认路径零决策：你正常学习，卡是副产品」。
抽出来就自动转正等于让模型替你决定记什么，最后会变成一堆假亮的卡。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Iterable

from .. import db, embed, prompts, store
from ..config import Settings
from ..llm import complete_json
from ..textutil import clean_text, parse_tags

MAX_NODES_IN_PROMPT = 300

# ── 抽卡档位：控量 ────────────────────────────────────────────────────
# 低档只收「真被推翻过 / 真卡住过」的；高档适合在学新东西、基础还薄的时候。
TIERS: dict[str, dict] = {
    "low": {
        "cap": 1,
        "min_value": 0.6,
        "signals": {"error_corrected", "stuck_then_solved"},
        "note": (
            "当前档位：**低**。这一轮最多收 1 张，而且只收 `error_corrected` 或 `stuck_then_solved`"
            " 且 value ≥ 0.6 的。其余一律不写——宁可这一轮 0 张。"
        ),
    },
    "standard": {
        "cap": 2,
        "min_value": 0.4,
        "signals": {"error_corrected", "stuck_then_solved", "self_derived", "transferable"},
        "note": (
            "当前档位：**中**。最多 2 张，优先纠错与破卡；`self_derived` / `transferable` 次之。"
            "同一件事不要拆成两张写。"
        ),
    },
    "high": {
        "cap": 3,
        "min_value": 0.2,
        "signals": {"error_corrected", "stuck_then_solved", "self_derived", "transferable", "context_only"},
        "note": (
            "当前档位：**高**（适合在学新东西、基础还薄）。最多 3 张，可以带上边界、对比类的理解卡；"
            "但 `context_only` 也要说明它凭什么值得留。"
        ),
    },
}
DEFAULT_TIER = "standard"

MANUAL_NOTE = (
    "【本次是用户亲手划出的重点】不要再用上面那套「值不值钱」的标准去拒绝——他已经替你判断过了。"
    "请至少抽出 1 张卡，把这段里**能操作**的东西写下来（触发/动作/产物，或直觉/边界）。"
    "只有这段确实没有任何可操作内容（纯叙述、纯定义）时，才返回空数组。"
)
VALID_SIGNALS = {"error_corrected", "stuck_then_solved", "self_derived", "transferable", "context_only"}


def get_tier(conn) -> str:
    tier = (store.get_config(conn, "card_tier", DEFAULT_TIER) or DEFAULT_TIER).strip()
    return tier if tier in TIERS else DEFAULT_TIER


def set_tier(conn, tier: str) -> str:
    tier = (tier or "").strip()
    if tier not in TIERS:
        raise ValueError(f"未知档位：{tier}")
    store.set_config(conn, "card_tier", tier)
    return tier


def _pick_signal(value: object) -> str:
    text = str(value or "").strip().lower()
    return text if text in VALID_SIGNALS else "context_only"


def _pick_value(value: object) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, number))


def _bigrams(text: str) -> set[str]:
    cleaned = "".join(ch for ch in (text or "").lower() if ch.isalnum())
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


def _similarity(a: str, b: str) -> float:
    left, right = _bigrams(a), _bigrams(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _is_duplicate(conn, subject_id: int, card: dict) -> bool:
    """同一学科里已经有很像的卡就不再加——重复卡比没卡更烦人。"""
    existing = store.rows(
        conn,
        "SELECT title, trigger_text FROM card WHERE subject_id = ? AND status IN ('active','draft') LIMIT 500",
        (subject_id,),
    )
    for row in existing:
        if _similarity(card.get("title", ""), row.get("title") or "") >= 0.6:
            return True
        if _similarity(card.get("trigger_text", "") or "", row.get("trigger_text") or "") >= 0.72:
            return True
    return False

MAX_TRANSCRIPT_CHARS = 12_000
ALLOWED_TAGS = ("基础", "易错", "进阶")


# ── 输入整理 ──────────────────────────────────────────────────────────


def format_transcript(messages: Iterable[dict], limit: int = MAX_TRANSCRIPT_CHARS) -> str:
    lines: list[str] = []
    for message in messages:
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        label = "学生" if role == "user" else "老师"
        content = (message.get("content") or "").strip()
        if not content:
            continue
        lines.append(f"[{label}] {content}")
    text = "\n\n".join(lines)
    if len(text) > limit:
        text = text[-limit:]  # 保留最近的一段
        text = "…（前面截断）\n" + text
    return text


def _node_catalog(conn, settings: Settings, subject_id: int, transcript: str) -> list[dict]:
    leaves = store.rows(
        conn,
        """
        SELECT id, slug, title, kind FROM node
        WHERE subject_id = ? AND status = 'active' AND kind IN ('leaf','inbox')
        ORDER BY path
        """,
        (subject_id,),
    )
    if len(leaves) <= MAX_NODES_IN_PROMPT:
        return leaves

    # 树太大时只喂候选：向量召回 + 章标题兜底
    by_id = {int(n["id"]): n for n in leaves}
    picked: dict[int, dict] = {}
    for key, _distance in embed.search(conn, settings, transcript[:2000], k=80):
        if key.startswith("node:"):
            node_id = int(key.split(":", 1)[1])
            if node_id in by_id:
                picked[node_id] = by_id[node_id]
    for node in store.rows(
        conn,
        "SELECT id, slug, title, kind FROM node WHERE subject_id = ? AND status='active' "
        "AND kind IN ('chapter','section') ORDER BY path",
        (subject_id,),
    ):
        picked[int(node["id"])] = node
    return list(picked.values())[:MAX_NODES_IN_PROMPT]


def _format_catalog(nodes: list[dict]) -> str:
    lines = []
    for node in nodes:
        prefix = "" if node.get("kind") == "leaf" else f"[{node.get('kind')}] "
        lines.append(f"- {node['slug']} | {prefix}{node['title']}")
    return "\n".join(lines)


# ── 校验与清洗 ────────────────────────────────────────────────────────


def _validate(data: Any) -> None:
    if not isinstance(data, dict):
        raise ValueError("顶层必须是对象")
    if "cards" not in data:
        raise ValueError("缺少 cards 字段")
    if not isinstance(data["cards"], list):
        raise ValueError("cards 必须是数组")


def _pick_layer(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if text in ("upper", "middle", "lower"):
        return text
    mapping = {
        "上": "upper", "上层": "upper", "目标": "upper",
        "中": "middle", "中层": "middle", "策略": "middle",
        "下": "lower", "下层": "lower", "手法": "lower",
    }
    return mapping.get(str(value or "").strip())


def _pick_tags(value: Any) -> list[str]:
    tags = parse_tags(value)
    kept = [t for t in tags if t in ALLOWED_TAGS]
    return kept or tags[:3]


def sanitize_card(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    card_type = str(raw.get("card_type") or "").strip().lower()
    if card_type not in ("move", "understand"):
        card_type = "move" if raw.get("trigger") else "understand"

    title = clean_text(raw.get("title"), 200)
    if not title:
        return None

    if card_type == "move":
        trigger = clean_text(raw.get("trigger") or raw.get("trigger_text"), 500)
        action = clean_text(raw.get("action"), 1000)
        if not trigger or not action:
            return None  # 没有触发的招式卡在闸门里没用，宁可不收
        return {
            "card_type": "move",
            "title": title,
            "short_title": clean_text(raw.get("short_title"), 12) or None,
            "trigger_text": trigger,
            "action": action,
            "product": clean_text(raw.get("product"), 800) or None,
            "layer": _pick_layer(raw.get("layer")),
            "failure": clean_text(raw.get("failure"), 800) or None,
            "forces": clean_text(raw.get("forces"), 800) or None,
            "resulting_context": clean_text(raw.get("resulting_context"), 800) or None,
            "tags": _pick_tags(raw.get("tags")),
            "source_kind": "self" if str(raw.get("source_kind")).lower() == "self" else "borrowed",
            "node_slug": clean_text(raw.get("node_slug"), 120) or None,
            "related_node_slugs": [
                clean_text(s, 120) for s in (raw.get("related_node_slugs") or []) if clean_text(s, 120)
            ][:8],
        }

    intuition = clean_text(raw.get("intuition"), 800)
    lineage = clean_text(raw.get("lineage"), 800)
    boundary = clean_text(raw.get("boundary"), 800)
    if not (intuition or lineage or boundary):
        return None
    return {
        "card_type": "understand",
        "title": title,
        "intuition": intuition or None,
        "lineage": lineage or None,
        "boundary": boundary or None,
        "forces": clean_text(raw.get("forces"), 800) or None,
        "resulting_context": clean_text(raw.get("resulting_context"), 800) or None,
        "tags": _pick_tags(raw.get("tags")),
        "source_kind": "self" if str(raw.get("source_kind")).lower() == "self" else "borrowed",
        "node_slug": clean_text(raw.get("node_slug"), 120) or None,
        "related_node_slugs": [
            clean_text(s, 120) for s in (raw.get("related_node_slugs") or []) if clean_text(s, 120)
        ][:8],
    }


# ── 主流程 ────────────────────────────────────────────────────────────


def extract_from_turn(
    conn,
    settings: Settings,
    session_id: int,
    *,
    messages: list[dict] | None = None,
    force: bool = False,
    skip_value_filter: bool = False,
    manual: bool = False,
    image_parts: list[dict] | None = None,
) -> dict:
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")
    subject_id = session.get("subject_id")
    if subject_id is None:
        raise ValueError("会话没有绑定学科，没法归类卡片")
    subject = store.get_subject(conn, subject_id)

    turn = messages if messages is not None else store.last_turn(conn, session_id)
    transcript = format_transcript(turn)
    if not transcript.strip():
        return {"worth_recording": False, "reason": "这一轮没有内容", "cards": []}

    catalog = _node_catalog(conn, settings, subject_id, transcript)
    tier = get_tier(conn)
    existing = store.existing_card_titles(conn, int(subject_id), limit=40)
    prompt = prompts.render(
        "card_extract",
        subject_name=subject["name"] if subject else "",
        node_list=_format_catalog(catalog),
        transcript=transcript,
        tier_note=TIERS[tier]["note"],
        manual_note=MANUAL_NOTE if manual else "",
        existing_cards=chr(10).join(f"- {t}" for t in existing) if existing else "（还没有卡）",
    )

    content: Any = prompt
    if image_parts:
        content = [{"type": "text", "text": prompt}, *image_parts]

    data, result = complete_json(
        "extract",
        [{"role": "user", "content": content}],
        settings,
        validate=_validate,
        max_tokens=4000,
        temperature=0.2,
        conn=conn,
        session_id=session_id,
    )

    worth = bool(data.get("worth_recording"))
    raw_cards = data.get("cards") or []
    if not worth and not force:
        return {
            "worth_recording": False,
            "reason": clean_text(data.get("reason"), 500),
            "cards": [],
            "tier": tier,
            "skipped_signal": 0,
            "skipped_duplicate": 0,
        }

    inbox_id = store.inbox_node(conn, int(subject_id))
    anchor_id = turn[-1]["id"] if turn else None

    # 题目：瘦对象，供以后的测验与举一反三用
    problem_raw = data.get("problem") or {}
    problem_id = None
    stem = clean_text(problem_raw.get("stem"), 1000)
    if stem:
        problem_node = _resolve_node(conn, int(subject_id), problem_raw.get("node_slug"), inbox_id)
        problem_id = store.insert_problem(
            conn,
            {
                "subject_id": subject_id,
                "node_id": problem_node,
                "session_id": session_id,
                "anchor_message_id": anchor_id,
                "stem": stem,
                "stuck": clean_text(problem_raw.get("stuck"), 1000) or None,
                "breakthrough": clean_text(problem_raw.get("breakthrough"), 1000) or None,
                "origin": "session",
            },
        )

    created: list[dict] = []
    tier_cfg = TIERS[tier]
    skipped_duplicate = 0
    skipped_signal = 0

    for raw in raw_cards:
        card = sanitize_card(raw)
        if card is None:
            continue
        raw_signal = str(raw.get("signal") or "").strip().lower()
        card["signal"] = _pick_signal(raw_signal)
        card["value_score"] = _pick_value(raw.get("value"))
        card["value_reason"] = clean_text(raw.get("value_reason"), 120) or None
        # 模型没给 signal/value（旧提示词、或换了模型）时不要静默丢卡——
        # 判不了就放行，只受每轮上限约束；否则一次提示词漂移就会让抽卡全灭。
        unjudged = not raw_signal and raw.get("value") is None
        if not skip_value_filter and not unjudged and (
            card["signal"] not in tier_cfg["signals"] or card["value_score"] < tier_cfg["min_value"]
        ):
            skipped_signal += 1
            continue
        if _is_duplicate(conn, int(subject_id), card):
            skipped_duplicate += 1
            continue
        if len(created) >= tier_cfg["cap"]:
            break
        node_slug = card.pop("node_slug", None)
        related_slugs = card.pop("related_node_slugs", [])
        card.update(
            {
                "subject_id": subject_id,
                "status": "active",
                "accepted_by": "auto",
                "accepted_at": db.utcnow(),
                "session_id": session_id,
                "message_id": anchor_id,
                "problem_id": problem_id,
                "model": result.model,
            }
        )
        card_id = store.insert_card(conn, card)
        primary_node = _resolve_node(conn, int(subject_id), node_slug, inbox_id)
        store.link_card_node(conn, card_id, primary_node, role="primary", origin="ai")
        for slug in related_slugs:
            rel = store.node_by_slug(conn, int(subject_id), slug)
            if rel is not None and int(rel["id"]) != primary_node:
                store.link_card_node(conn, card_id, int(rel["id"]), role="related", origin="ai")
        # 会话是证据：留一条没有评分的「接触」记录（不更新 S/D）
        store.add_evidence(
            conn,
            "session_turn",
            card_id=card_id,
            session_id=session_id,
            message_id=anchor_id,
            grade=None,
            grade_kind="none",
            detail="抽卡来源",
            source="ai",
        )
        conn.commit()
        # 自动收下的卡要能马上被检索：嵌入不可用/超时只会在 30 秒内降级，不影响落库
        embed.index_item(conn, settings, f"card:{card_id}", card_embedding_text(card), timeout=5.0)
        node = store.node_by_id(conn, primary_node)
        created.append(
            {
                "id": card_id,
                "title": card["title"],
                "card_type": card["card_type"],
                "node_id": primary_node,
                "node_title": node["title"] if node else "",
                "unclassified": bool(node and node["kind"] == "inbox"),
            }
        )

    return {
        "worth_recording": worth,
        "reason": clean_text(data.get("reason"), 500),
        "problem_id": problem_id,
        "cards": created,
        "tier": tier,
        "skipped_signal": skipped_signal,
        "skipped_duplicate": skipped_duplicate,
        "model": result.model,
    }


def _resolve_node(conn, subject_id: int, slug: str | None, inbox_id: int) -> int:
    if slug:
        node = store.node_by_slug(conn, subject_id, slug)
        if node is None:
            node = store.find_node_by_alias(conn, subject_id, slug)
        if node is not None:
            return int(node["id"])
    return inbox_id


ACCEPT_WINDOW_HOURS = 24

DRAFT_EXPIRE_DAYS = 14
DORMANT_DAYS = 30


def expire_drafts(conn, settings: Settings, *, days: int = DRAFT_EXPIRE_DAYS) -> int:
    """超期 draft 归档。卡库是字典不是待办——没有「永远亮着」的草稿。

    归档（deprecated）而不是删除：还能搜到、还能放回。
    幂等：第二次跑返回 0。启动时调用一次，不做定时任务（GC19：不排程）。
    启动时调用（create_app 的 boot 段）。测试里若要造「老 draft」验别的行为，
    必须显式回拨 created_at，或临时调小 days——否则会被启动清理静默归档。
    """
    cutoff = db.utcnow_offset(-24 * int(days))
    ids = [
        int(row["id"])
        for row in store.rows(
            conn,
            "SELECT id FROM card WHERE status = 'draft' AND created_at < ?",
            (cutoff,),
        )
    ]
    for card_id in ids:
        store.set_card_status(conn, card_id, "deprecated")
        embed.remove_item(conn, settings, f"card:{card_id}")
    return len(ids)


def dormant_cards(conn, subject_id: int, *, days: int = DORMANT_DAYS) -> list[dict]:
    """休眠：active、建了超过 N 天、期间既没被打开过也没有带评分的证据。"""
    return store.list_cards(
        conn, subject_id=subject_id, statuses=("active",), limit=500, dormant_days=days
    )


_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def can_undo(card: dict | None, *, now: str | None = None) -> bool:
    """这张卡还能不能撤回。只认「自动收下 + 24 小时内 + 仍是 active」。

    时间字符串格式不对（缺 Z、被手工改坏）一律判为不可撤——宁可少一个按钮，
    也不能让页面在格式化时间时 500。
    """
    if not card or card.get("status") != "active" or card.get("accepted_by") != "auto":
        return False
    stamp = str(card.get("accepted_at") or "")
    if not _TS_RE.match(stamp):
        return False
    now_ts = now or db.utcnow()
    try:
        accepted = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        current = datetime.strptime(now_ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return (current - accepted).total_seconds() <= ACCEPT_WINDOW_HOURS * 3600


def undo_accept(conn, settings: Settings, card_id: int) -> dict | None:
    """撤回一次自动收下：回到 draft，并从向量索引里删掉。

    返回三种情况：
      * None        —— 卡不存在，或者时间戳坏了（端点都转 404）
      * {"error": "expired"} —— 超窗（端点转 400）
      * 卡本身       —— 成功
    """
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    if card.get("accepted_by") == "auto" and not _TS_RE.match(str(card.get("accepted_at") or "")):
        return None
    if not can_undo(card):
        if card.get("status") != "active":
            return {"error": "not_undoable"}
        if card.get("accepted_by") != "auto":
            return {"error": "not_auto"}
        return {"error": "expired"}
    store.update_card(conn, card_id, {"status": "draft", "accepted_by": None, "accepted_at": None})
    embed.remove_item(conn, settings, f"card:{card_id}")
    return store.get_card(conn, card_id)


def archive_card(conn, settings: Settings, card_id: int) -> dict | None:
    """归档（Archive 而非 Delete）：从卡库消失，但仍可搜索、可复活。"""
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    store.set_card_status(conn, card_id, "deprecated")
    embed.remove_item(conn, settings, f"card:{card_id}")
    return store.get_card(conn, card_id)


def restore_card(conn, settings: Settings, card_id: int) -> dict | None:
    """把归档/草稿的卡放回卡库。复活视为「用户亲手收下」，不再给撤销窗口。"""
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    store.update_card(
        conn,
        card_id,
        {"status": "active", "accepted_by": "user", "accepted_at": db.utcnow()},
    )
    card = store.get_card(conn, card_id)
    embed.index_item(conn, settings, f"card:{card_id}", card_embedding_text(card))
    return card


def session_new_cards(conn, session_id: int, *, within_hours: int = ACCEPT_WINDOW_HOURS) -> list[dict]:
    """本场「刚收下、还能撤」的卡。抽屉用来给撤回入口，不是全量列表。"""
    cutoff = db.utcnow_offset(-within_hours)
    found = store.rows(
        conn,
        "SELECT * FROM card WHERE session_id = ? AND status = 'active' "
        "AND accepted_by = 'auto' AND accepted_at IS NOT NULL AND accepted_at > ? "
        "ORDER BY accepted_at DESC",
        (session_id, cutoff),
    )
    for card in found:
        card["tags"] = parse_tags(card.get("tags"))
    return found


def confirm_card(conn, settings: Settings, card_id: int, *, status: str = "active") -> dict | None:
    """一键确认记卡。转正后才会出现在树上、才参与检索。"""
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    if status == "active":
        store.update_card(
            conn,
            card_id,
            {"status": "active", "accepted_by": "user", "accepted_at": db.utcnow()},
        )
    else:
        store.set_card_status(conn, card_id, status)
    card = store.get_card(conn, card_id)
    if card and status == "active":
        embed.index_item(conn, settings, f"card:{card_id}", card_embedding_text(card))
    return card


def card_embedding_text(card: dict) -> str:
    parts = [
        card.get("title"),
        card.get("trigger_text"),
        card.get("action"),
        card.get("product"),
        card.get("failure"),
        card.get("intuition"),
        card.get("lineage"),
        card.get("boundary"),
    ]
    return "\n".join(str(p) for p in parts if p)


def card_with_nodes(conn, card_id: int) -> dict | None:
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    card["nodes"] = store.card_nodes(conn, card_id)
    return card


def reindex_all_cards(conn, settings: Settings, subject_id: int | None = None) -> int:
    sql = "SELECT * FROM card WHERE status = 'active'"
    params: list[Any] = []
    if subject_id is not None:
        sql += " AND subject_id = ?"
        params.append(subject_id)
    count = 0
    for card in store.rows(conn, sql, params):
        card["tags"] = parse_tags(card.get("tags"))
        if embed.index_item(conn, settings, f"card:{card['id']}", card_embedding_text(card)):
            count += 1
    return count

