#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""体检已有卡：短句柄读不懂 / 过于原子化的候选。

只做两件事，都不改卡的内容：

1. **短句柄**：按 `cards.clean_short_title` 的同一把尺子复核。不合格的句柄
   （「分拣定理条件」这种抽象动词、或长成一整句的）清空 → 列表回退显示完整
   title。完整 claim 一定看得懂，比留一个读不懂的标签强。
2. **过原子化**：列出「触发写得又长又具体、动作只有一步」的卡，供人工判断要不要
   合并。这只是名单，不自动动。

默认 dry-run；`--apply` 才写库（只清 short_title，不碰 title/正文）。

    .venv\\Scripts\\python.exe scripts/audit_card_quality.py
    .venv\\Scripts\\python.exe scripts/audit_card_quality.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config, db  # noqa: E402
from app.services import cards as cards_svc  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="真正清空不合格的 short_title")
    parser.add_argument("--config", default=str(ROOT / "config.local.toml"))
    args = parser.parse_args()

    settings = config.load_settings(args.config)
    conn = db.connect(settings.db_path)
    db.migrate(conn)

    rows = db.rows(
        conn,
        "SELECT id, title, short_title, trigger_text, action, status FROM card "
        "WHERE status IN ('active','draft') ORDER BY id",
    )

    bad: list[dict] = []
    atom: list[dict] = []
    for row in rows:
        handle = row.get("short_title")
        if handle and cards_svc.clean_short_title(handle) is None:
            bad.append(row)
        trigger = (row.get("trigger_text") or "").strip()
        action = (row.get("action") or "").strip()
        # 触发很长（>40 字）而动作很短（<20 字）= 这条经验绑在某道题的具体条件上
        if len(trigger) > 40 and action and len(action) < 20:
            atom.append(row)

    print(f"库：{settings.db_path}")
    print(f"在用的卡：{len(rows)} 张")
    print()
    print(f"① 短句柄读不懂（会被清空，列表回退显示完整标题）：{len(bad)} 张")
    for row in bad:
        print(f"  #{row['id']}  [{row['short_title']}]  ← {row['title'][:44]}")
    print()
    print(f"② 过原子化候选（长触发 + 一步动作，人工判断要不要合并）：{len(atom)} 张")
    for row in atom:
        print(f"  #{row['id']}  {row['short_title'] or row['title'][:22]}")
        print(f"      触发：{row['trigger_text'][:70]}")
        print(f"      动作：{row['action'][:70]}")

    if not args.apply:
        print()
        print("dry-run：加 --apply 才清空 ①，②永远只是名单")
        conn.close()
        return 0

    for row in bad:
        conn.execute(
            "UPDATE card SET short_title = NULL, updated_at = ? WHERE id = ? AND short_title = ?",
            (db.utcnow(), row["id"], row["short_title"]),
        )
    conn.commit()
    left = db.scalar(conn, "SELECT COUNT(*) FROM card WHERE short_title IS NOT NULL", (), 0)
    print()
    print(f"已清空 {len(bad)} 张的短句柄；仍有句柄 {left} 张（UI 缺省回退完整 title）")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
