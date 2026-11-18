"""本地嵌入（Ollama）+ sqlite-vec 向量表。

三条硬约束（设计文档 §5）：
  1. 嵌入在本地跑，默认 qwen3-embedding:0.6b；
  2. 向量表和模型名绑定——换模型必须重建全部向量，绝不混用两套向量空间
     （混用不会报错，只会让相似度静默变成垃圾，这是最坏的一种失败）；
  3. Ollama 不可用时**不是**换个小模型，而是整条路退化为 FTS5 关键词检索。

所以这里的每个函数在「没有嵌入」时都返回 None/False，调用方必须能接住。
"""

from __future__ import annotations

import struct
import time

import httpx

from . import db

DEFAULT_BASE = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3-embedding:0.6b"

_health_cache: tuple[float, bool] | None = None
_HEALTH_TTL = 30.0


def base_url(settings) -> str:
    return str(settings.embed_section.get("base_url", DEFAULT_BASE)).rstrip("/")


def model_name(settings) -> str:
    return str(settings.embed_section.get("model", DEFAULT_MODEL))


def _timeout(settings) -> float:
    return float(settings.embed_section.get("timeout", 60.0))


def available(settings) -> bool:
    """Ollama 装着、跑着、且模型已 pull。结果缓存 30 秒，避免每次检索都打一次。"""
    global _health_cache
    if not bool(settings.embed_section.get("enabled", True)):
        return False
    now = time.time()
    if _health_cache and now - _health_cache[0] < _HEALTH_TTL:
        return _health_cache[1]
    ok = False
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{base_url(settings)}/api/tags")
            resp.raise_for_status()
            names = {
                str(m.get("name", "")).strip().lower()
                for m in resp.json().get("models", [])
            }
            wanted = model_name(settings).strip().lower()
            if wanted in names:
                ok = True
            elif ":" not in wanted:
                # 配置没写 tag 时 Ollama 会落到 :latest，这时才允许按基名匹配。
                # 配置写了 tag 就必须精确匹配：qwen3-embedding:0.6b 不能用 :8b 冒充。
                ok = any(name.split(":", 1)[0] == wanted for name in names)
    except Exception:
        ok = False
    _health_cache = (now, ok)
    return ok


def reset_health_cache() -> None:
    """清空健康缓存：测试里启停假服务、或运行时改了 Ollama 地址时用。"""
    global _health_cache
    _health_cache = None


def _serialize(vec: list[float]) -> bytes:
    try:
        import sqlite_vec  # noqa: PLC0415

        return sqlite_vec.serialize_float32(vec)
    except Exception:
        return struct.pack(f"<{len(vec)}f", *vec)


