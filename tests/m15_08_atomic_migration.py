#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T8：迁移原子性——要么整份生效，要么整份回滚（终审 I5）。

背景：`db.migrate` 原先 `executescript(sql)` 与写 `schema_version` 分两步、无事务。
0007 混着 `ALTER TABLE … ADD COLUMN` 与 `RENAME`/`DROP`，中途失败会留下「改了一半、
版本号没记上」的库——重跑必炸在 duplicate column，库永久卡在 v6。

四个性质：
  ① 失败后没有残留的表/列，`schema_version` 也没新行；
  ② 失败后连接仍可用（没有卡在打开的事务里），把坏脚本换成好脚本能接着跑；
  ③ 真实 0007 中途失败的老库：原子化后不留半成品，换成完整 0007 能干净跑到 7；
  ④ 0003 的 `PRAGMA foreign_keys=OFF` 仍在事务外生效——否则 node_source 的
     material_id 会被 DROP TABLE 抹成 NULL（迁移包一层事务后最容易踩的回归）。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "app" / "migrations"

from app import db  # noqa: E402


def tables(conn) -> set[str]:
    return {row["name"] for row in db.rows(conn, "SELECT name FROM sqlite_master WHERE type='table'")}


def columns(conn, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def version(conn) -> int:
    return int(db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0))


settings = harness.temp_settings()
conn = db.connect(settings.db_path)
db.migrate(conn, MIGRATIONS)  # 先正常建到最新，后面的坏迁移才有 card 表可改
LATEST = max(int(p.name.split("_", 1)[0]) for p in MIGRATIONS.glob("*.sql"))
harness.check("基线库在最新版", version(conn) == LATEST, str(version(conn)))
before_tables = tables(conn)
before_cols = columns(conn, "card")

print("① 半成功的迁移必须整份回滚（表 + 列 + 版本号）")
bad_dir = harness.temp_dir() / "bad_migrations"
bad_dir.mkdir(parents=True, exist_ok=True)
(bad_dir / "0099_broken.sql").write_text(
    "CREATE TABLE atomic_probe (id INTEGER PRIMARY KEY, note TEXT);\n"
    "ALTER TABLE card ADD COLUMN atomic_probe_col TEXT;\n"
    "INSERT INTO definitely_missing_table(id) VALUES (1);\n",
    encoding="utf-8",
)
try:
    db.migrate(conn, bad_dir)
    harness.check("坏迁移抛出异常", False, "没有抛异常，迁移居然「成功」了")
except Exception as exc:  # noqa: BLE001 —— 这里只看库里残留
    harness.check("坏迁移抛出异常", True)
    print(f"      （异常原文：{type(exc).__name__}: {exc}）")

harness.check("失败后没有残留新表", "atomic_probe" not in tables(conn), str(sorted(tables(conn) - before_tables)))
harness.check(
    "失败后 card 没有残留新列", columns(conn, "card") == before_cols, str(sorted(columns(conn, "card") - before_cols))
)
harness.check("失败后 schema_version 没有 99", version(conn) == LATEST, str(version(conn)))
# 旧实现是「executescript 逐句自动提交」：走到这里上面两条「没残留」必红。

print("② 失败后连接仍可用，换好脚本能接着跑")
harness.check(
    "没有卡在打开的事务里",
    not conn.in_transaction and conn.execute("SELECT 1").fetchone() is not None,
    f"in_transaction={conn.in_transaction}",
)
(bad_dir / "0099_broken.sql").write_text("CREATE TABLE atomic_probe_ok (id INTEGER PRIMARY KEY);", encoding="utf-8")
ran = db.migrate(conn, bad_dir)
harness.check("重跑成功", any(name.startswith("0099") for name in ran), str(ran))
harness.check("新表已建", "atomic_probe_ok" in tables(conn), str(sorted(tables(conn))))
harness.check("版本已记到 99", version(conn) == 99, str(version(conn)))

print("③ 真实 0007 中途失败：不留半成品，换完整 0007 能跑到 7")
legacy = harness.temp_dir() / "legacy_migrations"
legacy.mkdir(parents=True, exist_ok=True)
for path in sorted(MIGRATIONS.glob("*.sql")):
    if not path.name.startswith("0007"):
        shutil.copy(path, legacy)
