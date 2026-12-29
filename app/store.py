"""数据访问层：裸 SQL + 少量组装。

分成两半看：
  * 上面是「写」，全部走事务；
  * 下面是「读」，返回 dict 列表，模板和 API 直接吃。
业务判断不放在这里——这里只管数据库，放 services/ 去管规则。
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Sequence

from .db import insert, one, rows, scalar, utcnow, utcnow_offset
from .textutil import like_pattern, make_slug, norm_alias, parse_tags

# ══════════════════════════════════════════════════════════════════
# 学科
# ══════════════════════════════════════════════════════════════════


def ensure_subject(conn, slug: str, name: str, description: str | None = None) -> int:
    found = one(conn, "SELECT id FROM subject WHERE slug = ?", (slug,))
    if found:
        return int(found["id"])
    with conn:
        return insert(
            conn,
            "subject",
            {"slug": slug, "name": name, "description": description, "created_at": utcnow()},
        )


def list_subjects(conn) -> list[dict]:
    return rows(conn, "SELECT * FROM subject ORDER BY status = 'archived', id")


def get_subject(conn, ref: int | str) -> dict | None:
    """按 id（int / 十进制数字串）或 slug 查学科。

    ⚠️ 必须是 `isdecimal` 而不是 `isdigit`：`'²'.isdigit()` 是 True 而 `int('²')` 抛
    ValueError。`ref` 是**用户可控输入**——`/chat?subject=²` 的查询参数经
    `main.py:235` 直接进来，只按 `isdigit` 守卫会让**整个页面 500**。
    与 `tutor.py` 的 `node_id`/`step`、`materials.parse_page_spec` 是同一个病。
    """
    if isinstance(ref, int) or str(ref).isdecimal():
        return one(conn, "SELECT * FROM subject WHERE id = ?", (int(ref),))
    return one(conn, "SELECT * FROM subject WHERE slug = ?", (str(ref),))


# ══════════════════════════════════════════════════════════════════
# 节点
# ══════════════════════════════════════════════════════════════════


def _unique_slug(conn, subject_id: int, candidate: str) -> str:
    base = candidate
    n = 2
    while one(conn, "SELECT id FROM node WHERE subject_id = ? AND slug = ?", (subject_id, candidate)):
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def insert_node(
    conn,
    subject_id: int,
    title: str,
    *,
    parent_id: int | None = None,
    slug: str | None = None,
    kind: str = "leaf",
    summary: str | None = None,
    sort_order: int | None = None,
    origin: str = "skeleton",
) -> int:
    parent_path = ""
    parent_slug = ""
    depth = 0
    if parent_id is not None:
        parent = one(conn, "SELECT path, depth, slug FROM node WHERE id = ?", (parent_id,))
        if parent is None:
            raise ValueError(f"父节点不存在：{parent_id}")
        parent_path = str(parent["path"])
        parent_slug = str(parent["slug"])
        depth = int(parent["depth"]) + 1

    final_slug = _unique_slug(conn, subject_id, slug or make_slug(parent_slug, title))
    if sort_order is None:
        sort_order = int(
            scalar(
                conn,
                "SELECT COALESCE(MAX(sort_order), 0) + 1 FROM node WHERE subject_id = ? AND parent_id IS ?",
                (subject_id, parent_id),
                1,
            )
        )
    now = utcnow()
    node_id = insert(
        conn,
        "node",
        {
            "subject_id": subject_id,
            "parent_id": parent_id,
            "slug": final_slug,
            "title": title,
            "kind": kind,
            "summary": summary,
            "depth": depth,
            "path": "",
            "sort_order": sort_order,
            "status": "active",
            "origin": origin,
            "created_at": now,
            "updated_at": now,
        },
    )
    conn.execute("UPDATE node SET path = ? WHERE id = ?", (f"{parent_path}{node_id}/", node_id))
    return node_id


def add_alias(conn, node_id: int, alias: str, lang: str | None = None) -> None:
    norm = norm_alias(alias)
    if not norm:
        return
    try:
        conn.execute(
            "INSERT OR IGNORE INTO node_alias(node_id, alias, norm, lang, created_at) VALUES (?,?,?,?,?)",
            (node_id, alias.strip(), norm, lang, utcnow()),
        )
    except Exception:
        pass


def node_by_id(conn, node_id: int) -> dict | None:
    return one(conn, "SELECT * FROM node WHERE id = ?", (node_id,))


def node_by_slug(conn, subject_id: int, slug: str) -> dict | None:
    return one(conn, "SELECT * FROM node WHERE subject_id = ? AND slug = ?", (subject_id, slug))


def find_node_by_alias(conn, subject_id: int, text: str) -> dict | None:
    norm = norm_alias(text)
    if not norm:
        return None
    return one(
        conn,
        """
        SELECT n.* FROM node_alias a JOIN node n ON n.id = a.node_id
        WHERE n.subject_id = ? AND a.norm = ? AND n.status = 'active'
        LIMIT 1
        """,
        (subject_id, norm),
    )


def node_aliases(conn, node_id: int) -> list[str]:
    return [r["alias"] for r in rows(conn, "SELECT alias FROM node_alias WHERE node_id = ?", (node_id,))]


def leaf_nodes(conn, subject_id: int) -> list[dict]:
    return rows(
        conn,
        """
        SELECT * FROM node
        WHERE subject_id = ? AND status = 'active' AND kind IN ('leaf','inbox')
        ORDER BY path
        """,
        (subject_id,),
    )


def node_children(conn, parent_id: int | None, subject_id: int) -> list[dict]:
    return rows(
        conn,
        "SELECT * FROM node WHERE subject_id = ? AND parent_id IS ? AND status = 'active' "
        "ORDER BY sort_order, id",
        (subject_id, parent_id),
    )


def node_tree(conn, subject_id: int, include_retired: bool = False) -> list[dict]:
    """把扁平节点拼成嵌套结构，给模板用。"""
    sql = "SELECT * FROM node WHERE subject_id = ?"
    params: list[Any] = [subject_id]
    if not include_retired:
        sql += " AND status = 'active'"
    sql += " ORDER BY depth, sort_order, id"
    items = rows(conn, sql, params)
    nodes = {int(r["id"]): {**r, "children": []} for r in items}
    roots: list[dict] = []
    for item in items:
        node = nodes[int(item["id"])]
        parent_id = item["parent_id"]
        if parent_id is not None and int(parent_id) in nodes:
            nodes[int(parent_id)]["children"].append(node)
        else:
            roots.append(node)
    return roots


def node_ancestors(conn, node_id: int) -> list[dict]:
    node = node_by_id(conn, node_id)
    if node is None:
        return []
    ids = [int(p) for p in str(node["path"]).strip("/").split("/") if p]
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    found = {int(r["id"]): r for r in rows(conn, f"SELECT * FROM node WHERE id IN ({marks})", ids)}
    return [found[i] for i in ids if i in found]


def node_card_counts(conn, subject_id: int, statuses: Sequence[str] = ("active",)) -> dict[int, int]:
    if not statuses:
        return {}
    marks = ",".join("?" for _ in statuses)
    result = rows(
        conn,
        f"""
        SELECT cn.node_id AS node_id, COUNT(DISTINCT c.id) AS n
        FROM card_node cn
        JOIN card c  ON c.id = cn.card_id
        JOIN node nd ON nd.id = cn.node_id
        WHERE c.status IN ({marks}) AND nd.subject_id = ?
        GROUP BY cn.node_id
        """,
        (*statuses, subject_id),
    )
    return {int(r["node_id"]): int(r["n"]) for r in result}


def inbox_node(conn, subject_id: int) -> int:
    """归类失败时的收件箱。宁可挂到「未归类」也不静默挂错知识点。"""
    found = one(conn, "SELECT id FROM node WHERE subject_id = ? AND kind = 'inbox' LIMIT 1", (subject_id,))
    if found:
        return int(found["id"])
    with conn:
        return insert_node(
            conn,
            subject_id,
            "未归类",
            slug="inbox",
            kind="inbox",
            summary="抽卡时没能对上知识点的卡先放这里，回头手动归类。",
            origin="inbox",
        )


# ══════════════════════════════════════════════════════════════════
# 材料
# ══════════════════════════════════════════════════════════════════


def insert_material(conn, values: dict) -> int:
    payload = {
        "subject_id": values.get("subject_id"),
        "kind": values.get("kind", "other"),
        "title": values["title"],
        "filename": values.get("filename"),
        "mime": values.get("mime"),
        "size_bytes": values.get("size_bytes"),
        "sha256": values.get("sha256"),
        "status": values.get("status", "pending"),
        "parse_note": values.get("parse_note"),
        "text_path": values.get("text_path"),
        "text_chars": values.get("text_chars"),
        "page_count": values.get("page_count"),
        "created_at": utcnow(),
    }
    with conn:
        return insert(conn, "material", payload)


def update_material(conn, material_id: int, values: dict) -> None:
    if not values:
        return
    sets = ", ".join(f'"{k}" = ?' for k in values)
    with conn:
        conn.execute(f"UPDATE material SET {sets} WHERE id = ?", (*values.values(), material_id))


def get_material(conn, material_id: int) -> dict | None:
    return one(conn, "SELECT * FROM material WHERE id = ?", (material_id,))


def list_materials(conn, subject_id: int | None = None) -> list[dict]:
    if subject_id is None:
        return rows(conn, "SELECT * FROM material ORDER BY created_at DESC")
    return rows(
        conn,
        "SELECT * FROM material WHERE subject_id = ? ORDER BY created_at DESC",
        (subject_id,),
    )


def materials_by_ids(conn, ids: Iterable[int]) -> list[dict]:
    ids = [int(i) for i in ids]
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    return rows(conn, f"SELECT * FROM material WHERE id IN ({marks})", ids)


# ══════════════════════════════════════════════════════════════════
# 会话与消息
# ══════════════════════════════════════════════════════════════════


def create_session(
    conn,
    subject_id: int | None,
    *,
    title: str | None = None,
    source: str = "chat",
    model: str | None = None,
) -> int:
    now = utcnow()
    with conn:
        return insert(
            conn,
            "session",
            {
                "subject_id": subject_id,
                "title": title or "新会话",
                "source": source,
                "model": model,
                "created_at": now,
                "updated_at": now,
            },
        )


def get_session(conn, session_id: int) -> dict | None:
    return one(conn, "SELECT * FROM session WHERE id = ?", (session_id,))


def list_sessions(conn, subject_id: int | None = None, limit: int = 100) -> list[dict]:
    if subject_id is None:
        return rows(conn, "SELECT * FROM session WHERE archived = 0 ORDER BY updated_at DESC LIMIT ?", (limit,))
    return rows(
        conn,
        "SELECT * FROM session WHERE archived = 0 AND subject_id = ? ORDER BY updated_at DESC LIMIT ?",
        (subject_id, limit),
    )


def add_message(
    conn,
    session_id: int,
    role: str,
    content: str,
    *,
    parts: list[dict] | None = None,
    model: str | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    meta: dict | None = None,
) -> dict:
    seq = int(scalar(conn, "SELECT COALESCE(MAX(seq), 0) + 1 FROM message WHERE session_id = ?", (session_id,), 1))
    message_id = insert(
        conn,
        "message",
        {
            "session_id": session_id,
            "seq": seq,
            "role": role,
            "content": content,
            "parts_json": json.dumps(parts, ensure_ascii=False) if parts else None,
            "model": model,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "meta_json": json.dumps(meta, ensure_ascii=False) if meta else None,
            "created_at": utcnow(),
        },
    )
    conn.execute("UPDATE session SET updated_at = ? WHERE id = ?", (utcnow(), session_id))
    conn.commit()
    return one(conn, "SELECT * FROM message WHERE id = ?", (message_id,))  # type: ignore[return-value]


def list_messages(conn, session_id: int, limit: int | None = None) -> list[dict]:
    sql = "SELECT * FROM message WHERE session_id = ? ORDER BY seq"
    params: list[Any] = [session_id]
    if limit:
        sql += " DESC LIMIT ?"
        params.append(limit)
        result = rows(conn, sql, params)
        return list(reversed(result))
    return rows(conn, sql, params)


def last_turn(conn, session_id: int) -> list[dict]:
    """最后一段「用户问 + 助手答」，抽卡的最小输入。"""
    messages = list_messages(conn, session_id)
    if not messages:
        return []
    idx = None
    for i in range(len(messages) - 1, -1, -1):
        if messages[i]["role"] == "user":
            idx = i
            break
    if idx is None:
        return messages[-2:]
    return messages[idx:]


# ══════════════════════════════════════════════════════════════════
# 题目
# ══════════════════════════════════════════════════════════════════


def insert_problem(conn, values: dict) -> int:
    now = utcnow()
    payload = {
        "subject_id": values.get("subject_id"),
        "node_id": values.get("node_id"),
        "session_id": values.get("session_id"),
        "anchor_message_id": values.get("anchor_message_id"),
        "stem": values["stem"],
        "stuck": values.get("stuck"),
        "breakthrough": values.get("breakthrough"),
        "origin": values.get("origin", "session"),
        "image_path": values.get("image_path"),
        "rating": float(values.get("rating", 1200)),
        "created_at": now,
        "updated_at": now,
    }
    with conn:
        return insert(conn, "problem", payload)


# ══════════════════════════════════════════════════════════════════
# 卡
# ══════════════════════════════════════════════════════════════════

CARD_COLUMNS = (
    "subject_id",
    "card_type",
    "title",
    "short_title",
    "trigger_text",
    "action",
    "product",
    "layer",
    "failure",
    "intuition",
    "lineage",
    "boundary",
    "forces",
    "resulting_context",
    "tags",
    "source_kind",
    "source_quote",
    "source_quote_verified",   # M1.6-11：NULL 没校验 / 1 对上 / 0 对不上（编的）
    "source_role",
    "status",
    "outcome",
    "session_id",
    "message_id",
    "problem_id",
    "model",
    "signal",
    "value_score",
    "value_reason",
    "accepted_by",
    "accepted_at",
)


def insert_card(conn, values: dict) -> int:
    payload: dict[str, Any] = {k: values.get(k) for k in CARD_COLUMNS if k in values}
    payload["tags"] = json.dumps(parse_tags(values.get("tags")), ensure_ascii=False)
    payload.setdefault("source_kind", "borrowed")
    # M1.5-1：**调用方根本没传 status**时才默认自动收下（active + auto + accepted_at）。
    # 显式传 status 的调用方对自己的卡负责：传 'active' 不再被静默塞进 accepted_by='auto'
    #（那会把手工卡算进「自动收下」的统计与撤销窗口），传 'draft' 自然也没有收下记录。
    # 产品路径 `cards.extract_from_turn` 是显式传 accepted_by='auto' 的，不受影响。
    if "status" in values:
        payload["status"] = values.get("status")
    else:
        payload["status"] = "active"
        payload.setdefault("accepted_by", "auto")
        payload.setdefault("accepted_at", utcnow())
    now = utcnow()
    payload["created_at"] = now
    payload["updated_at"] = now
    return insert(conn, "card", payload)


def link_card_node(
    conn, card_id: int, node_id: int, *, role: str = "primary", origin: str = "ai", confidence: float | None = None
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO card_node(card_id, node_id, role, origin, confidence, created_at)
        VALUES (?,?,?,?,?,?)
        """,
        (card_id, node_id, role, origin, confidence, utcnow()),
    )


