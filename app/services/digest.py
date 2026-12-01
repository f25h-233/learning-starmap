"""本场收据：把一场对话里长出的卡压成 3–5 个主题（M1.5-2）。

为什么要有这一层（调研 10-synthesis §1.1）：17 张原子卡是 17 个**检索单位**，
不是 17 个**阅读单位**。存储粒度不动，上面加一层消费粒度。

两条路：
  * 主路：LLM 一次聚类。只送 short_title / title / signal / 节点名 —— 不送正文（GC2）。
  * 回退：LLM 失败或输出不合格时，按「主节点 + 信号」做确定性分组，零模型。
    回退不是降级到「没东西看」，而是「按知识点分组」——比 17 张平铺已经是压缩。

GC1 的例外写在 spec：聚类只在本地没有可用模型时走云端，且只送摘要。
"""

from __future__ import annotations

import json
import sys
from typing import Any

from .. import db, prompts, store
from ..config import Settings
from ..llm import complete_json

STRONG_SIGNALS = {"error_corrected", "stuck_then_solved"}
MODE_KEY = "card_mode"
DEFAULT_MODE = "new"
MAX_THEMES = 5
MIN_THEMES = 3


# ── 分流 ──────────────────────────────────────────────────────────────


def split_by_signal(cards: list[dict]) -> tuple[list[dict], list[dict]]:
    """强信号（真栽过）在前，其余在后。不用模型自评的 tags——今天的数据里
    17/17 都被标成「基础」，那个标签分不出「基础步骤」和「基础 topic」。"""
    strong = [c for c in cards if (c.get("signal") or "") in STRONG_SIGNALS]
    basic = [c for c in cards if (c.get("signal") or "") not in STRONG_SIGNALS]
    return strong, basic


def _kind_of(card: dict) -> str:
    return "main" if (card.get("signal") or "") in STRONG_SIGNALS else "basic"


# ── 归一化 ────────────────────────────────────────────────────────────


def normalize_items(
    raw_items: Any,
    allowed_ids: set[int],
    cards_by_id: dict[int, dict],
) -> list[dict]:
    """把模型输出压成可用结构。四件事必须做对：

      1. 越界 id 丢弃（模型编数字是常事）
      2. 一张卡只能进一个主题（先到先得，后面的丢弃）
      3. 空主题丢弃
      4. 没被任何主题覆盖的卡进「其余」，一张都不能丢

    kind 不信模型：按 signal 重新判。模型把强信号卡塞进基础组要纠正过来。
    """
    items: list[dict] = []
    seen: set[int] = set()
    by_name: dict[str, dict] = {}

    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            continue
        card_ids: list[int] = []
        for value in raw.get("card_ids") or []:
            try:
                card_id = int(value)
            except (TypeError, ValueError):
                continue
            if card_id not in allowed_ids or card_id in seen:
                continue
            seen.add(card_id)
            card_ids.append(card_id)
        if not card_ids:
            continue
        if name in by_name:
            by_name[name]["card_ids"].extend(card_ids)
            continue
        item = {
            "name": name,
            "takeaway": str(raw.get("takeaway") or "").strip(),
            "kind": "main",
            "card_ids": card_ids,
        }
        by_name[name] = item
        items.append(item)

    # 未被覆盖的卡进兜底组。模型自己已经返回了名为「其余」的主题就并进去，
    # 不造第二个同名组（否则截断时 `next(...)` 只能找到其中一个）。
    leftover = [cid for cid in cards_by_id if cid not in seen]
    if leftover:
        existing_rest = by_name.get("其余")
        if existing_rest is not None:
            existing_rest["card_ids"].extend(leftover)
        else:
            rest_item = {
                "name": "其余",
                "takeaway": "这一场没归进任何主题的卡",
                "kind": "basic",
                "card_ids": leftover,
            }
            by_name["其余"] = rest_item
            items.append(rest_item)

    # kind 按 signal 重算；一组里强信号占一半以上（含一半）就整组算 main
    #（否则一组的呈现会自相矛盾）
    for item in items:
        kinds = [_kind_of(cards_by_id[cid]) for cid in item["card_ids"] if cid in cards_by_id]
        mains = kinds.count("main")
        item["kind"] = "main" if mains * 2 >= len(kinds) and mains else "basic"
        if item["name"] == "其余":
            item["kind"] = "basic"

    # 主题太多就砍到上限——**但卡一张都不许丢**：砍掉的组里的卡全部并进「其余」。
    return _cap_items(items, "没归进前几个主题的卡")


