#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Mfix-02：上游连接竞速、失败分类与失败记账。

守四条 2026-12-13 定下的不变量（都来自 odproxy 的真实教训与本机实测）：

  ① 竞速不放大超时 —— 一条黑洞地址 + 一条好地址，总耗时不超过竞速窗口，
     而不是「地址个数 × 超时」；
  ② 全部地址快速失败时立刻收场，不白等满超时；
  ③ 读超时**不重试**（prompt 已计价，重试=重复烧钱），连接阶段失败才重试；
  ④ 失败也要落账，且带上 connect_ms —— 否则用户报「连接超时」时库里查无此事。
"""

from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
from harness import check

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app import db, llm, transport  # noqa: E402
from app.config import Provider, Settings  # noqa: E402

conn_db = db.connect(harness.temp_dir() / "t.db")
db.migrate(conn_db)


def _pair() -> socket.socket:
    """造一条「已连接」的 socket，不碰网络。"""
    a, b = socket.socketpair()
    b.close()
    return a


print("① 竞速：一条黑洞地址不拖住好地址")
t0 = time.perf_counter()
sock, addr = transport._race(
    ["dead", "live"],
    3.0,
    lambda a: (time.sleep(2.5), (_ for _ in ()).throw(socket.timeout("blackhole")))
    if a == "dead"
    else _pair(),
)
elapsed = time.perf_counter() - t0
check("赢家是 live", addr == "live", str(addr))
check("耗时 < 1s（没有等黑洞地址）", elapsed < 1.0, f"{elapsed:.2f}s")
sock.close()

print("② 全部地址快速失败：立刻返回，不等满超时")
t0 = time.perf_counter()
try:
    transport._race(["a", "b"], 5.0, lambda a: (_ for _ in ()).throw(ConnectionRefusedError()))
    check("必须抛错", False)
except transport.httpcore.ConnectError as exc:
    check("抛 ConnectError", True)
    check("耗时 < 1s", time.perf_counter() - t0 < 1.0, f"{time.perf_counter()-t0:.2f}s")
    check("错误信息能看出是全地址失败", "连不上" in str(exc), str(exc)[:120])

print("③ 失败分类：连接阶段可重试，读超时不可")
check(
    "ConnectTimeout → 可重试",
    isinstance(llm._classify_transport_error(httpx.ConnectTimeout("t")), llm._Transient),
)
check(
    "ConnectError → 可重试",
    isinstance(llm._classify_transport_error(httpx.ConnectError("c")), llm._Transient),
)
check(
    "RemoteProtocolError（死连接）→ 可重试",
    isinstance(llm._classify_transport_error(httpx.RemoteProtocolError("r")), llm._Transient),
)
read_exc = llm._classify_transport_error(httpx.ReadTimeout("r"))
check("ReadTimeout → 不可重试", isinstance(read_exc, llm.LLMError) and not isinstance(read_exc, llm._Transient))
check("读超时的报错说明请求已发出", "已发出" in str(read_exc), str(read_exc)[:120])

print("④ 读超时不重试，且失败落账带 connect_ms")
srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen(4)
port = srv.getsockname()[1]


def acceptor() -> None:
    while True:
        try:
            client, _ = srv.accept()
        except OSError:
            return
        threading.Timer(20, client.close).start()


threading.Thread(target=acceptor, daemon=True).start()
prov = Provider(name="hang", kind="openai", base_url=f"http://127.0.0.1:{port}", timeout=1)
settings = Settings(raw={}, providers={"hang": prov}, task_models={"chat": ["hang:m"]})

before = db.scalar(conn_db, "SELECT COUNT(*) FROM llm_call", (), 0)
t0 = time.perf_counter()
try:
    llm.complete("chat", [{"role": "user", "content": "x"}], settings, conn=conn_db)
    check("必须失败", False)
except llm.LLMError:
    elapsed = time.perf_counter() - t0
    # 1s 读超时；若被错误地重试，会再加上 1.5s 退避 + 又一个 1s。
    check("总耗时 < 1.5s（没重试）", elapsed < 1.5, f"{elapsed:.2f}s")

rows = db.rows(conn_db, "SELECT * FROM llm_call WHERE id > ? ORDER BY id", (before,))
check("恰好落 1 行账（失败只记最后一次）", len(rows) == 1, str(len(rows)))
if rows:
    row = rows[0]
    check("status = error", row["status"] == "error", row["status"])
    check("connect_ms 有值（连上了才读超时）", row["connect_ms"] is not None, str(row["connect_ms"]))
    check("错误里写明是读超时", "已发出" in (row["error"] or ""), (row["error"] or "")[:120])

srv.close()
sys.exit(harness.finish("mfix_02 连接竞速与失败记账"))
