"""抽卡：从真实学习过程里长出元知识卡（设计 §8.2）。

它是整个系统唯一的知识入口——卡不能批量生成，只能从真实学习里长出来。

流程：
  一段对话 → LLM 判断「值不值得记」→ 抽出 0~3 张卡（草稿）
  → 每张卡挂到一个知识点（对不上就进「未归类」）→ 用户一键确认后转正

为什么默认是草稿：设计 §8.2 要求「默认路径零决策：你正常学习，卡是副产品」。
抽出来就自动转正等于让模型替你决定记什么，最后会变成一堆假亮的卡。
"""

from __future__ import annotations

import json
import re
import sys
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

# ── 「自己悟的」：学生明确表示这是自己想出来的 ────────────────────────
# 用户反馈过：他在会话里特意强调「我自己发现了这一点」，抽卡却以「已有卡覆盖」
# 为由把它丢了。这里做两件事：① 把这些原话直接写进提示词，要求必须成卡；
# ② 模型仍然没给 self 卡时，用单独一次自悟抽卡兜底（每轮最多一张）。
SELF_CLAIM_MARKERS = (
    "自己发现",
    "我自己想到",
    "自己想到",
    "我自己推",
    "自己推出来",
    "我注意到",
    "我想到",
    "我悟",
    "自己悟",
    "自己看出来",
    "我自己总结",
    "我总结出",
)

# 短句柄里禁止出现的抽象动词：出现了说明它没写「具体做什么」，
# 不如退回完整 claim（列表会显示 title），也不要生造一个读不懂的标签。
BANNED_SHORT_TITLE_WORDS = (
    "分拣", "处理", "分析", "理解", "掌握", "运用", "注意", "技巧", "方法", "思路", "原则", "要点",
)
SHORT_TITLE_MAX = 16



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


# ── 短句柄清洗 ────────────────────────────────────────────────────────


def clean_short_title(value: object) -> str | None:
    """短句柄要么是一个能扫的「具体动作 + 对象」，要么就不要。

    用户反馈过「分拣定理条件」这种标题读不懂、指导作用被削弱。这里不去猜该怎么改，
    只做确定性的拒绝：抽象动词 / 生造词 / 太短没对象 / 太长成一整句 → 退回 None，
    UI 会显示完整 title（它一定看得懂）。
    """
    text = clean_text(value, 40).strip(" ·。，,;；")
    if not text:
        return None
    if len(text) < 3 or len(text) > SHORT_TITLE_MAX:
        return None
    if any(word in text for word in BANNED_SHORT_TITLE_WORDS):
        return None
    # 以「的」结尾之类的半截话，扫描时读不出对象
    if text.endswith(("的", "地", "得", "之")):
        return None
    return text


