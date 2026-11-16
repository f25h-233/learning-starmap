"""嵌入索引：卡片 / 节点 / 消息 → 向量表。可全量重建、可看进度。

为什么要有进度：首次全量索引在真实库上有上百个节点，逐个 embed 是分钟级；
不能做成一个「点了没反应」的长任务（spec §6.5 风险）。
进度存在 app_config.embed_reindex，UI 轮询 GET /api/embed/reindex。

失败语义：Ollama 掉线/模型没 pull 时**不是抛异常**，而是把状态置 error，
检索继续走关键词路（GC14 的退化路径）。
"""

from __future__ import annotations

import json

from .. import db, embed, store
from ..config import Settings
from .cards import card_embedding_text

REINDEX_KEY = "embed_reindex"
MAX_MESSAGE_CHARS = 4000


def get_progress(conn) -> dict:
    raw = store.get_config(conn, REINDEX_KEY)
    if not raw:
        return {"status": "idle"}
    try:
        return json.loads(raw)
    except Exception:
        return {"status": "idle"}


def set_progress(conn, payload: dict) -> None:
    store.set_config(conn, REINDEX_KEY, json.dumps(payload, ensure_ascii=False))


def _items(conn, subject_id: int | None) -> list[tuple[str, str]]:
    """待索引的 (item_key, text)。只收 active 卡、active 节点、非空 user/assistant 消息。"""
    items: list[tuple[str, str]] = []
    clause = " AND subject_id = ?" if subject_id is not None else ""
    params = (subject_id,) if subject_id is not None else ()

    for card in store.rows(conn, "SELECT * FROM card WHERE status = 'active'" + clause, params):
        text = card_embedding_text(card).strip()
        if text:
            items.append((f"card:{card['id']}", text))

    for node in store.rows(
        conn,
        "SELECT id, title, COALESCE(summary, '') AS summary FROM node "
        "WHERE status = 'active'" + clause,
        params,
    ):
        text = f"{node['title']} {node['summary']}".strip()
        if text:
            items.append((f"node:{node['id']}", text))

    if subject_id is None:
        messages = store.rows(
            conn,
            "SELECT id, content FROM message WHERE role IN ('user', 'assistant') "
            "AND TRIM(COALESCE(content, '')) <> ''",
        )
    else:
        messages = store.rows(
            conn,
            "SELECT m.id, m.content FROM message m JOIN session s ON s.id = m.session_id "
            "WHERE m.role IN ('user', 'assistant') "
            "AND TRIM(COALESCE(m.content, '')) <> '' AND s.subject_id = ?",
            (subject_id,),
        )
    for message in messages:
        content = (message.get("content") or "").strip()[:MAX_MESSAGE_CHARS]
        if content:
            items.append((f"message:{message['id']}", content))
    return items


def index_message(conn, settings: Settings, message: dict) -> bool:
    """聊天落库后的增量索引（M1-T8 调用）。失败不影响聊天。"""
    try:
        content = (message.get("content") or "").strip()[:MAX_MESSAGE_CHARS]
        if not content:
            return False
        return embed.index_item(
            conn, settings, f"message:{message['id']}", content, timeout=5.0
        )
    except Exception:
        return False


def reindex_all(
    conn, settings: Settings, subject_id: int | None = None, batch_size: int = 16
) -> dict:
    if not embed.available(settings):
        payload = {
            "status": "error",
            "error": "Ollama 不可用：先安装并运行 Ollama，再 ollama pull 配置里的嵌入模型",
            "done": 0,
            "failed": 0,
            "total": None,
            "finished_at": db.utcnow(),
        }
        set_progress(conn, payload)
        return payload
    if not db.vec_available():
        payload = {
            "status": "error",
            "error": "sqlite-vec 扩展不可用，无法写向量表",
            "done": 0,
            "failed": 0,
            "total": None,
            "finished_at": db.utcnow(),
        }
        set_progress(conn, payload)
        return payload

    items = _items(conn, subject_id)
    total = len(items)
    started_at = db.utcnow()
    done = 0
    failed = 0
    set_progress(
        conn,
        {"status": "running", "done": 0, "failed": 0, "total": total, "started_at": started_at},
    )
    for start in range(0, total, max(1, batch_size)):
        batch = items[start : start + batch_size]
        vectors = embed.embed_texts(settings, [text for _key, text in batch])
        if vectors is None:
            payload = {
                "status": "error",
                "error": "嵌入调用失败（Ollama 掉线或模型未 pull）",
                "done": done,
                "failed": failed,
                "total": total,
                "started_at": started_at,
                "finished_at": db.utcnow(),
            }
            set_progress(conn, payload)
            return payload
        for (key, _text), vector in zip(batch, vectors):
            if embed.store_vector(conn, settings, key, vector):
                done += 1
            else:
                failed += 1
        set_progress(
            conn,
            {
                "status": "running",
                "done": done,
                "failed": failed,
                "total": total,
                "started_at": started_at,
            },
        )

    if done == 0 and failed > 0:
        payload = {
            "status": "error",
            "error": "所有条目写入向量表失败（检查嵌入维度/模型配置）",
            "done": done,
            "failed": failed,
            "total": total,
            "started_at": started_at,
            "finished_at": db.utcnow(),
        }
        set_progress(conn, payload)
        return payload

    payload = {
        "status": "done",
        "done": done,
        "failed": failed,
        "total": total,
        "started_at": started_at,
        "finished_at": db.utcnow(),
    }
    set_progress(conn, payload)
    return payload
