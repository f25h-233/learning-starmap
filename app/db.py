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


def migrate(conn: sqlite3.Connection, migrations_dir: str | Path = MIGRATIONS_DIR) -> list[str]:
    """按文件名前缀顺序执行 .sql。所有 DDL 都写了 IF NOT EXISTS，重跑是安全的。"""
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
        conn.executescript(path.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT OR REPLACE INTO schema_version(version, name, applied_at) VALUES (?,?,?)",
            (version, path.name, utcnow()),
        )
        conn.commit()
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