def _self_claims(transcript: str) -> list[str]:
    """找出学生明确说「这是我自己发现的」的那些行，原样喂给提示词。"""
    found: list[str] = []
    for line in (transcript or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("[学生]"):
            continue
        if any(marker in stripped for marker in SELF_CLAIM_MARKERS):
            found.append(stripped[:300])
    return found[:4]


def _self_note(transcript: str) -> str:
    claims = _self_claims(transcript)
    if not claims:
        return ""
    lines = "\n".join(f"  - {c}" for c in claims)
    return (
        "【本轮学生明确强调过：下面这些是他自己发现的】\n"
        f"{lines}\n"
        "这些内容**必须至少抽出一张卡**，`source_kind = \"self\"`、`signal = \"self_derived\"`，"
        "`source_role = \"student\"`，并在 `source_quote` 里逐字引用他说的那句。\n"
        "即使卡库里已有相近的卡，也要写——它至少是他亲手总结出来的一次；"
        "在 `value_reason` 里说清它比旧卡多了什么，或者为什么值得作为「自己悟的」单独留一张。\n"
        "只有这些句子确实不包含任何可操作内容（纯感叹、纯复述）时，才在 `reason` 里说明并跳过。"
    )


def _is_duplicate(conn, subject_id: int, card: dict) -> bool:
    """同一学科里已经有很像的卡就不再加——重复卡比没卡更烦人。

    但学生自己悟的卡不参与去重：那是他的原话，删掉比留一张重复卡更伤。
    """
    if str(card.get("source_kind") or "") == "self":
        return False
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
    """把一轮对话拍成文本，给抽卡提示词用。

    ⚠️ **图片必须留下痕迹**。自动抽卡（`main.py:97/708`）不传 `image_parts`，
    模型根本拿不到图；而旧实现连「这一轮发过图」都不写，于是整轮只剩一句
    「这个怎么做」——抽卡模型无从判断学生卡在哪。实测后果：截图提问的会话
    抽出来的卡与题目无关（2026-11-30 查历史图片丢失时发现）。
    这里写的是**占位标记**（不是图本身）：真正的图由调用方通过 `image_parts`
    以原生多模态形式给，两条路不要混。
    """
    lines: list[str] = []
    for message in messages:
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        label = "学生" if role == "user" else "老师"
        content = (message.get("content") or "").strip()
        images = _stored_image_count(message)
        if not content and not images:
            continue
        if images:
            note = f"（含 {images} 张图片）" if content else "（只发了图片，没有文字）"
            content = f"{content}\n{note}" if content else note
        lines.append(f"[{label}] {content}")
    text = "\n\n".join(lines)
    if len(text) > limit:
        text = text[-limit:]  # 保留最近的一段
        text = "…（前面截断）\n" + text
    return text


def _stored_image_count(message: dict) -> int:
    """这条消息存了几张图。只数不改——抽卡要的是「有没有图」这个事实。

    认两种形状：现在的 `/media/<name>` 引用，和早期版本内联的 `image_url`。
    parts_json 坏掉时按 0 算：抽卡不该因为一条脏 json 整个失败。
    """
    return len(_stored_image_parts(message))


def _stored_image_parts(message: dict) -> list[dict]:
    """取出这条消息里的图片引用（原顺序，只认形状、不读盘）。"""
    raw = message.get("parts_json")
    if not raw:
        return []
    try:
        parts = json.loads(raw)
    except Exception:
        return []
    if not isinstance(parts, list):
        return []
    return [
        part
        for part in parts
        if isinstance(part, dict)
        and ((part.get("type") == "image" and part.get("path")) or part.get("type") == "image_url")
    ]


def _turn_image_parts(messages: Iterable[dict], settings: Settings, *, limit: int = 6) -> list[dict]:
    """从一轮对话里把图读成模型能吃的 parts。

    为什么要读盘：这一轮的上一条消息里存的是 `/media/<name>` 路径引用，
    模型要的是图片字节。读不到就跳过那一张——抽卡是「尽力」，不是「必须」，
    一张坏图不该让整轮抽卡失败（与 `chat._history_image_part` 同一套取舍）。
    """
    from .chat import _encode_image  # noqa: PLC0415  循环导入：chat 已 import cards 之外的模块

    out: list[dict] = []
    for message in messages:
        for part in _stored_image_parts(message):
            if len(out) >= limit:
                return out
            url = (part.get("image_url") or {}).get("url") if part.get("type") == "image_url" else ""
            if url:
                out.append({"type": "image_url", "image_url": {"url": url}})
                continue
            name = str(part.get("path") or "")
            name = name[len("/media/"):] if name.startswith("/media/") else name
            if not name:
                continue
            path = settings.images_dir / name
            try:
                path.resolve().relative_to(settings.images_dir.resolve())
                data = path.read_bytes()
            except Exception:
                continue
            import mimetypes  # noqa: PLC0415

            out.append(_encode_image(data, mimetypes.guess_type(path.name)[0] or "image/png"))
    return out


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


# ── 原话逐字校验（M1.6-11 / C1） ─────────────────────────────────────

_WS = re.compile(r"\s+")


def _norm_for_quote(text: str) -> str:
    """归一化空白后比对。模型常把换行拉平成一句话，那是忠实引用，不该判假。"""
    return _WS.sub("", text or "")


def verify_source_quote(quote: str | None, transcript: str) -> bool | None:
    """这句原话在不在本轮 transcript 里。

    None  = 没给原话（不适用，不写校验位）
    True  = 在（逐字，允许空白差异）
    False = 不在（编的）

    提示词一直要求「逐字引用」，此前代码侧零校验——模型编一句像模像样的话，
    UI 照样给金边。这道校验是「金色 = 他自己说过」这个承诺的唯一物理实现。

    方向偏保守：对不上就降级（不给金边），代价是一句忠实引用被截断时也被降级——
    宁可少给一次金边，也不给一次假金边。
    """
    if not quote or not str(quote).strip():
        return None
    return _norm_for_quote(str(quote)) in _norm_for_quote(transcript)


def _tutor_sections(transcript: str) -> dict | None:
    """如果这一轮是引导模式的六段格式，按标签切出字段。

    `parse_step_block` 缺【请执行】或【合格标准】就返回 None —— 自由对话不会误命中。
    """
    from . import tutor as tutor_svc  # 局部 import 避免循环

    block = tutor_svc.parse_step_block(transcript)
    if block is None:
        return None
    verify = tutor_svc.parse_verify_block(transcript)
    return {
        "trigger_text": "；".join(x for x in (block["goal"], block["standard"]) if x),
        "action": block["action"],
        "failure": (f"{verify['verdict']}：{verify['reason']}"
                    if verify and tutor_svc.norm_verdict(verify["verdict"]) == "不通过" else None),
        "advice": verify["advice"] if verify else None,
    }


def _fill_from_sections(raw: dict, sections: dict | None) -> dict:
    """按段兜底：只有模型给的字段为空时才用。

    ⚠️ **必须作用在 `raw`（原始字段）上、且在「缺触发/动作就丢卡」之前跑。**
    brief 原稿是作用在 `sanitize_card` 的**返回值**上，那样 `trigger_text` / `action`
    两条分支永远不可达：能走到 `return` 就说明这两个字段本来就非空（为空已经
    `return None` 了）。于是「按段兜底」对招式卡是死代码——而六段格式里模型
    只给标题、字段全在标签里，正是它最该生效的场景。
    """
    if not sections:
        return raw
    merged = dict(raw)
    if not (merged.get("trigger") or merged.get("trigger_text")) and sections.get("trigger_text"):
        merged["trigger_text"] = clean_text(sections["trigger_text"], 500)
    if not merged.get("action") and sections.get("action"):
        merged["action"] = clean_text(sections["action"], 1000)
    if not merged.get("failure") and sections.get("failure"):
        merged["failure"] = clean_text(sections["failure"], 800)
    return merged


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


def sanitize_card(raw: dict, sections: dict | None = None) -> dict | None:
    """清洗模型给的原始卡。

    `sections` = `_tutor_sections()` 的产物（引导模式六段）。**不传时行为完全不变**；
    传了也只在模型自己没给该字段时兜底——模型给的永远优先。
    """
    if not isinstance(raw, dict):
        return None
    raw = _fill_from_sections(raw, sections)
    card_type = str(raw.get("card_type") or "").strip().lower()
    if card_type not in ("move", "understand"):
        # 六段格式下模型常常只给 `trigger_text`（由 sections 兜底），没有 `trigger`。
        # ⚠️ 但**理解卡字段在的时候一律按理解卡**：sections 会把 `trigger_text` 填进
        #    每张卡，若无条件据此判 move，一张有 intuition 的理解卡会被当招式卡、
        #    intuition 整段丢掉（原实现 `raw.get("trigger")` 为空时判 understand）。
        has_understand = bool(raw.get("intuition") or raw.get("lineage") or raw.get("boundary"))
        looks_move = bool(raw.get("trigger")) or bool(sections and raw.get("trigger_text"))
        card_type = "move" if (looks_move and not has_understand) else "understand"

    title = clean_text(raw.get("title"), 200)
    if not title:
        return None

    short_title = clean_short_title(raw.get("short_title"))
    source_kind = "self" if str(raw.get("source_kind")).lower() == "self" else "borrowed"
    source_role = str(raw.get("source_role") or "").strip().lower()
    if source_role not in ("student", "teacher"):
        source_role = "student" if source_kind == "self" else "teacher"
    source_quote = clean_text(raw.get("source_quote"), 200) or None

    if card_type == "move":
        trigger = clean_text(raw.get("trigger") or raw.get("trigger_text"), 500)
        action = clean_text(raw.get("action"), 1000)
        if not trigger or not action:
            return None  # 没有触发的招式卡在闸门里没用，宁可不收
        return {
            "card_type": "move",
            "title": title,
            "short_title": short_title,
            "trigger_text": trigger,
            "action": action,
            "product": clean_text(raw.get("product"), 800) or None,
            "layer": _pick_layer(raw.get("layer")),
            "failure": clean_text(raw.get("failure"), 800) or None,
            "forces": clean_text(raw.get("forces"), 800) or None,
            "resulting_context": clean_text(raw.get("resulting_context"), 800) or None,
            "tags": _pick_tags(raw.get("tags")),
            "source_kind": source_kind,
            "source_quote": source_quote,
            "source_role": source_role,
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
        # 理解卡以前整条丢掉 short_title：列表里只有招式卡有句柄，理解卡永远显示整句。
        "short_title": short_title,
        "intuition": intuition or None,
        "lineage": lineage or None,
        "boundary": boundary or None,
        "forces": clean_text(raw.get("forces"), 800) or None,
        "resulting_context": clean_text(raw.get("resulting_context"), 800) or None,
        "tags": _pick_tags(raw.get("tags")),
        "source_kind": source_kind,
        "source_quote": source_quote,
        "source_role": source_role,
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
    self_only: bool = False,
) -> dict:
    """从一轮对话里抽卡。

    `self_only=True` 走另一条窄通道：只找学生自己说出来的发现，不抽别的。
    给「历史会话回填」用——已经抽过的老会话里，当年被丢掉的自悟不会再回来，
    只能用这条通道单独捞一遍（`scripts/backfill_self_cards.py`）。
    """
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

    if image_parts is None:
        # 自动抽卡（`main.py:97/708`）不传 image_parts，于是模型只拿到一句
        # 「这个怎么做」——截图提问的会话抽出来的卡跟题目完全无关（2026-11-30）。
        # 从这一轮里把图读回来，走和聊天**同一个**编码函数（`chat._encode_image`），
        # 保证同一张图两条链路的 token 成本与画质一致。
        image_parts = _turn_image_parts(turn, settings) or None

    catalog = _node_catalog(conn, settings, subject_id, transcript)
    tier = get_tier(conn)
    existing = store.existing_card_briefs(conn, int(subject_id), limit=40)

    if self_only:
        inbox_id = store.inbox_node(conn, int(subject_id))
        anchor_id = turn[-1]["id"] if turn else None
        rescued = _extract_self_discovery(
            conn,
            settings,
            subject_id=int(subject_id),
            session_id=session_id,
            transcript=transcript,
            anchor_id=anchor_id,
            problem_id=None,
            inbox_id=inbox_id,
            node_list=_format_catalog(catalog),
            existing=existing,
            subject_name=subject["name"] if subject else "",
        )
        return {
            "worth_recording": bool(rescued),
            "reason": clean_text((rescued[0]["title"] if rescued else "没找到他自己的发现"), 200),
            "cards": rescued,
            "tier": tier,
            "self_rescued": len(rescued),
            "self_only": True,
        }

    prompt = prompts.render(
        "card_extract",
        subject_name=subject["name"] if subject else "",
        node_list=_format_catalog(catalog),
        transcript=transcript,
        tier_note=TIERS[tier]["note"],
        self_note=_self_note(transcript),
        manual_note=MANUAL_NOTE if manual else "",
        existing_cards=_format_existing(existing),
    )

    content: Any = prompt
    if image_parts:
        content = [{"type": "text", "text": prompt}, *image_parts]

    data, result = complete_json(
        "extract",
        [{"role": "user", "content": content}],
        settings,
        validate=_validate,
        # 预算走配置（`[llm].extract`，默认 8000）。这个数字不是「想要更长的卡」：
        # 推理模型的思考额度也从这里扣，4000 会被思考吃光、回来一个空字符串
        # （实测 2026-11-24 连挂两次）。提示词变长后尤其明显。
        max_tokens=settings.token_budget("extract"),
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
    from .quiz import is_usable_stem  # noqa: PLC0415  M3-1：不合格的题干不建 problem 行
    if stem and not is_usable_stem(stem):
        stem = ""                      # 置空后，下面这个 `if stem:` 才真的不成立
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

    created, skipped_signal, skipped_duplicate = _persist_cards(
        conn,
        settings,
        subject_id=int(subject_id),
        session_id=session_id,
        anchor_id=anchor_id,
        problem_id=problem_id,
        model=result.model,
        raw_cards=raw_cards,
        tier_cfg=TIERS[tier],
        skip_value_filter=skip_value_filter,
        inbox_id=inbox_id,
        transcript=transcript,
    )

    # 「自己悟的」兜底：学生明确强调过，但常规抽卡一张 self 卡都没给。
    # 这不是可选项——用户反馈过他的原话被「与已有卡重复」丢掉，那是产品级错误。
    self_missing = bool(_self_claims(transcript)) and not any(
        c.get("source_kind") == "self" for c in created
    )
    self_rescued = 0
    if self_missing and not manual:
        rescue = _extract_self_discovery(
            conn,
            settings,
            subject_id=int(subject_id),
            session_id=session_id,
            transcript=transcript,
            anchor_id=anchor_id,
            problem_id=problem_id,
            inbox_id=inbox_id,
            node_list=_format_catalog(catalog),
            existing=existing,
            subject_name=subject["name"] if subject else "",
        )
        if rescue:
            self_rescued = len(rescue)
            created.extend(rescue)

    return {
        "worth_recording": worth,
        "reason": clean_text(data.get("reason"), 500),
        "problem_id": problem_id,
        "cards": created,
        "tier": tier,
        "skipped_signal": skipped_signal,
        "skipped_duplicate": skipped_duplicate,
        "self_rescued": self_rescued,
        "model": result.model,
    }


def _format_existing(briefs: list[dict]) -> str:
    """已有卡清单：标题不够，模型判「重复」时看不到旧卡讲的是哪一层。"""
    if not briefs:
        return "（还没有卡）"
    lines = []
    for row in briefs:
        handle = row.get("short_title") or "（无句柄）"
        lines.append(
            f"- #{row.get('id')} [{handle}] {row.get('title')} "
            f"| {row.get('signal') or '?'} | {row.get('source_kind') or '?'}"
        )
    return "\n".join(lines)


def _persist_cards(
    conn,
    settings: Settings,
    *,
    subject_id: int,
    session_id: int,
    anchor_id: int | None,
    problem_id: int | None,
    model: str | None,
    raw_cards: list,
    tier_cfg: dict,
    skip_value_filter: bool,
    inbox_id: int,
    transcript: str,
) -> tuple[list[dict], int, int]:
    """把模型给的原始卡清洗、过滤、落库。抽卡主路与「自悟兜底」共用。

    `transcript` = 本轮对话原文：`source_quote` 要拿它做逐字校验（M1.6-11 / C1）。
    在此之前「逐字引用」只是提示词里的一句请求，代码侧零校验。
    """
    created: list[dict] = []
    skipped_duplicate = 0
    skipped_signal = 0
    sections = _tutor_sections(transcript)

    for raw in raw_cards:
        card = sanitize_card(raw, sections)
        if card is None:
            continue
        # 原话校验：None（没给原话）不写校验位；对不上 → 0，UI 不显示金边。
        # 写 `None` 而不是 1：没给原话 ≠ 已核对通过，也 ≠ 编的。
        quoted = verify_source_quote(card.get("source_quote"), transcript)
        card["source_quote_verified"] = None if quoted is None else (1 if quoted else 0)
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
        if _is_duplicate(conn, subject_id, card):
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
                "model": model,
            }
        )
        card_id = store.insert_card(conn, card)
        primary_node = _resolve_node(conn, subject_id, node_slug, inbox_id)
        store.link_card_node(conn, card_id, primary_node, role="primary", origin="ai")
        for slug in related_slugs:
            rel = store.node_by_slug(conn, subject_id, slug)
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
                "short_title": card.get("short_title"),
                "card_type": card["card_type"],
                "source_kind": card.get("source_kind"),
                "node_id": primary_node,
                "node_title": node["title"] if node else "",
                "unclassified": bool(node and node["kind"] == "inbox"),
            }
        )
    return created, skipped_signal, skipped_duplicate


