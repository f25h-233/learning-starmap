#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从 09 号报告回填 card.short_title。

默认 dry-run；加 --apply 才写库。只填 short_title IS NULL 的卡，
不改 title，也不覆盖用户后来手工改过的值。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config, db

TABLE = ROOT / "docs" / "research" / "cognitive-load" / "09-title-rewrite.md"


def load_mapping() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or not cells[0].isdigit():
            continue
        full, short = cells[1], cells[2].strip("*").strip()
        if full and short:
            mapping[full] = short
    return mapping


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="真正写库")
    parser.add_argument("--config", default=str(ROOT / "config.local.toml"))
    args = parser.parse_args()

    settings = config.load_settings(args.config)
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    mapping = load_mapping()
    rows = db.rows(conn, "SELECT id, title FROM card WHERE short_title IS NULL")
    matched = [(int(r["id"]), r["title"], mapping[r["title"]]) for r in rows if r["title"] in mapping]

    print(f"db={settings.db_path}")
    print(f"映射={len(mapping)} 条；short_title 为空={len(rows)} 张；命中={len(matched)} 张")
    for cid, title, short in matched:
        print(f"  #{cid}  {short}  ← {title}")

    if not args.apply:
        print("dry-run：加 --apply 才写库")
        conn.close()
        return 0

    for cid, _, short in matched:
        conn.execute(
            "UPDATE card SET short_title = ?, updated_at = ? WHERE id = ? AND short_title IS NULL",
            (short, db.utcnow(), cid),
        )
    conn.commit()
    left = db.scalar(conn, "SELECT COUNT(*) FROM card WHERE short_title IS NULL", (), 0)
    print(f"已回填 {len(matched)} 张；仍为空 {left} 张（UI 会回退到完整 title）")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