def _cap_items(items: list[dict], takeaway: str) -> list[dict]:
    """砍到 MAX_THEMES，但卡一张都不许丢。

    砍掉的组里的卡全部并入兜底组——**包括「其余」自己**：它可能整组落在 overflow 里
    （比如 5 个模型主题 + 其余 = 6 组），此时必须重建一个「其余」把卡接过来。
    """
    if len(items) <= MAX_THEMES:
        return items
    overflow = items[MAX_THEMES:]
    items = items[:MAX_THEMES]
    spare: list[int] = []
    for item in overflow:
        spare.extend(item["card_ids"])
    if spare:
        rest = next((it for it in items if it["name"] == "其余"), None)
        if rest is None:
            rest = {"name": "其余", "takeaway": takeaway, "kind": "basic", "card_ids": []}
            items.append(rest)
        rest["card_ids"].extend(spare)
    return items


# ── 确定性回退 ────────────────────────────────────────────────────────


def _node_label(conn, card_id: int) -> str:
    nodes = store.card_nodes(conn, card_id)
    if not nodes:
        return "未归类"
    return str(nodes[0].get("title") or "未归类")


def fallback_items(conn, cards: list[dict]) -> list[dict]:
    """零模型分组：主节点同名 → 一组；组内按信号定 kind。"""
    groups: dict[str, list[int]] = {}
    for card in cards:
        label = _node_label(conn, int(card["id"]))
        groups.setdefault(label, []).append(int(card["id"]))
    items = [
        {"name": name, "takeaway": "", "kind": "basic", "card_ids": ids}
        for name, ids in groups.items()
    ]
    by_id = {int(c["id"]): c for c in cards}
    for item in items:
        mains = sum(1 for cid in item["card_ids"] if _kind_of(by_id[cid]) == "main")
        item["kind"] = "main" if mains * 2 >= len(item["card_ids"]) and mains else "basic"
    # 强信号的组排前面
    items.sort(key=lambda it: (0 if it["kind"] == "main" else 1, -len(it["card_ids"])))
    # 与 normalize_items 同一条截断规则：绝不返回超过 MAX_THEMES 组，卡全并进「其余」
    return _cap_items(items, "同一场里没归进前几组的卡")


# ── 生成与存储 ────────────────────────────────────────────────────────


def _validate(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("themes"), list):
        raise ValueError("缺少 themes 数组")


def _card_lines(conn, cards: list[dict]) -> str:
    lines: list[str] = []
    for card in sorted(cards, key=lambda c: int(c["id"])):
        handle = card.get("short_title") or card.get("title") or ""
        lines.append(
            f"- {card['id']} | {handle} | {card.get('title') or ''} | "
            f"{card.get('signal') or 'none'} | {_node_label(conn, int(card['id']))}"
        )
    return "\n".join(lines)


def _session_cards(conn, session_id: int) -> list[dict]:
    """收据只收这场对话里**已被收下**的卡；存疑/撤回/归档都不进。

    口径是 generate 与 get 的**唯一**来源：全 draft 的会话这里就是空，
    generate 不再白花一次模型调用去总结一堆用户还没认的卡。
    """
    found = store.rows(
        conn,
        "SELECT * FROM card WHERE session_id = ? AND status = 'active' ORDER BY id",
        (session_id,),
    )
    for card in found:
        card["tags"] = []
    return found


def generate(conn, settings: Settings, session_id: int) -> dict:
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")
    subject_id = session.get("subject_id")
    cards = _session_cards(conn, session_id)
    fallback_reason: str | None = None
    if not cards:
        _save(conn, session_id, subject_id, [], "ok", None)
        return {
            "status": "ok",
            "items": [],
            "model": None,
            "session_id": session_id,
            "fallback_reason": fallback_reason,
        }

    cards_by_id = {int(c["id"]): c for c in cards}
    subject = store.get_subject(conn, subject_id) if subject_id else None
    status = "ok"
    model = None
    items: list[dict] = []

    try:
        prompt = prompts.render(
            "session_digest",
            subject_name=subject["name"] if subject else "",
            card_lines=_card_lines(conn, cards),
        )
        data, result = complete_json(
            "digest",
            [{"role": "user", "content": prompt}],
            settings,
            validate=_validate,
            # 预算走配置（`[llm].digest`，默认 2000）。
            max_tokens=settings.token_budget("digest"),
            temperature=0.2,
            conn=conn,
            session_id=session_id,
        )
        model = result.model
        items = normalize_items(data.get("themes"), set(cards_by_id), cards_by_id)
        if not items:
            raise ValueError("归一化后没有任何主题")
    except Exception as exc:  # noqa: BLE001 —— 任何失败都退到确定性分组，但要把原因带出去
        fallback_reason = f"{type(exc).__name__}: {exc}"[:300]
        items = fallback_items(conn, cards)
        status = "fallback"
        model = None

    _save(conn, session_id, subject_id, items, status, model)
    # 星座同步放在 _save 之后：即使它炸了，收据本身已经落库。
    if subject_id is not None and items:
        from . import themes as themes_svc  # 局部 import，避免 digest ↔ themes 的循环

        try:
            themes_svc.sync_from_digest(conn, int(subject_id), items)
        except Exception as exc:  # noqa: BLE001 —— 星座同步失败不能毁掉收据
            print(f"[digest] 星座同步失败：{exc}", file=sys.stderr)
    return {
        "status": status,
        "items": items,
        "model": model,
        "session_id": session_id,
        "fallback_reason": fallback_reason,
    }