def _extract_self_discovery(
    conn,
    settings: Settings,
    *,
    subject_id: int,
    session_id: int,
    transcript: str,
    anchor_id: int | None,
    problem_id: int | None,
    inbox_id: int,
    node_list: str,
    existing: list[dict],
    subject_name: str,
) -> list[dict]:
    """学生强调过「这是我自己发现的」，但常规抽卡没给 self 卡时的兜底。

    单独一次窄提示词的调用：只问「他自己的那句发现是什么、能不能变成动作」。
    失败不影响主路——宁可少一张卡，也不能让整轮抽卡炸掉。
    """
    prompt = prompts.render(
        "self_discovery",
        subject_name=subject_name,
        node_list=node_list,
        transcript=transcript,
        existing_cards=_format_existing(existing),
    )
    try:
        data, result = complete_json(
            "extract_self",
            [{"role": "user", "content": prompt}],
            settings,
            validate=_validate,
            max_tokens=settings.token_budget("extract_self"),
            temperature=0.2,
            conn=conn,
            session_id=session_id,
        )
    except Exception as exc:  # noqa: BLE001 —— 兜底失败不许影响主路
        print(f"[extract] 自悟兜底失败（会话 {session_id}）：{exc}", file=sys.stderr)
        return []

    raw_cards = data.get("cards") or []
    # 兜底出来的必须真是「他自己的」：不给 self 的全部丢掉，别污染金色标记。
    self_cards = [
        raw for raw in raw_cards if str(raw.get("source_kind") or "").strip().lower() == "self"
    ]
    if not self_cards:
        return []
    created, _skipped_signal, _skipped_duplicate = _persist_cards(
        conn,
        settings,
        subject_id=subject_id,
        session_id=session_id,
        anchor_id=anchor_id,
        problem_id=problem_id,
        model=result.model,
        raw_cards=self_cards,
        tier_cfg={"cap": 1, "min_value": 0.0, "signals": set(VALID_SIGNALS), "note": ""},
        skip_value_filter=True,
        inbox_id=inbox_id,
        transcript=transcript,
    )
    return created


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

