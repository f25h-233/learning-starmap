"""本场学习记录（M1.6-10）：五段结构 + 预览 → 确认 → 保存两道门。

为什么另起一个模块而不是改 digest.py：
  `digest` 是「本场收据」——把卡压成 3–5 条可读线索，消费端用。
  `receipt` 是「学习记录」——把这一场**发生了什么**留下可复核的账。
  两者的口径源不同（digest 只收 active 卡；receipt 的路径来自 evidence 与 node）。

五段里有四段由代码算（模拟对标项目的「事实区不可改写」）：
  1. 目标与结果      目标、走到哪一步、几步通过几步跳过
  2. 学习路径        这一场碰过的知识树节点，按 node.path 排序
  3. 关键概念        这一场长出来且仍 active 的卡
  4. 踩过的坑        强信号卡 + 核查判过「不通过」的记录
  5. 证据            evidence 按 kind 计数
模型只写 `review` 与 `next`，且只进解释区。

两条不可动摇的纪律（写在这里，改代码前先读一遍）：
  * **事实区由代码写，模型在入参里没有任何字段能改写它。** `build()` 只从模型输出里
    取 `review` / `next` 两个键，其余键（包括模型自作主张给的 `facts`）一律视而不见——
    不是「过滤掉」，是**结构上就没有它的位置**：payload 的 facts 键直接来自
    `collect_facts()`，与模型返回值零交集。
  * **超上限报错，不静默截断。** 对标项目的教训是相反方向：它静默截断，于是收据里
    少了几张卡而用户不知道。这里 `ReceiptTooLarge` 是 ValueError 子类，路由把它映射
    成 413，用户看到的是「太大了，去归档几张」而不是一份缺斤少两的账。
"""

from __future__ import annotations

import json
from typing import Any

from .. import store
from ..config import Settings
from ..llm import complete_json
from . import digest as digest_svc
from . import tutor as tutor_svc

# 事实区上限：超了**报错**，不截断（宁可报错，不可截断事实）
MAX_FACT_LINES = 60
MAX_REVIEW_CHARS = 600
MAX_NEXT_ITEMS = 3


class ReceiptTooLarge(ValueError):
    """事实区超过上限。这是**错误**，不是降级条件。"""


def _active_cards(conn, session_id: int) -> list[dict]:
    """这一场长出来的、仍然 active 的卡。

    口径与 `digest._session_cards` 完全相同（都只认 active）。**不直接复用那个函数**：
    它是 digest 的私有实现，跨模块依赖私有函数会让两边口径各自漂移而无人察觉；
    这里刻意重写一份一模一样的 SQL，且两边都有测试钉住口径。
    """
    return store.rows(
        conn,
        "SELECT * FROM card WHERE session_id = ? AND status = 'active' ORDER BY id",
        (session_id,),
    )


def _session_cards(conn, session_id: int) -> list[dict]:
    """别名。保持 T10 正文与报告的上下文一致。"""
    return _active_cards(conn, session_id)


def _touched_nodes(conn, session_id: int) -> list[dict]:
    """这一场碰过的知识树节点 = 卡挂的节点 ∪ 核查记过账的节点。"""
    ids: set[int] = set()
    for card in _session_cards(conn, session_id):
        for node in store.card_nodes(conn, int(card["id"])):
            ids.add(int(node["id"]))
    for row in store.rows(
        conn,
        "SELECT DISTINCT node_id FROM evidence WHERE session_id = ? AND node_id IS NOT NULL",
        (session_id,),
    ):
        ids.add(int(row["node_id"]))
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    return store.rows(
        conn,
        f"SELECT id, title, slug, kind, summary FROM node WHERE id IN ({marks}) ORDER BY path",
        tuple(ids),
    )


def _evidence_counts(conn, session_id: int) -> dict[str, int]:
    rows = store.rows(
        conn,
        "SELECT kind, COUNT(*) AS n FROM evidence WHERE session_id = ? GROUP BY kind ORDER BY kind",
        (session_id,),
    )
    return {str(r["kind"]): int(r["n"]) for r in rows}