def set_card_status(conn, card_id: int, status: str) -> None:
    with conn:
        conn.execute("UPDATE card SET status = ?, updated_at = ? WHERE id = ?", (status, utcnow(), card_id))


def get_card(conn, card_id: int) -> dict | None:
    card = one(conn, "SELECT * FROM card WHERE id = ?", (card_id,))
    if card:
        card["tags"] = parse_tags(card.get("tags"))
    return card


def card_nodes(conn, card_id: int) -> list[dict]:
    return rows(
        conn,
        """
        SELECT cn.role, cn.origin, n.* FROM card_node cn
        JOIN node n ON n.id = cn.node_id
        WHERE cn.card_id = ?
        ORDER BY CASE cn.role WHEN 'primary' THEN 0 ELSE 1 END, n.path
        """,
        (card_id,),
    )


def node_cards(conn, node_id: int, statuses: Sequence[str] = ("active",)) -> list[dict]:
    if not statuses:
        return []
    marks = ",".join("?" for _ in statuses)
    result = rows(
        conn,
        f"""
        SELECT c.*, cn.role FROM card_node cn
        JOIN card c ON c.id = cn.card_id
        WHERE cn.node_id = ? AND c.status IN ({marks})
        ORDER BY CASE cn.role WHEN 'primary' THEN 0 ELSE 1 END, c.created_at DESC
        """,
        (node_id, *statuses),
    )
    for card in result:
        card["tags"] = parse_tags(card.get("tags"))
    return result