def _save(conn, session_id: int, subject_id, items: list[dict], status: str, model: str | None) -> None:
    now = db.utcnow()
    payload = json.dumps(items, ensure_ascii=False)
    existing = store.one(conn, "SELECT id FROM session_digest WHERE session_id = ?", (session_id,))
    if existing:
        with conn:
            conn.execute(
                "UPDATE session_digest SET status = ?, items_json = ?, model = ?, updated_at = ? WHERE id = ?",
                (status, payload, model, now, int(existing["id"])),
            )
        return
    with conn:
        db.insert(
            conn,
            "session_digest",
            {
                "session_id": session_id,
                "subject_id": subject_id,
                "status": status,
                "items_json": payload,
                "model": model,
                "created_at": now,
                "updated_at": now,
            },
        )


# ── 读取（按当前卡状态过滤） ──────────────────────────────────────────


def _live_cards(conn, card_ids: list[int]) -> dict[int, dict]:
    ids = [int(c) for c in card_ids]
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    found = store.rows(
        conn,
        f"SELECT * FROM card WHERE id IN ({marks}) AND status IN ('active','draft')",
        ids,
    )
    return {int(c["id"]): c for c in found}


def get_mode(conn) -> str:
    mode = (store.get_config(conn, MODE_KEY, DEFAULT_MODE) or DEFAULT_MODE).strip()
    return mode if mode in ("new", "review") else DEFAULT_MODE


def set_mode(conn, mode: str) -> str:
    value = (mode or "").strip()
    if value not in ("new", "review"):
        raise ValueError(f"未知模式：{mode}")
    store.set_config(conn, MODE_KEY, value)
    return value


def get(conn, session_id: int) -> dict | None:
    """读已存的收据。**按当前状态过滤**：撤回了/归档了的卡要静默掉出去，
    空掉的主题整组丢弃——收据页永远不该出现「点进去是 404」。"""
    row = store.one(conn, "SELECT * FROM session_digest WHERE session_id = ?", (session_id,))
    if row is None:
        return None
    try:
        raw_items = json.loads(row.get("items_json") or "[]")
    except Exception:
        raw_items = []
    # 存下来的 items 是生成时的快照；按**现在**的卡状态重算。当前收进收据的
    # 只有 active 卡（`_session_cards` 的唯一口径）：撤回的（draft）与归档的都在此掉出。
    allowed_ids = {int(c["id"]) for c in _session_cards(conn, session_id)}
    kept: list[dict] = []
    for item in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(item, dict):
            continue
        ids = [int(cid) for cid in item.get("card_ids") or [] if int(cid) in allowed_ids]
        if not ids:
            continue
        kept.append({**item, "card_ids": ids})
    if get_mode(conn) == "review":
        # 复习模式：只留强信号卡。组空了就整组消失。
        primes = _live_cards(conn, [cid for it in kept for cid in it["card_ids"]])
        filtered: list[dict] = []
        for item in kept:
            ids = [cid for cid in item["card_ids"] if _kind_of(primes.get(cid, {})) == "main"]
            if ids:
                filtered.append({**item, "kind": "main", "card_ids": ids})
        kept = filtered
    return {
        "session_id": int(row["session_id"]),
        "status": row.get("status") or "ok",
        "model": row.get("model"),
        "items": kept,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def status_of(conn, session_id: int) -> str | None:
    """本场收据的存库状态（'ok' / 'fallback' / None）。给页面做兜底角标用，比 get() 便宜。"""
    row = store.one(conn, "SELECT status FROM session_digest WHERE session_id = ?", (session_id,))
    return str(row["status"]) if row else None


def preview(conn, session_id: int, limit: int = 4) -> list[dict]:
    stored = get(conn, session_id)
    if not stored:
        return []
    return stored["items"][:limit]


def items_with_cards(conn, session_id: int) -> list[dict]:
    """给页面用：每个主题下挂上卡的短句柄，避免模板再查一次库。"""
    stored = get(conn, session_id)
    if not stored:
        return []
    all_ids = [cid for it in stored["items"] for cid in it["card_ids"]]
    cards = _live_cards(conn, all_ids)
    out: list[dict] = []
    for item in stored["items"]:
        out.append(
            {
                "name": item.get("name"),
                "takeaway": item.get("takeaway"),
                "kind": item.get("kind", "basic"),
                "cards": [
                    {
                        "id": cid,
                        "handle": cards[cid].get("short_title") or cards[cid].get("title"),
                        "title": cards[cid].get("title"),
                        "card_type": cards[cid].get("card_type"),
                    }
                    for cid in item["card_ids"]
                    if cid in cards
                ],
            }
        )
    return out
