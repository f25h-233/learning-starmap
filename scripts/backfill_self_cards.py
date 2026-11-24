#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""回填历史会话里被丢掉的学生自悟。

背景（2026-11-24）：旧版抽卡会把学生明说过「我自己发现了 / 我注意到了」的那段内容，
以「与已有卡重复」为由丢掉。会话 14 第 88–91 条就是活证据（学生发现了「把定理结论
代回原式」这条通法，抽出来的是两张 borrowed 卡）。修好提示词之后，**只有新对话**受益；
老会话要单独捞一遍。

做法：扫每个会话里带自悟标记的用户消息，按「前后各一句」切窗口，逐窗走
`extract_from_turn(..., self_only=True)`（只认 source_kind='self'，不抽别的）。

默认 dry-run 只打印；`--apply` 才写库。`--session N` 只看一个会话。

    .venv\\Scripts\\python.exe scripts/backfill_self_cards.py --session 14
    .venv\\Scripts\\python.exe scripts/backfill_self_cards.py --session 14 --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config, db, store  # noqa: E402
from app.services import cards as cards_svc  # noqa: E402


def windows(messages: list[dict]) -> list[list[dict]]:
    """每条「带自悟标记的用户消息」前后各带一条，作为一次抽卡的输入。"""
    out: list[list[dict]] = []
    for index, message in enumerate(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content") or ""
        if not any(marker in content for marker in cards_svc.SELF_CLAIM_MARKERS):
            continue
        lo = max(0, index - 1)
        hi = min(len(messages), index + 2)
        out.append(messages[lo:hi])
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="真正抽卡并写库（会花 token）")
    parser.add_argument("--session", type=int, default=None, help="只处理这个会话")
    parser.add_argument("--config", default=str(ROOT / "config.local.toml"))
    args = parser.parse_args()

    settings = config.load_settings(args.config)
    conn = db.connect(settings.db_path)
    db.migrate(conn)

    if args.session is not None:
        session_ids = [args.session]
    else:
        session_ids = [
            int(row["id"])
            for row in db.rows(conn, "SELECT id FROM session ORDER BY id")
        ]

    total_found = 0
    total_made = 0
    for session_id in session_ids:
        session = store.get_session(conn, session_id)
        if session is None:
            print(f"会话 {session_id}：不存在，跳过")
            continue
        messages = store.list_messages(conn, session_id)
        wins = windows(messages)
        if not wins:
            continue
        print(f"\n会话 {session_id}《{session.get('title') or '未命名'}》：{len(wins)} 个自悟窗口")
        for turn in wins:
            head = (turn[1] if len(turn) > 1 else turn[0]).get("content") or ""
            print(f"  · 原话：{head.strip()[:60]}")
            total_found += 1
            if not args.apply:
                continue
            try:
                result = cards_svc.extract_from_turn(
                    conn, settings, session_id, messages=turn, force=True, self_only=True
                )
            except Exception as exc:  # noqa: BLE001 —— 一个窗口失败不该中断整轮回填
                print(f"    失败：{exc}")
                continue
            made = result.get("cards") or []
            total_made += len(made)
            if not made:
                print("    → 没抽出来（模型判为无可操作内容）")
            for card in made:
                print(f"    → #{card['id']} {card['title']} [{card.get('short_title')}]")

    print()
    if not args.apply:
        print(f"dry-run：命中 {total_found} 个自悟窗口。加 --apply 才真去抽（会花 token）")
    else:
        print(f"回填完成：命中 {total_found} 个窗口，新增 {total_made} 张「我悟的」卡")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