def session_cards(conn, session_id: int, statuses: Sequence[str] = ("draft",)) -> list[dict]:
    if not statuses:
        return []
    marks = ",".join("?" for _ in statuses)
    result = rows(
        conn,
        f"SELECT * FROM card WHERE session_id = ? AND status IN ({marks}) ORDER BY created_at DESC",
        (session_id, *statuses),
    )
    for card in result:
        card["tags"] = parse_tags(card.get("tags"))
    return result


def existing_card_titles(conn, subject_id: int, limit: int = 40) -> list[str]:
    return [
        r["title"]
        for r in rows(
            conn,
            "SELECT title FROM card WHERE subject_id = ? AND status IN ('active','draft') "
            "ORDER BY created_at DESC LIMIT ?",
            (subject_id, limit),
        )
    ]


def existing_card_briefs(conn, subject_id: int, limit: int = 40) -> list[dict]:
    """给抽卡提示词用的已有卡清单：标题 + 短句柄 + 信号 + 来源。

    只给标题时，模型判「和旧卡重复」几乎没有依据——它看不到旧卡讲的是哪一层。
    带上 short_title 与 source_kind，才能区分「同一件事换个说法」和「比旧卡多走了一步」，
    也才不会把学生自己的发现当成旧卡的重复而丢掉。
    """
    return rows(
        conn,
        "SELECT id, title, short_title, signal, source_kind FROM card "
        "WHERE subject_id = ? AND status IN ('active','draft') "
        "ORDER BY created_at DESC LIMIT ?",
        (subject_id, limit),
    )


