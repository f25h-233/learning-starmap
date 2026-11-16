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


def reconcile_stale(conn) -> dict | None:
    """进程重启后对账：上次的 queued/running 任务已经不可能在跑了。

    不做这一步，in-flight 守卫会让后续 POST 永远返回 started=False，
    只能手工清 app_config.embed_reindex（第一轮终审风险的落点）。

    仅在 GC16 单进程前提下成立；多 worker 会误杀别的进程正在跑的任务。
    """
    state = get_progress(conn)
    if state.get("status") not in ("queued", "running"):
        return None
    payload = {
        "status": "error",
        "error": "上次索引任务未完成（进程重启），可重新发起",
        "done": int(state.get("done") or 0),
        "failed": int(state.get("failed") or 0),
        "total": state.get("total"),
        "started_at": state.get("started_at"),
        "finished_at": db.utcnow(),
    }
    set_progress(conn, payload)
    return payload


def _live_keys(conn) -> set[str]:
    """当前还应该存在的向量键。略宽于 _items：active 但无文本的实体也会保留，避免误删。"""
    keys = {f"card:{row['id']}" for row in store.rows(conn, "SELECT id FROM card WHERE status = 'active'")}
    keys |= {f"node:{row['id']}" for row in store.rows(conn, "SELECT id FROM node WHERE status = 'active'")}
    keys |= {
        f"message:{row['id']}"
        for row in store.rows(
            conn,
            "SELECT id FROM message WHERE role IN ('user', 'assistant') "
            "AND TRIM(COALESCE(content, '')) <> ''",
        )
    }
    return keys


def prune_stale(conn, settings: Settings) -> int:
    """删掉指向已不存在实体的向量（删除的卡、退役的节点、删掉的消息）。

    换模型留下的旧空间不在这里处理：GC14 要求换模型重建全部向量，
    旧表只是历史包袱，删它需要用户明确动作。

    清理是尽力而为：查询/删除/commit 任何一步失败都只放弃本次清理
    （rollback 兜底后返回 0），绝不让索引结果背锅。
    """
    try:
        if not db.vec_available():
            return 0
        row = conn.execute(
            "SELECT table_name FROM embedding_space WHERE model = ? ORDER BY id DESC LIMIT 1",
            (embed.model_name(settings),),
        ).fetchone()
        if row is None:
            return 0
        table = str(row["table_name"])
        keys = [str(r["item_key"]) for r in conn.execute(f'SELECT item_key FROM "{table}"')]
        live = _live_keys(conn)
        stale = [key for key in keys if key not in live]
        for key in stale:
            conn.execute(f'DELETE FROM "{table}" WHERE item_key = ?', (key,))
        conn.commit()
        return len(stale)
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return 0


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

    try:
        pruned = prune_stale(conn, settings)
    except Exception:  # 清理失败不能毁掉索引结果
        pruned = 0
    payload = {
        "status": "done",
        "done": done,
        "failed": failed,
        "total": total,
        "pruned": pruned,
        "started_at": started_at,
        "finished_at": db.utcnow(),
    }
    set_progress(conn, payload)
    return payload
