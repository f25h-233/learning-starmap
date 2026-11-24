#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一键启动学习星图：检测旧进程 → 只杀本项目进程 → 起服务 → 等健康 → 开浏览器。

为什么不用 `taskkill /IM node.exe`：本机会误杀 claude-mem 的 hook 进程。
这里只按端口找到 PID，核对它是本项目的 `run.py`（命令行带项目路径，或进程链上有项目内的解释器），再 `taskkill /PID`。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load_port() -> int:
    from app.config import load_settings

    settings = load_settings()
    return int(settings.app_section.get("port", 8765))


def listener_pids(port: int) -> list[int]:
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        ).stdout
    except Exception:
        return []
    pids: list[int] = []
    pattern = re.compile(rf"^\s*TCP\s+\S+:{port}\s+\S+\s+LISTENING\s+(\d+)\s*$", re.I)
    for line in out.splitlines():
        match = pattern.match(line)
        if match:
            pid = int(match.group(1))
            if pid not in pids:
                pids.append(pid)
    return pids


def process_info(pid: int) -> dict:
    """一个进程的 CommandLine / ExecutablePath / ParentProcessId；拿不到就返回空字典。"""
    try:
        out = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}' | "
                "Select-Object ProcessId,ParentProcessId,CommandLine,ExecutablePath | "
                "ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        ).stdout.strip()
        if not out:
            return {}
        data = json.loads(out)
        if isinstance(data, list):
            data = data[0] if data else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def process_chain(pid: int, depth: int = 4) -> list[dict]:
    """沿父进程链往上收集。Windows 上 venv 的 python.exe 只是转发器：
    监听端口的常常是 venv 外的基座解释器，项目路径只出现在父进程身上。"""
    chain: list[dict] = []
    current = pid
    for _ in range(depth):
        info = process_info(current)
        if not info:
            break
        info["ProcessId"] = int(info.get("ProcessId") or current)
        chain.append(info)
        parent = int(info.get("ParentProcessId") or 0)
        if parent <= 4 or parent == current:
            break
        current = parent
    return chain


def is_ours(cmd: str, chain: list[dict] | None = None) -> bool:
    """端口占用者是不是本项目的 run.py。

    两条证据任一成立即可：
      1. 命令行里直接带着项目路径（bat/一键启动用绝对路径时走这条）；
      2. 命令行像 run.py 入口 + 进程链上有项目内的解释器（bat 用相对路径时走这条）。
    其余一律拒绝 —— 宁可让用户手动处理，也不误杀。
    """
    norm = (cmd or "").replace("/", "\\").lower()
    if "run.py" not in norm and "app.main" not in norm:
        return False
    root = str(ROOT).replace("/", "\\").lower()
    if "learning-starmap" in norm or root in norm:
        return True
    for info in chain or ():
        exe = str(info.get("ExecutablePath") or "").replace("/", "\\").lower()
        if exe == root or exe.startswith(root + "\\"):
            return True
    return False


def kill(pid: int) -> bool:
    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        return result.returncode == 0
    except Exception:
        return False


def wait_port_free(port: int, timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not listener_pids(port):
            return True
        time.sleep(0.3)
    return not listener_pids(port)


def health_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--dry-run", action="store_true", help="只检测并打印，不杀不起")
    args = parser.parse_args()

    port = load_port()
    print(f"学习星图 · 端口 {port} · 目录 {ROOT}")

    pids = listener_pids(port)
    if pids:
        for pid in pids:
            chain = process_chain(pid)
            cmd = str(chain[0].get("CommandLine") or "") if chain else ""
            print(f"端口 {port} 被 PID {pid} 占用：{cmd or '（拿不到命令行）'}")
            if not is_ours(cmd, chain):
                print("这不是本项目的 run.py / app.main 进程，拒绝杀它。请手动处理端口占用。")
                return 2
            if args.dry_run:
                print(f"[dry-run] 将执行 taskkill /PID {pid} /F")
                continue
            print(f"停止旧进程 PID {pid} …")
            if not kill(pid):
                print("杀进程失败（可能需要管理员权限）。")
                return 3
        if not args.dry_run and not wait_port_free(port):
            print("端口还没释放，终止。")
            return 4
    else:
        print("没有旧进程在跑。")

    if args.dry_run:
        print("[dry-run] 将启动 run.py")
        return 0

    python = sys.executable
    print(f"启动：{python} run.py")
    proc = subprocess.Popen([python, str(ROOT / "run.py")], cwd=str(ROOT))

    deadline = time.time() + 30
    browser_opened = False
    while time.time() < deadline:
        if proc.poll() is not None:
            print(f"服务进程退出了（exit {proc.returncode}）。")
            return proc.returncode or 1
        if health_ok(port):
            print(f"已就绪：http://127.0.0.1:{port}")
            if not args.no_browser and not browser_opened:
                webbrowser.open(f"http://127.0.0.1:{port}")
                browser_opened = True
            break
        time.sleep(0.5)
    else:
        print("健康检查 30 秒未通过，服务进程仍在跑；请查看上面的日志。")

    return proc.wait()


if __name__ == "__main__":
    raise SystemExit(main())
