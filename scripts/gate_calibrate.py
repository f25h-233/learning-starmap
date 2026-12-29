"""闸门校准：对着真实库跑一遍，输出「谁会拦、谁不会、为什么」。

没有这个脚本，调阈值就等于盲调（schema 文档原话）。它同时是阈值调整的
**唯一依据** —— 不要凭感觉改 `STRICTNESS_LEVELS`。

答疑轮与教学轮不参与校准（它们本就不该过闸门）：样本按 `meta_json` 里的
`mode in ("qa", "teach")` 精确排除，NULL / 解析失败的行保留。

用法：
    python scripts/gate_calibrate.py                     # 当前档位
    python scripts/gate_calibrate.py --strictness tight  # 反事实
    python scripts/gate_calibrate.py --limit 300 --show pass
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, store                        # noqa: E402
from app.services import chatmode                # noqa: E402
from app.services import gate as gate_svc        # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(ROOT / "data" / "starmap.db"))
    parser.add_argument("--strictness", default=None,
                        choices=sorted(gate_svc.STRICTNESS_LEVELS))
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--show", default="block", choices=("block", "pass", "all"))
    parser.add_argument("--min-len", type=int, default=10)
    args = parser.parse_args()

    conn = db.connect(args.db)
    if args.strictness:
        store.set_config(conn, gate_svc.KEY_STRICTNESS, args.strictness)

    cfg, errors = gate_svc.load_config(conn)
    if errors:
        print(f"⚠️  配置非法：{errors}（已回落默认）", file=sys.stderr)
    print(f"档位={cfg.strictness}  节点覆盖≥{cfg.node_cover}  IDF≥{cfg.idf_floor}")
    print()

    msgs = store.rows(
        conn,
        "SELECT id, session_id, content, meta_json FROM message WHERE role = 'user' "
        "  AND length(content) >= ? ORDER BY id DESC LIMIT ?",
        (args.min_len, args.limit),
    )

    # 答疑轮不过闸门（`gate.bypass(conn, "qa_mode")`），拿它们重放 `decide()`
    # 会把「拦截率/原因分布」变成两类总体的混合物。用 json.loads + 精确键判断，
    # 不做 LIKE 子串匹配（json.dumps 的分隔符细节不可靠）。
    # NULL 或解析失败的行**保留**——宁可多算一条普通样本，也不静默丢数据。
    kept = []
    skipped = 0
    for msg in msgs:
        meta = None
        raw = msg["meta_json"]
        if raw:
            try:
                meta = json.loads(raw)
            except (TypeError, ValueError):
                meta = None
        # 绕过闸门的档位（答疑/教学）都不该进校准样本；名单从 chatmode 单点取。
        if isinstance(meta, dict) and meta.get("mode") in chatmode.BYPASS_REASON:
            skipped += 1
            continue
        kept.append(msg)
    msgs = kept

    blocked: list[tuple] = []
    reasons: dict[str, int] = {}
    per_session: dict[int, list[int]] = {}
    for msg in msgs:
        decision = gate_svc.decide(conn, int(msg["session_id"]), msg["content"])
        reasons[decision.reason] = reasons.get(decision.reason, 0) + 1
        bucket = per_session.setdefault(int(msg["session_id"]), [0, 0])
        bucket[1] += 1
        if decision.matched:
            bucket[0] += 1
            blocked.append((msg, decision))

    total = len(msgs)
    print(f"已跳过 {skipped} 条答疑/教学轮样本（mode=qa|teach）")
    print(f"样本 {total} 条，拦 {len(blocked)} 条 = "
          f"{(len(blocked) / total if total else 0):.1%}")
    print()
    print("原因分布：")
    for reason, count in sorted(reasons.items(), key=lambda kv: -kv[1]):
        print(f"  {reason:<22} {count:>4}")
    print()
    print("按会话（前 8 个，拦/总）：")
    for session_id, (b, n) in sorted(per_session.items(), key=lambda kv: -kv[1][1])[:8]:
        print(f"  session {session_id:<4} {b}/{n}")
    print()

    if args.show in ("block", "all"):
        print("=" * 70)
        print("被拦明细（人工核对误伤用）")
        print("=" * 70)
        for msg, decision in blocked:
            print(f"\n[{msg['content'][:60]!r}]")
            print(f"  节点 {decision.node_id}《{(decision.node_title or '')[:20]}》"
                  f" score={decision.score:.2f}")
            for card in decision.cards:
                title = card.get("short_title") or card.get("title") or ""
                print(f"    → #{card['id']} [{card.get('signal')}] "
                      f"trig={card.get('trigger_score')} {title[:26]}")

    if args.show in ("pass", "all"):
        print("=" * 70)
        print("放行明细")
        print("=" * 70)
        for msg in msgs:
            decision = gate_svc.decide(conn, int(msg["session_id"]), msg["content"])
            if not decision.matched:
                print(f"  [{decision.reason:<20}] {msg['content'][:52]!r}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