def _failures(conn, session_id: int) -> list[dict]:
    """踩过的坑：强信号卡 + 核查判过「不通过」的步骤。"""
    out: list[dict] = []
    for card in _session_cards(conn, session_id):
        if (card.get("signal") or "") in digest_svc.STRONG_SIGNALS:
            out.append({
                "kind": "card",
                "id": int(card["id"]),
                "text": card.get("short_title") or card.get("title"),
            })
    for row in store.rows(
        conn,
        "SELECT detail FROM evidence WHERE session_id = ? AND kind = 'tutor_verify' "
        "  AND grade = 0.0 ORDER BY id",
        (session_id,),
    ):
        try:
            detail = json.loads(row.get("detail") or "{}")
        except Exception:
            detail = {}
        if not isinstance(detail, dict):     # 历史数据里 detail 可能是 `[]` / 字符串
            detail = {}
        step = str(detail.get("step") or "")
        reason = str(detail.get("reason") or "")[:120]
        out.append({"kind": "verify", "id": None, "text": f"{step}：{reason}".strip("：")})
    return out


def collect_facts(conn, session_id: int) -> dict[str, Any]:
    """事实区。**全部由代码算**，模型没有字段能改这里面的任何一项。"""
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")
    state = tutor_svc.fold(conn, session_id)

    verdicts = [
        (tutor_svc.norm_verdict(e.get("verdict", "")), str(e.get("step") or ""))
        for e in tutor_svc.effective_events(state)
        if e.get("kind") == "verify"
    ]
    skipped = [str(e.get("step") or "") for e in tutor_svc.effective_events(state) if e.get("kind") == "skip"]

    facts = {
        "goal": state.goal or session.get("title") or "",
        "original_goal": state.original_goal,
        "phase": state.phase,
        "steps_total": state.total,
        "steps_at": state.current + 1 if state.total else 0,
        "passed": [step for verdict, step in verdicts if verdict == "通过"],
        "failed": [step for verdict, step in verdicts if verdict == "不通过"],
        "undecided": [step for verdict, step in verdicts if verdict == "无法判断"],
        "skipped": skipped,
        "nodes": [
            {"id": int(n["id"]), "title": n["title"], "slug": n["slug"], "kind": n["kind"]}
            for n in _touched_nodes(conn, session_id)
        ],
        "cards": [
            {"id": int(c["id"]), "title": c.get("short_title") or c.get("title"),
             "card_type": c.get("card_type"), "source_kind": c.get("source_kind")}
            for c in _session_cards(conn, session_id)
        ],
        "failures": _failures(conn, session_id),
        "evidence": _evidence_counts(conn, session_id),
    }
    lines = (
        len(facts["nodes"]) + len(facts["cards"]) + len(facts["failures"])
        + len(facts["passed"]) + len(facts["failed"]) + len(facts["undecided"]) + len(facts["skipped"])
    )
    if lines > MAX_FACT_LINES:
        raise ReceiptTooLarge(
            f"收据事实区超上限（{lines} 行 > {MAX_FACT_LINES}）。"
            "请先归档一部分卡，或者把这场的范围缩小——这里不做静默截断。"
        )
    return facts


def _redact_facts(facts: dict) -> tuple[dict, int]:
    """事实区也要过脱敏：卡标题里可能带着他贴的路径。"""
    total = 0
    clean = dict(facts)
    for key in ("goal", "original_goal"):
        if clean.get(key):
            clean[key], hits = tutor_svc.redact(str(clean[key]))
            total += hits
    for group in ("cards", "failures", "nodes"):
        items = []
        for item in clean.get(group) or []:
            text = str(item.get("title") or item.get("text") or "")
            new_text, hits = tutor_svc.redact(text)
            total += hits
            items.append({**item, "title": new_text} if "title" in item else {**item, "text": new_text})
        clean[group] = items
    return clean, total


def _prompt(facts: dict, mode: str) -> str:
    return (
        "下面是这一场已经发生的事实（由程序统计，不要改写、不要补充）。\n"
        f"目标：{facts['goal']}\n"
        f"步数：走到第 {facts['steps_at']}/{facts['steps_total']} 步；"
        f"通过 {len(facts['passed'])}、未通过 {len(facts['failed'])}、无法判断 {len(facts['undecided'])}、"
        f"跳过 {len(facts['skipped'])}\n"
        f"碰过的知识点：{'、'.join(n['title'] for n in facts['nodes']) or '（无）'}\n"
        f"关键概念：{'、'.join(c['title'] or '' for c in facts['cards']) or '（无）'}\n"
        f"踩过的坑：{'；'.join(f['text'] or '' for f in facts['failures']) or '（无）'}\n\n"
        "只写两样，用 JSON 回答：\n"
        '{"review": "三五句话复盘：这一场真正走通的是什么、卡在哪一步、为什么卡",\n'
        ' "next": ["下一步可以做什么（最多 3 条，每条一句话）"]}\n'
        f"模式：{mode}（new = 首次学，review = 复习）\n"
        "不许写他没做到的事，不许替他做题，不许给廉价鼓励。"
    )


