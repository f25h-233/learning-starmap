"""SQLite 连接、迁移、时间与通用小工具。

为什么不用 ORM：这个项目的表关系不复杂，而 sqlite-vec 和 FTS5 都是虚表，
ORM 到头来还是得写裸 SQL。所以统一走 sqlite3 + 薄封装，少一层魔法。

连接策略：每个请求开一个连接（WAL 模式下读写可以并发），请求结束就关。
不要跨线程共享连接——FastAPI 的同步端点跑在线程池里。
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

_vec_available: bool | None = None


def utcnow() -> str:
    """统一时间格式：2026-11-15T03:40:04Z（UTC，可字典序排序）。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcnow_offset(hours: int) -> str:
    """与 utcnow 同格式的相对时间：撤销窗口、过期判断用它，避免回读时区。

    参数是「小时」而不是秒：本项目的两个时间窗口都是小时级（24h 撤销、14 天过期=336h），
    秒级精度对它们没有意义，而 int 参数不会出现 0.5 小时的歧义。
    """
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_vec_extension(conn: sqlite3.Connection) -> bool:
    """加载 sqlite-vec。装不上不报错——设计里嵌入本来就是可降级的一路。"""
    global _vec_available
    if _vec_available is False:
        return False
    try:
        import sqlite_vec  # noqa: PLC0415

        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        _vec_available = True
        return True
    except Exception:
        _vec_available = False
        return False


def vec_available() -> bool:
    return bool(_vec_available)


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False：FastAPI 的同步依赖和同步端点分别在不同线程池里跑，
    # 同一个请求的连接可能跨线程被用到。每个请求独占一个连接，不存在并发共享。
    conn = sqlite3.connect(str(path), timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    load_vec_extension(conn)
    return conn


def _sql_text(value: str) -> str:
    """把值包成 SQL 字面量。迁移脚本里要内嵌版本标记，参数绑定进不去 executescript。"""
    return "'" + str(value).replace("'", "''") + "'"


def migrate(conn: sqlite3.Connection, migrations_dir: str | Path = MIGRATIONS_DIR) -> list[str]:
    """按文件名前缀顺序执行 .sql，**每个迁移是一个原子单元**。

    脚本和 `schema_version` 标记写在同一个事务里：要么表结构与版本号一起生效，
    要么整份回滚。半执行的迁移比失败本身更糟——版本号没记上、表却改了一半，
    重跑必然炸在 `duplicate column`，库就永久卡在那一版（0007 正是 ADD COLUMN +
    RENAME/DROP 混排）。所以这里用 `executescript("BEGIN;…COMMIT;")` 显式包裹，
    出错先 `rollback()` 再抛。

    两个历史事实，别在别处当成「重跑安全」来用：

      1. 0004 / 0005 / 0006 / 0007 里有裸 `ALTER TABLE … ADD COLUMN`（没有
         `IF NOT EXISTS` 可以写），**手工重跑那一段一定会失败**。原子化保证的是
         「失败=整份回滚」，不是「同一份文件可以跑两次」。
      2. 0003 里 `PRAGMA foreign_keys = OFF/ON` 是给重建 material 表用的。PRAGMA
         在事务内是空操作，所以这里在事务外先真的关掉、跑完再恢复——否则
         `DROP TABLE material` 会把 node_source.material_id 抹成 NULL。
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
          version    INTEGER PRIMARY KEY,
          name       TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """
    )
    applied = {row["version"] for row in conn.execute("SELECT version FROM schema_version")}
    ran: list[str] = []
    for path in sorted(Path(migrations_dir).glob("*.sql")):
        prefix = path.name.split("_", 1)[0]
        if not prefix.isdigit():
            continue
        version = int(prefix)
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        # PRAGMA foreign_keys 在事务里不生效：要关就关在 BEGIN 之前，跑完（无论成败）恢复。
        toggles_fk = "foreign_keys" in sql.lower()
        if toggles_fk:
            conn.execute("PRAGMA foreign_keys = OFF")
        script = (
            "BEGIN;\n"
            + sql
            + "\n;\n"
            + "INSERT OR REPLACE INTO schema_version(version, name, applied_at) VALUES ({}, {}, {});\n".format(
                version, _sql_text(path.name), _sql_text(utcnow())
            )
            + "COMMIT;"
        )
        try:
            conn.executescript(script)
        except Exception:
            conn.rollback()
            raise
        finally:
            if toggles_fk:
                conn.execute("PRAGMA foreign_keys = ON")
        ran.append(path.name)
    return ran


# ── 查询小工具 ────────────────────────────────────────────────────────


def rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]


def one(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> dict | None:
    row = conn.execute(sql, tuple(params)).fetchone()
    return dict(row) if row is not None else None


def scalar(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = (), default: Any = None) -> Any:
    row = conn.execute(sql, tuple(params)).fetchone()
    return row[0] if row is not None else default


def insert(conn: sqlite3.Connection, table: str, values: dict[str, Any]) -> int:
    cols = ", ".join(f'"{k}"' for k in values)
    marks = ", ".join("?" for _ in values)
    cur = conn.execute(f'INSERT INTO "{table}" ({cols}) VALUES ({marks})', tuple(values.values()))
    return int(cur.lastrowid)


def update(conn: sqlite3.Connection, table: str, row_id: int, values: dict[str, Any]) -> None:
    if not values:
        return
    sets = ", ".join(f'"{k}" = ?' for k in values)
    conn.execute(
        f'UPDATE "{table}" SET {sets} WHERE id = ?',
        (*values.values(), row_id),
    )
