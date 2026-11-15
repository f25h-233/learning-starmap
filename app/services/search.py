"""混合检索：sqlite-vec + FTS5(trigram)，RRF 融合。

为什么融合而不是二选一：
  * 关键词路对专有名词、公式符号准；向量路对「意思相近但用词不同」准。
  * RRF（Reciprocal Rank Fusion）只看名次不看分数，两个通道的分数尺度不同也能直接合。
    score = Σ 1 / (k + rank)，k 取 60 是原论文的默认值。

没有嵌入时（Ollama 没装/没跑）自动退化成纯关键词——这是设计里写死的降级路径，
不是「换个小嵌入模型」，因为那会产生第二套向量空间。
"""

from __future__ import annotations

from typing import Any, Sequence

from .. import embed, store
from ..config import Settings
from ..textutil import parse_tags

RRF_K = 60


def rrf_fuse(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


def _load_cards(conn, ids: Sequence[int]) -> dict[int, dict]:
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    found = store.rows(conn, f"SELECT * FROM card WHERE id IN ({marks})", ids)
    out = {}
    for card in found:
        card["tags"] = parse_tags(card.get("tags"))
        out[int(card["id"])] = card
    return out


def search_cards(
    conn,
    settings: Settings,
    query: str,
    *,
    subject_id: int | None = None,
    limit: int = 20,
    statuses: Sequence[str] = ("active",),
) -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    # trigram 索引不到 3 字以下的词，而「极限」「导数」正好是两个字的常客
    if len(query) < 3:
        return store.like_search_cards(
            conn, query, subject_id=subject_id, statuses=statuses, limit=limit
        )

    keyword_hits = [f"card:{rowid}" for rowid, _score in store.fts_search_cards(conn, query, limit * 3)]
    vector_hits = [
        key for key, _distance in embed.search(conn, settings, query, k=limit * 3) if key.startswith("card:")
    ]
    fused = rrf_fuse([keyword_hits, vector_hits])

    ids: list[int] = []
    for key, _score in fused:
        try:
            ids.append(int(key.split(":", 1)[1]))
        except (ValueError, IndexError):
            continue
    cards = _load_cards(conn, ids)

    out: list[dict] = []
    for card_id in ids:
        card = cards.get(card_id)
        if card is None:
            continue
        if subject_id is not None and card.get("subject_id") != subject_id:
            continue
        if statuses and card.get("status") not in statuses:
            continue
        out.append(card)
        if len(out) >= limit:
            break
    return out


def search_nodes(
    conn,
    settings: Settings,
    query: str,
    *,
    subject_id: int | None = None,
    limit: int = 20,
) -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    if len(query) < 3:
        return store.like_search_nodes(conn, query, subject_id=subject_id, limit=limit)

    keyword_hits = [f"node:{rowid}" for rowid, _score in store.fts_search_nodes(conn, query, limit * 3)]
    vector_hits = [
        key for key, _distance in embed.search(conn, settings, query, k=limit * 3) if key.startswith("node:")
    ]
    fused = rrf_fuse([keyword_hits, vector_hits])

    ids: list[int] = []
    for key, _score in fused:
        try:
            ids.append(int(key.split(":", 1)[1]))
        except (ValueError, IndexError):
            continue
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    params: list[Any] = list(ids)
    sql = f"SELECT * FROM node WHERE id IN ({marks}) AND status = 'active'"
    if subject_id is not None:
        sql += " AND subject_id = ?"
        params.append(subject_id)
    found = {int(row["id"]): row for row in store.rows(conn, sql, params)}
    return [found[i] for i in ids if i in found][:limit]


def search_all(conn, settings: Settings, query: str, *, subject_id: int | None = None, limit: int = 10) -> dict:
    return {
        "query": query,
        "cards": search_cards(conn, settings, query, subject_id=subject_id, limit=limit),
        "nodes": search_nodes(conn, settings, query, subject_id=subject_id, limit=limit),
    }