def _validate(data: Any) -> None:
    if not isinstance(data, dict):
        raise ValueError("不是对象")


def build(conn, settings: Settings, session_id: int) -> dict:
    """生成预览版（`status='preview'`）。**不会直接变成已保存**。"""
    facts = collect_facts(conn, session_id)
    clean_facts, hits = _redact_facts(facts)
    session = store.get_session(conn, session_id)
    mode = digest_svc.get_mode(conn)
    review = ""
    next_items: list[dict] = []
    model = None
    try:
        data, result = complete_json(
            "digest",
            [{"role": "user", "content": _prompt(clean_facts, mode)}],
            settings,
            validate=_validate,
            # receipt 的 task 名也是 `digest`（共用路由），但它的提示词只要求
            # 五段短文字，预算刻意更小：用 `[llm].receipt` 这个独立旋钮，
            # 不跟着 `[llm].digest` 一起被调大。
            max_tokens=settings.token_budget("receipt"),
            temperature=0.3,
            conn=conn,
            session_id=session_id,
        )
        model = result.model
        # ⚠️ **先脱敏、再截断**（T9 ⑦b 同一条纪律，R57：修完一个立刻看它的近义表达）。
        # 反过来的话，跨过 600 边界的 key 只留半截，正则认不出半截 key——半截照样进库。
        # 脱敏只会把串**变短**（换成 `[密钥]` 这类标签），所以先脱后截不会突破上限。
        review, hits2 = tutor_svc.redact(str(data.get("review") or ""))
        hits += hits2
        review = review[:MAX_REVIEW_CHARS]
        raw_next = data.get("next")
        # 模型的 `next` 不是一个数组时（见过返回单个字符串的），按空处理。
        # 直接迭代字符串会把「把前提三条抄一遍」拆成三个单字条目。
        for item in (raw_next if isinstance(raw_next, list) else [])[:MAX_NEXT_ITEMS]:
            text, hits3 = tutor_svc.redact(str(item))
            hits += hits3
            next_items.append({"text": text[:200]})
    except Exception as exc:  # noqa: BLE001 —— 解释区失败不该毁掉事实区
        review = f"（解释区生成失败：{type(exc).__name__}）"

    payload = {
        "facts": clean_facts,
        "explain": {"review": review, "next": next_items},
        "meta": {
            "mode": mode,
            "redactions": hits,
            "model": model,
            "subject_id": session.get("subject_id") if session else None,
        },
    }
    store.save_receipt(conn, session_id, payload, status="preview", model=model)
    return {"ok": True, "status": "preview", **payload}


def confirm(conn, session_id: int) -> dict:
    """用户点了「确认保存」。**必须已有预览**，否则报错（不许自说自话保存）。"""
    row = store.get_receipt(conn, session_id)
    if row is None or row.get("status") != "preview":
        raise ValueError("还没有预览，先点「生成预览」。")
    store.save_receipt(conn, session_id, row["payload"], status="saved", model=row.get("model"))
    # R7：回给前端的形状与 `get()` 一致——**不把 `payload_json` 那份原始串也甩出去**。
    # brief 写的是 `{"ok": True, **(saved or {})}`（整行），那是同一份内容的两份副本。
    return {"ok": True, **(get(conn, session_id) or {})}


def get(conn, session_id: int) -> dict | None:
    row = store.get_receipt(conn, session_id)
    if row is None:
        return None
    # R7：`get_receipt` 同时带 `payload`（已解成 dict）与 `payload_json`（原始串）。
    # 只展开 payload，不把整行（含 payload_json）丢给前端——那是同一份内容的两个副本。
    return {
        "status": row["status"],
        "created_at": row.get("created_at"),
        "saved_at": row.get("saved_at"),
        "model": row.get("model"),
        **(row.get("payload") or {}),
    }
