#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""给历史上「恰好顶到上限」的回复补上截断标记。

2026-12-01 之前，聊天预算写死 4000 且不记录 finish_reason。真实库里因此留下了
几条断在半句的回复，它们在界面上和正常写完的回复长得一模一样——用户翻回去也
看不出哪句是断的。

本脚本只认**非常窄**的一类证据：`role='assistant'` 且 `tokens_out` 恰好等于
旧预算 4000。正常写完几乎不会刚好等于上限，所以误判概率很低；但仍然是启发式，
所以：
  * 默认 **--dry-run**，先给你看要改哪几条；
  * `--apply` 才写库，写之前自动备份；
  * 只**加** `truncated` / `max_tokens` / `finish_reason_backfill` 三个键，
    不动正文、不动其它 meta。

用法：
    .venv/Scripts/python.exe scripts/backfill_truncation.py            # 预览
    .venv/Scripts/python.exe scripts/backfill_truncation.py --apply    # 执行
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402

# 旧版聊天预算。只有「恰好等于它」才进候选——别把它做成可调参数，
# 换一个数字就会把「正常写完但很长」的回复误标成截断。
LEGACY_CHAT_BUDGET = 4000


def find_candidates(conn) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, session_id, tokens_out, content, meta_json
        FROM message
        WHERE role = 'assistant' AND tokens_out = ?
        ORDER BY id
        """,
        (LEGACY_CHAT_BUDGET,),
    ).fetchall()
    out: list[dict] = []
    for row in rows:
        meta = json.loads(row["meta_json"] or "{}")
        if meta.get("truncated"):
            continue  # 已经标过
        # 闸门消息没有 model、正文是模板文案，不可能是截断
        if meta.get("gate"):
            continue
        out.append(
            {
                "id": int(row["id"]),
                "session_id": int(row["session_id"]),
                "chars": len(row["content"] or ""),
                "empty": not (row["content"] or "").strip(),
                "tail": (row["content"] or "")[-60:].replace("\n", " "),
            }
        )
    return out


def apply_one(conn, message_id: int) -> None:
    row = conn.execute("SELECT meta_json FROM message WHERE id = ?", (message_id,)).fetchone()
    meta = json.loads((row["meta_json"] if row else "") or "{}")
    meta.update(
        {
            "truncated": True,
            "max_tokens": LEGACY_CHAT_BUDGET,
            "finish_reason_backfill": "tokens_out 恰好等于旧预算 4000（推断，非原始记录）",
        }
    )
    conn.execute(
        "UPDATE message SET meta_json = ? WHERE id = ?",
        (json.dumps(meta, ensure_ascii=False), message_id),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="真的写库（默认只预览）")
    args = parser.parse_args()

    from app.config import load_settings

    settings = load_settings()
    db_path = settings.db_path
    if not db_path.is_file():
        print(f"找不到数据库：{db_path}", file=sys.stderr)
        return 1

    conn = db.connect(db_path)
    try:
        candidates = find_candidates(conn)
        if not candidates:
            print("没有需要补标的回复。")
            return 0

        print(f"候选 {len(candidates)} 条（tokens_out 恰好 = {LEGACY_CHAT_BUDGET}）：")
        for item in candidates:
            mark = "【正文为空】" if item["empty"] else ""
            print(
                f"  #{item['id']:<4} 会话 {item['session_id']:<3} "
                f"{item['chars']:>5} 字符 {mark} 末尾：{item['tail']!r}"
            )

        if not args.apply:
            print("\n这是预览。加 --apply 才会写库（会先备份）。")
            return 0

        backup = db_path.with_name(db_path.name + ".bak-backfill-truncation")
        shutil.copy2(db_path, backup)
        print(f"\n已备份 → {backup}")

        with conn:
            for item in candidates:
                apply_one(conn, item["id"])
        print(f"已补标 {len(candidates)} 条。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