def _card_where(
    *,
    subject_id: int | None = None,
    statuses: Sequence[str] | None = ("active",),
    node_id: int | None = None,
    dormant_days: int | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    # statuses=None 表示「不限状态」；空元组保持旧行为（不加状态条件）
    if statuses:
        clauses.append("c.status IN (" + ",".join("?" for _ in statuses) + ")")
        params.extend(statuses)
    if subject_id is not None:
        clauses.append("c.subject_id = ?")
        params.append(subject_id)
    if node_id is not None:
        clauses.append("c.id IN (SELECT card_id FROM card_node WHERE node_id = ?)")
        params.append(node_id)
    if dormant_days is not None:
        # 休眠：active 但最近 N 天没有任何「被用上」的痕迹。
        # 「用上」= 打开过这张卡（card_view），或者有带评分的证据。
        # 只数 card_view 不数 cards_view：翻阅整个卡库不等于用了某一张。
        cutoff = utcnow_offset(-24 * int(dormant_days))
        clauses.append(
            "c.status = 'active' AND c.created_at <= ? "
            "AND c.id NOT IN (SELECT card_id FROM ui_event WHERE kind = 'card_view' AND created_at > ? AND card_id IS NOT NULL) "
            "AND c.id NOT IN (SELECT card_id FROM evidence WHERE grade IS NOT NULL AND created_at > ? AND card_id IS NOT NULL)"
        )
        params.extend([cutoff, cutoff, cutoff])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def list_cards(
    conn,
    *,
    subject_id: int | None = None,
    statuses: Sequence[str] | None = ("active",),
    node_id: int | None = None,
    limit: int = 200,
    dormant_days: int | None = None,
) -> list[dict]:
    where, params = _card_where(
        subject_id=subject_id, statuses=statuses, node_id=node_id, dormant_days=dormant_days
    )
    params.append(limit)
    result = rows(conn, f"SELECT c.* FROM card c{where} ORDER BY c.created_at DESC LIMIT ?", params)
    for card in result:
        card["tags"] = parse_tags(card.get("tags"))
    return result


def update_card(conn, card_id: int, values: dict) -> None:
    allowed = {k: v for k, v in values.items() if k in CARD_COLUMNS}
    if "tags" in allowed:
        allowed["tags"] = json.dumps(parse_tags(allowed["tags"]), ensure_ascii=False)
    if not allowed:
        return
    allowed["updated_at"] = utcnow()
    sets = ", ".join(f'"{k}" = ?' for k in allowed)
    with conn:
        conn.execute(f"UPDATE card SET {sets} WHERE id = ?", (*allowed.values(), card_id))


# ══════════════════════════════════════════════════════════════════
# 证据
# ══════════════════════════════════════════════════════════════════


def add_evidence(
    conn,
    kind: str,
    *,
    card_id: int | None = None,
    problem_id: int | None = None,
    node_id: int | None = None,          # M1.6：核查落在哪个知识点上
    session_id: int | None = None,
    message_id: int | None = None,
    grade: float | None = None,
    grade_kind: str = "none",
    detail: str | None = None,
    source: str = "system",
) -> int:
    with conn:
        return insert(
            conn,
            "evidence",
            {
                "kind": kind,
                "card_id": card_id,
                "problem_id": problem_id,
                "node_id": node_id,
                "session_id": session_id,
                "message_id": message_id,
                "grade": grade,
                "grade_kind": grade_kind,
                "detail": detail,
                "source": source,
                "created_at": utcnow(),
            },
        )


def update_evidence_grade(conn, evidence_id: int, *, grade: float | None,
                          grade_kind: str) -> None:
    """复议专用：改写一条 evidence 的评分。**自带事务**。

    不能直接用 `db.update`：它不开事务（`db.py:164`），而复议要同时改
    `evidence` 与 `quiz_item` 两张表——两次独立提交会在半失败时留下
    「证据已撤、题目仍显示已判」的不一致。
    """
    with conn:
        conn.execute(
            "UPDATE evidence SET grade = ?, grade_kind = ? WHERE id = ?",
            (grade, grade_kind, evidence_id),
        )


# ══════════════════════════════════════════════════════════════════
# 测验（M3）
# ══════════════════════════════════════════════════════════════════

QUIZ_ITEM_WRITABLE = (
    "status", "answer_text", "answer_image", "grade", "judged_json",
    "answered_at", "evidence_id",
)


def insert_quiz(conn, values: dict) -> int:
    now = utcnow()
    payload = {
        "subject_id": values.get("subject_id"),
        "session_id": values.get("session_id"),
        "title": values.get("title"),
        "mode": values.get("mode", "practice"),
        "status": values.get("status", "active"),
        "created_at": now,
        "finished_at": values.get("finished_at"),
    }
    with conn:
        return insert(conn, "quiz", payload)


def get_quiz(conn, quiz_id: int) -> dict | None:
    return one(conn, "SELECT * FROM quiz WHERE id = ?", (quiz_id,))


def quiz_items(conn, quiz_id: int) -> list[dict]:
    return rows(
        conn,
        "SELECT * FROM quiz_item WHERE quiz_id = ? ORDER BY ord ASC, id ASC",
        (quiz_id,),
    )


def insert_quiz_item(conn, values: dict) -> int:
    payload = {
        "quiz_id": values["quiz_id"],
        "problem_id": values.get("problem_id"),
        "card_id": values.get("card_id"),
        "node_id": values.get("node_id"),
        "ord": int(values.get("ord", 0)),
        "rating": float(values.get("rating", 1200)),
        "status": values.get("status", "pending"),
        "answer_text": values.get("answer_text"),
        "answer_image": values.get("answer_image"),
        "grade": values.get("grade"),
        "judged_json": values.get("judged_json"),
        "evidence_id": values.get("evidence_id"),
        "created_at": utcnow(),
        "answered_at": values.get("answered_at"),
    }
    with conn:
        return insert(conn, "quiz_item", payload)


def update_quiz_item(conn, item_id: int, values: dict) -> None:
    """只写白名单列。测验状态机是产品路径，别的列不许被顺手改掉。"""
    allowed = {k: values[k] for k in QUIZ_ITEM_WRITABLE if k in values}
    if not allowed:
        return
    sets = ", ".join(f'"{k}" = ?' for k in allowed)
    with conn:
        conn.execute(
            f"UPDATE quiz_item SET {sets} WHERE id = ?", (*allowed.values(), item_id)
        )


def update_quiz_status(conn, quiz_id: int, status: str) -> None:
    with conn:
        if status == "done":
            conn.execute(
                "UPDATE quiz SET status = ?, finished_at = ? WHERE id = ?",
                (status, utcnow(), quiz_id),
            )
        else:
            conn.execute("UPDATE quiz SET status = ? WHERE id = ?", (status, quiz_id))


def problem_pool(
    conn, subject_id: int, *, after_id: int = 0, limit: int = 20
) -> list[dict]:
    """出题素材：已知知识点、非 inbox、节点还活着的 problem。

    **轮转**而不是每次重排：先取游标之后的；用完由调用方（`pick_sources`）
    用 `after_id=0` 再取一次并去重，从头绕。
    不做随机——随机在测试里不可预测，而「每次都是同一道题」的抱怨可以用游标解决。

    注意：游标是**过滤**（`p.id > ?`）而不是排序表达式。SQLite 里
    `ORDER BY (p.id > ?) ASC` 会把 FALSE（即游标行本身和更早的行）排在前面，
    语义正好反过来；而调用方要的是「这次的游标之后」这批。
    """
    return rows(
        conn,
        """
        SELECT p.*, n.title AS node_title, n.kind AS node_kind
        FROM problem p
        JOIN node n ON n.id = p.node_id
        WHERE p.subject_id = ?
          AND p.node_id IS NOT NULL
          AND p.origin <> 'quiz'
          AND n.status = 'active'
          AND n.kind <> 'inbox'
          AND p.id > ?
        ORDER BY p.id ASC
        LIMIT ?
        """,
        (subject_id, after_id, limit),
    )


# ══════════════════════════════════════════════════════════════════
# 检索：关键词那一路（FTS5 trigram）
# ══════════════════════════════════════════════════════════════════


def _fts_query_match(text: str) -> str:
    return '"' + (text or "").replace('"', '""') + '"'


def fts_search_cards(conn, query: str, limit: int = 20) -> list[tuple[int, float]]:
    if len((query or "").strip()) < 3:  # trigram 索引不到 3 字以下
        return []
    try:
        result = conn.execute(
            "SELECT rowid, bm25(card_fts) AS score FROM card_fts WHERE card_fts MATCH ? ORDER BY score LIMIT ?",
            (_fts_query_match(query), limit),
        ).fetchall()
    except Exception:
        return []
    return [(int(r["rowid"]), float(r["score"])) for r in result]


def fts_search_nodes(conn, query: str, limit: int = 20) -> list[tuple[int, float]]:
    if len((query or "").strip()) < 3:
        return []
    try:
        result = conn.execute(
            "SELECT rowid, bm25(node_fts) AS score FROM node_fts WHERE node_fts MATCH ? ORDER BY score LIMIT ?",
            (_fts_query_match(query), limit),
        ).fetchall()
    except Exception:
        return []
    return [(int(r["rowid"]), float(r["score"])) for r in result]


# ══════════════════════════════════════════════════════════════════
# 杂项
# ══════════════════════════════════════════════════════════════════


def get_config(conn, key: str, default: str | None = None) -> str | None:
    row = one(conn, "SELECT value FROM app_config WHERE key = ?", (key,))
    return row["value"] if row else default


def set_config(conn, key: str, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO app_config(key, value, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, value, utcnow()),
        )


def subject_stats(conn, subject_id: int) -> dict:
    return {
        "nodes": int(scalar(conn, "SELECT COUNT(*) FROM node WHERE subject_id = ? AND status = 'active'", (subject_id,), 0)),
        "leaves": int(
            scalar(
                conn,
                "SELECT COUNT(*) FROM node WHERE subject_id = ? AND status = 'active' AND kind IN ('leaf','inbox')",
                (subject_id,),
                0,
            )
        ),
        "cards": int(
            scalar(conn, "SELECT COUNT(*) FROM card WHERE subject_id = ? AND status = 'active'", (subject_id,), 0)
        ),
        "drafts": int(
            scalar(conn, "SELECT COUNT(*) FROM card WHERE subject_id = ? AND status = 'draft'", (subject_id,), 0)
        ),
        "sessions": int(scalar(conn, "SELECT COUNT(*) FROM session WHERE subject_id = ?", (subject_id,), 0)),
        "materials": int(scalar(conn, "SELECT COUNT(*) FROM material WHERE subject_id = ?", (subject_id,), 0)),
    }


# ── 短词兜底：FTS5 的 trigram 索引不到 3 字以下的词，中文两面夹击 ──────────
# 「极限」「导数」「积分」都是两个字，正是最常搜的词。这类查询走 LIKE。


def like_search_nodes(
    conn, query: str, *, subject_id: int | None = None, limit: int = 20
) -> list[dict]:
    q = (query or "").strip()
    if not q:
        return []
    pattern = like_pattern(q)
    sql = (
        "SELECT *, CASE WHEN title LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END AS _rank FROM node "
        "WHERE status = 'active' AND (title LIKE ? ESCAPE '\\' OR COALESCE(summary, '') LIKE ? ESCAPE '\\')"
    )
    params: list[Any] = [pattern, pattern, pattern]
    if subject_id is not None:
        sql += " AND subject_id = ?"
        params.append(subject_id)
    sql += " ORDER BY _rank, depth, sort_order, id LIMIT ?"
    params.append(limit)
    return rows(conn, sql, params)


def like_search_cards(
    conn,
    query: str,
    *,
    subject_id: int | None = None,
    statuses: Sequence[str] = ("active",),
    limit: int = 20,
) -> list[dict]:
    q = (query or "").strip()
    if not q or not statuses:
        return []
    pattern = like_pattern(q)
    marks = ",".join("?" for _ in statuses)
    sql = (
        "SELECT *, CASE WHEN title LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END AS _rank FROM card "
        f"WHERE status IN ({marks}) "
        "AND (title LIKE ? ESCAPE '\\' OR COALESCE(trigger_text, '') LIKE ? ESCAPE '\\' "
        "OR COALESCE(action, '') LIKE ? ESCAPE '\\' OR COALESCE(product, '') LIKE ? ESCAPE '\\')"
    )
    params: list[Any] = [pattern, *statuses, pattern, pattern, pattern, pattern]
    if subject_id is not None:
        sql += " AND subject_id = ?"
        params.append(subject_id)
    sql += " ORDER BY _rank, created_at DESC LIMIT ?"
    params.append(limit)
    result = rows(conn, sql, params)
    for card in result:
        card["tags"] = parse_tags(card.get("tags"))
    return result


def like_search_messages(
    conn, query: str, *, subject_id: int | None = None, limit: int = 20
) -> list[dict]:
    """消息级检索的关键词路（含两字中文）。

    单用户规模下 LIKE 足够：本机真实库 10 条消息单次 1.2ms；
    tests/m1_03_message_search.py 用 2000 条消息把「<100ms」钉住（spec O7 的数据）。
    """
    q = (query or "").strip()
    if not q:
        return []
    pattern = like_pattern(q)
    sql = (
        "SELECT m.id, m.session_id, m.seq, m.role, m.content, m.created_at, "
        "s.title AS session_title, s.subject_id "
        "FROM message m JOIN session s ON s.id = m.session_id "
        "WHERE m.role IN ('user', 'assistant') AND m.content LIKE ? ESCAPE '\\'"
    )
    params: list[Any] = [pattern]
    if subject_id is not None:
        sql += " AND s.subject_id = ?"
        params.append(subject_id)
    sql += " ORDER BY m.id DESC LIMIT ?"
    params.append(limit)
    return rows(conn, sql, params)


# ══════════════════════════════════════════════════════════════════
# 本场学习记录（session_receipt）：预览 → 确认 → 保存两道门
# ══════════════════════════════════════════════════════════════════


def save_receipt(
    conn,
    session_id: int,
    payload: dict,
    *,
    status: str = "preview",
    model: str | None = None,
) -> int:
    """写一份收据（同一场只有一份，写就覆盖）。

    两道门靠 status 表达：`preview` 是模型/代码生成但用户还没确认的版本，
    `saved` 是用户点过「确认保存」的版本。只有 saved 会出现在「已保存」列表里。

    **R5（T2 实测发现的真缺陷）：`saved_at` 只在 `status='saved'` 时写、永不清。**
    旧实现是 `saved_at = now if status == "saved" else None`，于是用户确认保存之后
    再点「生成预览」会把 `saved_at` 抹成 NULL，收据从「已保存」列表里消失——
    他没撤回、没归档，只是又看了一眼预览。收据的「保存过」是一次历史事实，
    不该被后来的预览改写。实现用 `COALESCE(?, saved_at)`：preview 传 NULL 保留旧值，
    saved 传 now 覆盖（重新确认时刷新保存时间）。
    """
    now = utcnow()
    saved_at = now if status == "saved" else None
    payload_json = json.dumps(payload, ensure_ascii=False)
    existing = one(conn, "SELECT id FROM session_receipt WHERE session_id = ?", (session_id,))
    if existing:
        with conn:
            conn.execute(
                "UPDATE session_receipt SET status = ?, payload_json = ?, model = ?, "
                "saved_at = COALESCE(?, saved_at) WHERE id = ?",
                (status, payload_json, model, saved_at, int(existing["id"])),
            )
        return int(existing["id"])
    with conn:
        return insert(
            conn,
            "session_receipt",
            {
                "session_id": session_id,
                "status": status,
                "payload_json": payload_json,
                "model": model,
                "created_at": now,
                "saved_at": saved_at,
            },
        )


def get_receipt(conn, session_id: int) -> dict | None:
    row = one(conn, "SELECT * FROM session_receipt WHERE session_id = ?", (session_id,))
    if row is None:
        return None
    try:
        row["payload"] = json.loads(row.get("payload_json") or "{}")
    except Exception:
        row["payload"] = {}
    return row


# ══════════════════════════════════════════════════════════════════
# 教学状态的投影（message.meta.tutor）：折叠只读最后一条
# ══════════════════════════════════════════════════════════════════


def latest_user_mode(conn, session_id: int) -> str | None:
    """这一场最近一条 user 消息上记的档位；没有返回 None。

    ⚠️ 只查 **user** 消息。`latest_tutor_meta` 用 `LIKE '%"tutor"%'` 子串匹配，
    把 `{"mode": "tutor"}` 写进 assistant meta 会让**值**里的 "tutor" 被误命中，
    水位线跳到没有教学状态的消息上 → 计划静默回 INIT。
    """
    row = one(
        conn,
        "SELECT meta_json FROM message WHERE session_id = ? AND role = 'user' "
        "  AND meta_json IS NOT NULL ORDER BY id DESC LIMIT 1",
        (session_id,),
    )
    if row is None:
        return None
    try:
        meta = json.loads(row.get("meta_json") or "{}")
    except Exception:
        return None
    mode = meta.get("mode") if isinstance(meta, dict) else None
    return mode if isinstance(mode, str) and mode else None


def latest_tutor_meta(conn, session_id: int) -> dict | None:
    """这一场最新一条带教学状态的消息。

    状态是**投影**、日志是真相源：每轮把整个 TutorState 写进 meta.tutor，
    下一轮读最后一条即得——O(1)，不随会话变长而变慢（spec M1.6-2 的增量折叠）。
    """
    row = one(
        conn,
        "SELECT id, meta_json FROM message "
        "WHERE session_id = ? AND role = 'assistant' "
        "  AND meta_json IS NOT NULL AND meta_json LIKE '%\"tutor\"%' "
        "ORDER BY id DESC LIMIT 1",
        (session_id,),
    )
    if row is None:
        return None
    try:
        meta = json.loads(row.get("meta_json") or "{}")
    except Exception:
        return None
    return {"message_id": int(row["id"]), "tutor": meta.get("tutor")}


def latest_gate_meta(conn, session_id: int) -> dict | None:
    """**上一条 assistant 消息**里有没有闸门记录（不是「最近一条带闸门的」）。

    ⚠️ 判据必须是「最后一条 assistant」而不是「最后一条带 gate 的」。
    后者会让闸门在首次拦截后永久失效：拦截(A,带gate) → 冷却放行一轮 →
    模型正常回答(B,不带gate) → 再问时查询跳过 B 又找到 A → 永远 cooldown。
    冷却的语义是「用户刚被拦过、这一轮得让他回应」，回应完就该解除。

    ⚠️ **不许用 `LIKE '%"gate"%'` 判「这条消息有没有闸门记录」。** 它与
    `latest_tutor_meta` 的子串匹配同型：实测 `{"route": {"gate": 0}}`、
    `{"keywords": ["gate"]}` 这类**嵌套键 / 数组值**都会被误命中（而写进
    值里的 `"gateway"` 反而不中——引号不闭）。取回 `meta_json` 后
    `json.loads` + 顶层键精确判断；解析失败或 JSON 不是对象都按
    「没有记录」处理。
    """
    row = one(
        conn,
        "SELECT id, meta_json FROM message "
        "WHERE session_id = ? AND role = 'assistant' "
        "ORDER BY id DESC LIMIT 1",
        (session_id,),
    )
    if row is None:
        return None
    try:
        meta = json.loads(row.get("meta_json") or "{}")
    except Exception:
        return None
    if not isinstance(meta, dict):
        return None
    gate = meta.get("gate")
    if not isinstance(gate, dict):
        return None
    return {"message_id": int(row["id"]), "gate": gate}
