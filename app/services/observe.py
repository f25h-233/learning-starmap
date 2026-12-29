"""最小埋点：谁在什么时候看了什么（spec §17.4 的三个数）。

和 evidence 分家的理由（spec D2）：evidence 是**评分事件**的语义，
「看了一眼」不是提取；把它混进去会让 GC7（grade IS NULL ≠ 0）失去判据。
所以这里是一张独立的轻表，只回答「有没有回看」「有没有在十秒内找回」。
"""

from __future__ import annotations

from .. import db
from ..db import insert, scalar, utcnow
from . import chatmode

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
    # 证据类 / 闸门日志**都没有 subject_id 列**（只有 session_id），所以这两族
    # 查询不能用 `_subject_clause`（它产出 `AND subject_id = ?`，直接拼会
    # `no such column`）。用**会话归属**过滤：学科 → 它的所有会话 → 那些会话的行。
    # ⚠️ 不许为了「让查询跑通」丢掉学科过滤——那会让侧栏显示全站数字。
    ev_clause, ev_params = (
        (" AND session_id IN (SELECT id FROM session WHERE subject_id = ?)", (subject_id,))
        if subject_id is not None else ("", ())
    )
    # 闸门使用次数：**由服务端在拦截那一刻写 gate_log**，不靠模型上报
    #（对标项目的教训：任何计数如果依赖模型主动调用，真实使用中会静默永不触发）。
    # 「放行」也是一次闸门使用：这个数回答的是「闸门有没有在跑」，不是「拦了几个」。
    # 绕过档位从 chatmode.BYPASS_REASON 取，不在这里写死字面量：
    # 加新档时只改那一处，这里自动跟上（同一条规则散在三层=霰弹式修改）。
    bypass = tuple(chatmode.BYPASS_REASON.values())
    gate_uses = int(scalar(
        conn,
        "SELECT COUNT(*) FROM gate_log WHERE COALESCE(reason, '') "
        f"NOT IN ({','.join('?' * len(bypass))})" + ev_clause,
        bypass + ev_params, 0))
    # 闸门分档：`gate_uses` 只数**真决策过的行**（排除绕过档位的留痕——
    # 那些轮根本没咨询过闸门）。新增两键回答「拦了几次」「其中多少次点了看卡」。
    gate_blocks = int(scalar(
        conn, "SELECT COUNT(*) FROM gate_log WHERE decision = 'block' AND 1 = 1" + ev_clause,
        ev_params, 0))
    gate_opens = int(scalar(
        conn, "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND 1 = 1" + ev_clause,
        ev_params, 0))
    # ⚠️ 这个比值只能当**上界**看，不能当准确率：点「直接看卡」不等于误伤
    #（用户可能就是想看，或者手滑）。真判据在 M3 的测验数据。
    gate_open_rate = (gate_opens / gate_blocks) if gate_blocks else None
    tutor_verifies = int(
        scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind = 'tutor_verify' AND 1 = 1" + ev_clause,
               ev_params, 0)
    )
    # ⚠️ 测验两数以**题目**计，不以 evidence 行计。unreadable（看不清）后重交会
    # 再写一条 evidence（T3 实测：追加式、不删旧行），按 evidence 计数会虚高——
    # 一个学生答了一题、重交一次，指标却说「答了 2 题」。
    # 学科过滤走 quiz → session：`quiz_item` 没有 subject_id（同 evidence 的老问题）。
    qz_clause, qz_params = (
        (" AND q.session_id IN (SELECT id FROM session WHERE subject_id = ?)", (subject_id,))
        if subject_id is not None else ("", ())
    )
    quiz_answered = int(scalar(
        conn, "SELECT COUNT(*) FROM quiz_item qi JOIN quiz q ON q.id = qi.quiz_id "
              "WHERE qi.evidence_id IS NOT NULL" + qz_clause, qz_params, 0))
    quiz_disputed = int(scalar(
        conn, "SELECT COUNT(*) FROM quiz_item qi JOIN quiz q ON q.id = qi.quiz_id "
              "WHERE qi.status = 'disputed'" + qz_clause, qz_params, 0))
    # GC7：`grade IS NULL` ≠ 0 分 ≠ 没通过。三态分开数，绝不把「无法判断」并进 fail
    #（那会让「模型诚实说不知道」看起来像「模型判错了」）。
    tutor_verdicts = {
        "pass": int(scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind = 'tutor_verify' "
                                 "AND grade = 1.0 AND 1 = 1" + ev_clause, ev_params, 0)),
        "fail": int(scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind = 'tutor_verify' "
                                 "AND grade = 0.0 AND 1 = 1" + ev_clause, ev_params, 0)),
        "undecided": int(scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind = 'tutor_verify' "
                                      "AND grade IS NULL AND 1 = 1" + ev_clause, ev_params, 0)),
    }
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
        "gate_uses": gate_uses,
        "gate_blocks": gate_blocks,
        "gate_opens": gate_opens,
        "gate_open_pct": (f"{round(gate_open_rate * 100)}%"
                          if gate_open_rate is not None else "—"),
        "tutor_verifies": tutor_verifies,
        "tutor_verdicts": tutor_verdicts,
        "quiz_answered": quiz_answered,
        "quiz_disputed": quiz_disputed,
    }
