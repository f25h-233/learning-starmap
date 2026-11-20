"""最小埋点：谁在什么时候看了什么（spec §17.4 的三个数）。

和 evidence 分家的理由（spec D2）：evidence 是**评分事件**的语义，
「看了一眼」不是提取；把它混进去会让 GC7（grade IS NULL ≠ 0）失去判据。
所以这里是一张独立的轻表，只回答「有没有回看」「有没有在十秒内找回」。
"""

from __future__ import annotations

from .. import db
from ..db import insert, scalar, utcnow

EVENT_KINDS = (
    "tree_view",     # 点开知识树
    "node_view",     # 点开某个知识点
    "cards_view",    # 点开卡库
    "card_view",     # 点开某张卡
    "search",        # 发起一次搜索（query 原样）
    "search_open",   # 从搜索结果点开了某一项
    "digest_view",   # 点开本场收据全量页（M1.5-6 收据展开率）
    "theme_view",    # 点开一个星座（M1.5-3）
)
REVISIT_KINDS = ("tree_view", "cards_view", "search_open")


def record(
    conn,
    kind: str,
    *,
    subject_id: int | None = None,
    session_id: int | None = None,
    message_id: int | None = None,
    node_id: int | None = None,
    card_id: int | None = None,
    query: str | None = None,
) -> int:
    if kind not in EVENT_KINDS:
        raise ValueError(f"未知事件：{kind}")
    with conn:
        return insert(
            conn,
            "ui_event",
            {
                "kind": kind,
                "subject_id": subject_id,
                "session_id": session_id,
                "message_id": message_id,
                "node_id": node_id,
                "card_id": card_id,
                "query": query,
                "created_at": utcnow(),
            },
        )


def _subject_clause(subject_id: int | None, column: str = "subject_id") -> tuple[str, tuple]:
    if subject_id is None:
        return "", ()
    return f" AND {column} = ?", (subject_id,)


def summary(conn, subject_id: int | None = None) -> dict:
    """使用信号。口径写在每一段注释里——这些数字是拿来做决定的，口径必须可复核。

    M1.5-6 退役了「确认率」：它衡量的是「用户愿不愿意处理队列」，
    不是「卡好不好」，而且被早期测试批次污染（调研 10-synthesis §8.1）。
    """
    clause, params = _subject_clause(subject_id)

    cards = db.one(
        conn,
        "SELECT COALESCE(SUM(status = 'active'), 0) AS active, "
        "       COALESCE(SUM(status = 'draft'), 0) AS draft, "
        "       COALESCE(SUM(status = 'deprecated'), 0) AS archived "
        "FROM card WHERE 1 = 1" + clause,
        params,
    ) or {}
    active = int(cards.get("active") or 0)
    draft = int(cards.get("draft") or 0)
    archived = int(cards.get("archived") or 0)
    total = active + draft

    # 归档率：分母是「曾经进过卡库的」（active + deprecated），不含 draft。
    # draft 从没进过卡库，把它算进分母会稀释这个数。
    accepted_total = active + archived
    archive_rate = round(archived / accepted_total, 4) if accepted_total else None

    # 收据展开率：有收据的会话里，有多少被真的点开过。
    # 分子只数有 digest_view 的**不同会话**，不数点击次数——点两次不等于两份收据。
    digest_sessions = int(
        scalar(conn, "SELECT COUNT(*) FROM session_digest WHERE 1 = 1" + clause, params, 0)
    )
    opened_sessions = int(
        scalar(
            conn,
            "SELECT COUNT(DISTINCT session_id) FROM ui_event "
            "WHERE kind = 'digest_view' AND session_id IS NOT NULL" + clause,
            params,
            0,
        )
    )
    digest_open_rate = (
        round(min(1.0, opened_sessions / digest_sessions), 4) if digest_sessions else None
    )

    marks = ",".join("?" for _ in REVISIT_KINDS)
    revisits = int(
        scalar(
            conn,
            f"SELECT COUNT(*) FROM ui_event WHERE kind IN ({marks})" + clause,
            (*REVISIT_KINDS, *params),
            0,
        )
    )
    searches = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'search'" + clause, params, 0)
    )
    search_opens = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'search_open'" + clause, params, 0)
    )
    digest_views = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'digest_view'" + clause, params, 0)
    )
    theme_views = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'theme_view'" + clause, params, 0)
    )
    subject_where = " AND o.subject_id = ?" if subject_id is not None else ""
    ten_sec = int(
        scalar(
            conn,
            f"""
            SELECT COUNT(*) FROM ui_event o
            WHERE o.kind = 'search_open' AND COALESCE(o.query, '') <> ''{subject_where}
              AND EXISTS (
                SELECT 1 FROM ui_event s
                WHERE s.kind = 'search'
                  AND s.query = o.query
                  AND COALESCE(s.subject_id, -1) = COALESCE(o.subject_id, -1)
                  AND s.created_at <= o.created_at
                  AND (julianday(o.created_at) - julianday(s.created_at)) * 86400.0 <= 10.0
              )
            """,
            (subject_id,) if subject_id is not None else (),
            0,
        )
    )
    return {
        "cards_active": active,
        "cards_draft": draft,
        "cards_archived": archived,
        "cards_total": total,
        "revisits": revisits,
        "searches": searches,
        "search_opens": search_opens,
        "ten_sec_recalls": ten_sec,
        "digest_views": digest_views,
        "theme_views": theme_views,
        "archive_rate": archive_rate,
        "archive_pct": f"{round(archive_rate * 100)}%" if archive_rate is not None else "—",
        "digest_open_rate": digest_open_rate,
        "digest_pct": f"{round(digest_open_rate * 100)}%" if digest_open_rate is not None else "—",
        "gate_uses": 0,   # M2 接 gate_log 后填；先留键，免得页面到处加 if
    }
