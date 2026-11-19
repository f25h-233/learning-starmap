"""星座（主题）：卡库的默认入口（M1.5-3）。

存储粒度 ≠ 消费粒度（调研 10-synthesis 原则 1）：原子卡保持不动，
上面加一层「主题」——4–5 个主题比 17 张卡更容易扫。

主题从收据来（digest 的 items），跨场按**名字归一化后相同**合并。
不做语义相似度合并：错合并是静默失败，宁可多两个主题让人手工合。
"""

from __future__ import annotations

from typing import Any

from .. import db, store
from ..textutil import norm_alias


def norm_name(name: str) -> str:
    """跨场合并的键。NFKC + 小写 + 去空白与标点（与别名归一化同一套规则）。"""
    return norm_alias(name or "")


# ── 读 ────────────────────────────────────────────────────────────────


def list_themes(conn, subject_id: int, *, include_archived: bool = False) -> list[dict]:
    """主题列表，带「还在库里的卡数」和最近一张卡的时间。

    计数只算 active/draft：归档的卡不该让一个主题看起来还活着。
    """
    sql = "SELECT * FROM card_theme WHERE subject_id = ?"
    params: list[Any] = [subject_id]
    if not include_archived:
        sql += " AND status = 'active'"
    sql += " ORDER BY id"
    found = store.rows(conn, sql, params)
    out: list[dict] = []
    for theme in found:
        stats = store.one(
            conn,
            "SELECT COUNT(*) AS n, MAX(c.created_at) AS last_at FROM card_theme_link l "
            "JOIN card c ON c.id = l.card_id "
            "WHERE l.theme_id = ? AND c.status IN ('active','draft')",
            (int(theme["id"]),),
        ) or {}
        out.append(
            {
                **theme,
                "card_count": int(stats.get("n") or 0),
                "last_at": stats.get("last_at"),
            }
        )
    return out


def theme_cards(conn, theme_id: int) -> list[dict]:
    found = store.rows(
        conn,
        "SELECT c.* FROM card_theme_link l JOIN card c ON c.id = l.card_id "
        "WHERE l.theme_id = ? AND c.status IN ('active','draft') "
        "ORDER BY CASE c.signal WHEN 'error_corrected' THEN 0 WHEN 'stuck_then_solved' THEN 1 ELSE 2 END, c.id",
        (theme_id,),
    )
    return found


def orphan_cards(conn, subject_id: int) -> list[dict]:
    """没被任何主题收录的 active 卡。一条 SQL：NOT IN 子查询对单用户规模足够。"""
    return store.rows(
        conn,
        "SELECT * FROM card WHERE subject_id = ? AND status = 'active' "
        "AND id NOT IN (SELECT card_id FROM card_theme_link) ORDER BY created_at DESC",
        (subject_id,),
    )


# ── 写 ────────────────────────────────────────────────────────────────


def sync_from_digest(conn, subject_id: int, items: list[dict]) -> int:
    """把收据里的主题写进星座表。返回**新增链接数**（不是主题数）。

    三条规则：
      1. 同名（归一化后）且 active 的主题直接复用；
      2. 同名但已归档的主题**不复活**——否则用户手工归档的主题会被下一次收据顶回来；
      3. 链接按 (theme_id, card_id) 去重，重复收据是幂等的。
    """
    added = 0
    now = db.utcnow()
    for item in items:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        key = norm_name(name)
        existing = None
        archived_match = False
        for theme in store.rows(
            conn, "SELECT * FROM card_theme WHERE subject_id = ?", (subject_id,)
        ):
            if norm_name(theme["name"]) != key:
                continue
            if theme["status"] == "active":
                existing = theme
                break
            archived_match = True
        if existing is None and archived_match:
            continue
        if existing is None:
            with conn:
                theme_id = db.insert(
                    conn,
                    "card_theme",
                    {
                        "subject_id": subject_id,
                        "name": name,
                        "summary": item.get("takeaway") or None,
                        "origin": "digest",
                        "status": "active",
                        "created_at": now,
                        "updated_at": now,
                    },
                )
        else:
            theme_id = int(existing["id"])
            if item.get("takeaway") and item["takeaway"] != existing.get("summary"):
                with conn:
                    conn.execute(
                        "UPDATE card_theme SET summary = ?, updated_at = ? WHERE id = ?",
                        (item["takeaway"], now, theme_id),
                    )
        for card_id in item.get("card_ids") or []:
            with conn:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO card_theme_link(theme_id, card_id, created_at) VALUES (?,?,?)",
                    (theme_id, int(card_id), now),
                )
            added += max(0, cur.rowcount)
    return added


def rename(conn, theme_id: int, name: str) -> dict | None:
    theme = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
    if theme is None:
        return None
    clean = (name or "").strip()
    if not clean:
        raise ValueError("主题名不能为空")
    with conn:
        conn.execute(
            "UPDATE card_theme SET name = ?, origin = 'manual', updated_at = ? WHERE id = ?",
            (clean, db.utcnow(), theme_id),
        )
    return store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))


def merge(conn, src_id: int, dst_id: int) -> dict | None:
    """把 src 的所有卡挪到 dst，src 归档。同 (dst, card) 已存在就忽略。"""
    if src_id == dst_id:
        raise ValueError("不能合并到自己")
    src = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (src_id,))
    dst = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (dst_id,))
    if src is None or dst is None:
        return None
    if int(src["subject_id"]) != int(dst["subject_id"]):
        raise ValueError("不能跨学科合并")
    now = db.utcnow()
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO card_theme_link(theme_id, card_id, created_at) "
            "SELECT ?, card_id, ? FROM card_theme_link WHERE theme_id = ?",
            (dst_id, now, src_id),
        )
        conn.execute("DELETE FROM card_theme_link WHERE theme_id = ?", (src_id,))
        conn.execute(
            "UPDATE card_theme SET status = 'archived', updated_at = ? WHERE id = ?",
            (now, src_id),
        )
    return store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (dst_id,))


def archive(conn, theme_id: int) -> dict | None:
    theme = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
    if theme is None:
        return None
    with conn:
        conn.execute(
            "UPDATE card_theme SET status = 'archived', updated_at = ? WHERE id = ?",
            (db.utcnow(), theme_id),
        )
    return store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