# 截断版 0007：只跑到第二条 ADD COLUMN 就炸（这正是旧实现「半完成」的现场）
truncated = (
    "ALTER TABLE card ADD COLUMN accepted_by TEXT;\n"
    "ALTER TABLE card ADD COLUMN accepted_at TEXT;\n"
    "INSERT INTO definitely_missing_table(id) VALUES (1);\n"
)
(legacy / "0007_consumption.sql").write_text(truncated, encoding="utf-8")

legacy_settings = harness.temp_settings()
half = db.connect(legacy_settings.db_path)
try:
    db.migrate(half, legacy)
    harness.check("截断版 0007 应当失败", False, "截断脚本没有抛异常")
except Exception:  # noqa: BLE001 —— 故障注入本来就该炸
    harness.check("截断版 0007 应当失败", True)
harness.check("干净跑到 v6（0007 失败前）", version(half) == 6, str(version(half)))
harness.check(
    "0007 中途失败后 card 没有半加的列",
    "accepted_by" not in columns(half, "card") and "accepted_at" not in columns(half, "card"),
    str(sorted(columns(half, "card"))),
)
harness.check(
    "失败后没有建出一半的新表",
    not ({"session_digest", "card_theme", "card_theme_link"} & tables(half)),
    str(sorted({"session_digest", "card_theme", "card_theme_link"} & tables(half))),
)
harness.check("失败后 ui_event 没被改名走", "ui_event" in tables(half) and "ui_event_old" not in tables(half))
harness.check("失败后版本仍是 6（与表结构同进同退）", version(half) == 6, str(version(half)))
# 旧实现在这里：accepted_by 已加、ui_event 已被 RENAME，版本仍是 6 → 上面两条必红。

# 把完整的「0007 及其后的迁移」放回去，重跑必须成功——原子性把库留在了可恢复的状态。
for path in sorted(MIGRATIONS.glob("*.sql")):
    if int(path.name.split("_", 1)[0]) >= 7:
        shutil.copy(path, legacy / path.name)
ran = db.migrate(half, legacy)
harness.check("换回完整 0007 后重跑成功", version(half) == LATEST, str(ran))
harness.check(
    "重跑后列齐了",
    {"accepted_by", "accepted_at"} <= columns(half, "card"),
    str(sorted(columns(half, "card"))),
)
harness.check(
    "重跑后三张新表都在",
    {"session_digest", "card_theme", "card_theme_link"} <= tables(half),
    str(sorted(tables(half))),
)
half.close()

print("④ 0003 的 PRAGMA 必须在事务外生效：node_source.material_id 不许被抹成 NULL")
fk_dir = harness.temp_dir() / "fk_migrations"
fk_dir.mkdir(parents=True, exist_ok=True)
for path in sorted(MIGRATIONS.glob("*.sql")):
    if path.name.split("_", 1)[0] in ("0001", "0002"):
        shutil.copy(path, fk_dir)
fk_settings = harness.temp_settings()
fk_conn = db.connect(fk_settings.db_path)
db.migrate(fk_conn, fk_dir)
harness.check("v2 就位（0003 未跑）", version(fk_conn) == 2, str(version(fk_conn)))
material_id = db.insert(fk_conn, "material", {"title": "老材料", "created_at": db.utcnow()})
subject_id = db.insert(fk_conn, "subject", {"slug": "fk", "name": "外键学科", "created_at": db.utcnow()})
node_id = db.insert(
    fk_conn,
    "node",
    {"subject_id": subject_id, "slug": "fk-probe", "title": "外键探针", "path": "", "created_at": db.utcnow(), "updated_at": db.utcnow()},
)
db.insert(fk_conn, "node_source", {"node_id": node_id, "material_id": material_id, "locator": "p.1", "created_at": db.utcnow()})
fk_conn.commit()
ran = db.migrate(fk_conn, MIGRATIONS)
harness.check("0003 到最后都跑了", version(fk_conn) == LATEST, str(ran))
harness.check(
    "node_source.material_id 还在（0003 重建表时没被 ON DELETE SET NULL 抹掉）",
    db.scalar(fk_conn, "SELECT COUNT(*) FROM node_source WHERE material_id = ?", (material_id,), 0) == 1,
    str(db.rows(fk_conn, "SELECT * FROM node_source")),
)
harness.check(
    "迁移结束后外键约束恢复 ON",
    int(fk_conn.execute("PRAGMA foreign_keys").fetchone()[0]) == 1,
    str(fk_conn.execute("PRAGMA foreign_keys").fetchone()[0]),
)
fk_conn.close()

conn.close()
raise SystemExit(harness.finish("M1.5-T8 迁移原子性"))