def embed_texts(
    settings, texts: list[str], *, timeout: float | None = None
) -> list[list[float]] | None:
    """一批文本 → 一批向量。任何异常都返回 None（调用方走降级）。"""
    if not texts:
        return []
    if not available(settings):
        return None
    url = f"{base_url(settings)}/api/embed"
    payload = {"model": model_name(settings), "input": texts}
    try:
        with httpx.Client(timeout=timeout or _timeout(settings)) as client:
            resp = client.post(url, json=payload)
            if resp.status_code == 404:
                return _embed_one_by_one(settings, texts, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
        embeddings = data.get("embeddings")
        if not embeddings:
            return None
        return [[float(x) for x in vec] for vec in embeddings]
    except Exception:
        global _health_cache
        _health_cache = (time.time(), False)
        return None


def _embed_one_by_one(
    settings, texts: list[str], *, timeout: float | None = None
) -> list[list[float]] | None:
    """老版本 Ollama 只有 /api/embeddings，一次一条。"""
    out: list[list[float]] = []
    try:
        with httpx.Client(timeout=timeout or _timeout(settings)) as client:
            for text in texts:
                resp = client.post(
                    f"{base_url(settings)}/api/embeddings",
                    json={"model": model_name(settings), "prompt": text},
                )
                resp.raise_for_status()
                vec = resp.json().get("embedding")
                if not vec:
                    return None
                out.append([float(x) for x in vec])
        return out
    except Exception:
        return None


def ensure_space(conn, model: str, dim: int) -> tuple[int, str]:
    """取（或建）这个模型的向量表。同模型不同维度 = 配置错了，直接炸。"""
    row = conn.execute(
        "SELECT id, table_name FROM embedding_space WHERE model = ? AND dim = ?",
        (model, dim),
    ).fetchone()
    if row:
        return int(row["id"]), str(row["table_name"])

    other = conn.execute(
        "SELECT dim FROM embedding_space WHERE model = ? AND dim <> ?", (model, dim)
    ).fetchone()
    if other:
        raise RuntimeError(
            f"模型 {model} 已有 dim={other['dim']} 的向量空间，现在却给出 dim={dim}。"
            "换模型或换维度必须重建全部向量，不能混着存。"
        )

    cur = conn.execute(
        "INSERT INTO embedding_space(model, dim, table_name, created_at) VALUES (?,?,?,?)",
        (model, dim, "", db.utcnow()),
    )
    space_id = int(cur.lastrowid)
    table = f"vec_{space_id}"
    conn.execute(f'CREATE VIRTUAL TABLE "{table}" USING vec0(item_key TEXT PRIMARY KEY, embedding float[{dim}])')
    conn.execute("UPDATE embedding_space SET table_name = ? WHERE id = ?", (table, space_id))
    conn.commit()
    return space_id, table


def store_vector(conn, settings, key: str, vec: list[float]) -> bool:
    """item_key 形如 'card:12' / 'node:3' / 'message:44'。"""
    if not db.vec_available():
        return False
    try:
        model = model_name(settings)
        _space_id, table = ensure_space(conn, model, len(vec))
        blob = _serialize(vec)
        # vec0 不支持 INSERT OR REPLACE，只能先删后插（本机 v0.1.9 实测）
        conn.execute(f'DELETE FROM "{table}" WHERE item_key = ?', (key,))
        conn.execute(f'INSERT INTO "{table}"(item_key, embedding) VALUES (?,?)', (key, blob))
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        return False


def index_item(conn, settings, key: str, text: str, *, timeout: float | None = None) -> bool:
    vectors = embed_texts(settings, [text], timeout=timeout)
    if not vectors:
        return False
    return store_vector(conn, settings, key, vectors[0])


def remove_item(conn, settings, key: str) -> bool:
    """删掉一个向量。表不存在 / 向量不存在都算成功——调用方只关心「它以后不该被检到」。"""
    if not db.vec_available():
        return True
    try:
        model = model_name(settings)
        row = conn.execute(
            "SELECT table_name FROM embedding_space WHERE model = ? ORDER BY id DESC LIMIT 1",
            (model,),
        ).fetchone()
        if row is None:
            return True
        conn.execute(f'DELETE FROM "{row["table_name"]}" WHERE item_key = ?', (key,))
        conn.commit()
        return True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False


def search(conn, settings, query: str, k: int = 20) -> list[tuple[str, float]]:
    """返回 [(item_key, distance)]，距离越小越像。没有嵌入就返回空。"""
    if not db.vec_available():
        return []
    vectors = embed_texts(settings, [query])
    if not vectors:
        return []
    vec = vectors[0]
    model = model_name(settings)
    row = conn.execute(
        "SELECT table_name FROM embedding_space WHERE model = ? AND dim = ?",
        (model, len(vec)),
    ).fetchone()
    if not row:
        return []
    table = str(row["table_name"])
    try:
        cur = conn.execute(
            f'SELECT item_key, distance FROM "{table}" WHERE embedding MATCH ? AND k = ? ORDER BY distance',
            (_serialize(vec), int(k)),
        )
        return [(str(r["item_key"]), float(r["distance"])) for r in cur.fetchall()]
    except Exception:
        return []


def status(settings) -> dict:
    return {
        "enabled": bool(settings.embed_section.get("enabled", True)),
        "model": model_name(settings),
        "base_url": base_url(settings),
        "available": available(settings),
        "sqlite_vec": db.vec_available(),
    }
