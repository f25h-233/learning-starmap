#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把一个**已经准备好的源码目录**打成便携发行版。

这个脚本只做打包，不做导出。源码目录由调用方保证是干净的
（通常是 `git archive <commit> | tar -x -C build_src` 出来的），
脚本内部**绝不**回头去读工作区的 app/ —— 那正是新旧参半的来源。

用法：
    python scripts/pack_release.py --src build_src
    python scripts/pack_release.py --src build_src --skip-download --no-zip
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

PY_VERSION = "3.14.6"
PY_URL = f"https://mirrors.huaweicloud.com/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip"
CACHE = ROOT / ".cache" / "release"
OUT_NAME = "学习星图-发行版"

SUBJECTS = [
    {"slug": "shufen", "name": "数学分析",
     "description": "华东师范大学《数学分析》的知识体系",
     "toc": "data/imports/shufen-toc.md"},
    {"slug": "cpp", "name": "C++",
     "description": "C++ 程序设计的知识体系",
     "toc": "data/imports/cpp-toc.md"},
]

COPY_DIRS = ["app", "templates", "static"]
COPY_FILES = ["run.py", "requirements.txt"]


def log(msg: str) -> None:
    print(f"[pack] {msg}")


def ensure_portable_python(skip_download: bool) -> Path:
    target = CACHE / f"python-{PY_VERSION}-embed-amd64"
    if (target / "python.exe").is_file():
        log(f"复用便携 Python：{target}")
        return target
    if skip_download:
        raise SystemExit(f"缓存里没有便携 Python：{target}")
    CACHE.mkdir(parents=True, exist_ok=True)
    archive = CACHE / f"python-{PY_VERSION}-embed-amd64.zip"
    if not archive.is_file():
        log(f"下载便携 Python {PY_VERSION} …")
        with urllib.request.urlopen(PY_URL, timeout=180) as resp, archive.open("wb") as fh:
            shutil.copyfileobj(resp, fh)
    log(f"解压到 {target}")
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(target)
    return target


def install_dependencies(site_packages: Path, src: Path) -> None:
    if (site_packages / "fastapi").is_dir():
        log("依赖已存在，跳过")
        return
    site_packages.mkdir(parents=True, exist_ok=True)
    log("安装依赖（联网，约 1-2 分钟）…")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--target", str(site_packages),
         "--no-warn-script-location", "--quiet", "--disable-pip-version-check",
         "-r", str(src / "requirements.txt")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        print(result.stdout[-2000:]); print(result.stderr[-2000:])
        raise SystemExit("装依赖失败")
    log("依赖装好了")


def write_pth(python_dir: Path) -> None:
    """`.` 是 python.exe 所在目录（发行版根），所以 app/ 必须和 python.exe 平级。"""
    candidates = sorted(python_dir.glob("python*._pth"))
    if not candidates:
        raise SystemExit(f"找不到 ._pth：{python_dir}")
    pth = candidates[0]
    pth.write_text(f"{pth.stem}.zip\n.\nLib\\site-packages\n", encoding="utf-8")
    log(f"写好路径表：{pth.name}")


def write_seed_config(path: Path, data_dir_abs: str) -> None:
    blocks = "".join(
        f'[[seed.subjects]]\nslug = "{s["slug"]}"\nname = "{s["name"]}"\n'
        f'description = "{s["description"]}"\n\n'
        for s in SUBJECTS
    )
    path.write_text(
        "[app]\n"
        'host = "127.0.0.1"\n'
        "port = 8765\n"
        f"data_dir = '{data_dir_abs}'\n\n"
        + blocks
        + "[providers.mock]\n"
        'kind = "mock"\n\n'
        "[providers.mock.responses]\n"
        "chat = '''\n"
        "还没有配置 API。\n\n"
        "请先关掉这个窗口，双击文件夹里的「配置API.bat」，\n"
        "按提示填一个 API Key（DeepSeek、硅基流动、Kimi 都行），\n"
        "再重新打开「启动学习星图.bat」。\n"
        "'''\n"
        "default = '还没有配置 API，请先运行「配置API.bat」。'\n\n"
        "[task_models]\n"
        'default = "mock:mock"\n\n'
        "[embed]\n"
        "enabled = false\n",
        encoding="utf-8",
    )


def build_seed(out: Path, src: Path, python_exe: Path, config: Path) -> None:
    """用**发行版自己的 python.exe** 建库，跑的代码就是包里那份。

    这样就不存在「用工作区代码建库、用旧代码运行」的新旧参半。
    """
    data = out / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "materials").mkdir(exist_ok=True)
    (data / "images").mkdir(exist_ok=True)

    env = {"SYSTEMROOT": r"C:\Windows", "PATH": r"C:\Windows\System32"}
    # 建库：迁移 + 学科（走 main.create_app 的启动路径，保证和真实启动一致）
    script = (
        "import sys; sys.path.insert(0, r'%s')\n"
        "from app.config import load_settings\n"
        "from app.main import create_app\n"
        "s = load_settings(r'%s'); create_app(s)\n"
        "print('bootstrap ok')\n" % (out, config)
    )
    r = subprocess.run([str(python_exe), "-c", script], cwd=str(out), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stdout[-2000:]); print(r.stderr[-2000:])
        raise SystemExit("建库失败")
    log("建库完成（迁移 + 2 个学科）")

    # 建树
    for subject in SUBJECTS:
        toc = out / subject["toc"]
        if not toc.is_file():
            log(f"⚠ 缺目录文件 {toc}")
            continue
        r = subprocess.run(
            [str(python_exe), str(out / "scripts" / "import_toc.py"),
             "--file", str(toc), "--subject", subject["slug"], "--config", str(config)],
            cwd=str(out), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        for line in (r.stdout or "").splitlines():
            if "建树完成" in line:
                log(f"  {subject['name']}: {line.strip()}")
        if r.returncode != 0:
            log(f"  ⚠ {subject['name']} 建树失败：{(r.stderr or '')[-300:]}")

    # 演示卡
    r = subprocess.run(
        [str(python_exe), "-c",
         "import sys; sys.path.insert(0, r'%s'); sys.path.insert(0, r'%s')\n"
         "import sqlite3\n"
         "from app import db, store\n"
         "from release_demo_cards import DEMO_MODEL, DEMO_THEMES\n"
         "conn = db.connect(r'%s')\n"
         "now = db.utcnow(); n = 0\n"
         "for t in DEMO_THEMES:\n"
         "    sub = store.get_subject(conn, t['subject'])\n"
         "    if not sub: continue\n"
         "    sid = int(sub['id'])\n"
         "    with conn:\n"
         "        tid = db.insert(conn, 'card_theme', {'subject_id': sid, 'name': t['name'],\n"
         "            'summary': t.get('summary'), 'origin': 'manual', 'status': 'active',\n"
         "            'created_at': now, 'updated_at': now})\n"
         "    for c in t['cards']:\n"
         "        v = {k: x for k, x in c.items() if k not in ('node_hint', 'trigger')}\n"
         "        if c.get('trigger'): v['trigger_text'] = c['trigger']\n"
         "        v.update(subject_id=sid, model=DEMO_MODEL, status='active',\n"
         "                 accepted_by='demo', accepted_at=now)\n"
         "        with conn:\n"
         "            cid = store.insert_card(conn, v)\n"
         "            h = c.get('node_hint')\n"
         "            if h:\n"
         "                row = store.one(conn, 'SELECT id FROM node WHERE subject_id=? AND title LIKE ? LIMIT 1', (sid, '%%' + h + '%%'))\n"
         "                if row: store.link_card_node(conn, cid, int(row['id']), role='primary', origin='ai')\n"
         "            conn.execute('INSERT OR IGNORE INTO card_theme_link(theme_id, card_id, created_at) VALUES (?,?,?)', (tid, cid, now))\n"
         "        n += 1\n"
         "conn.close(); print('demo cards', n)\n"
         % (out, out / "scripts", out / "data" / "starmap.db")],
        cwd=str(out), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        log(f"  ⚠ 演示卡失败：{(r.stderr or '')[-400:]}")
    else:
        log(f"演示卡：{(r.stdout or '').strip()}")


def write_extras(out: Path, src: Path) -> None:
    (out / "scripts").mkdir(exist_ok=True)
    # import_toc.py 来自那个提交；configure_api.py 是发行版专用的新脚本，
    # 提交里没有，从工作区补（它只在配置时跑，不参与运行时业务逻辑）。
    shutil.copy2(src / "scripts" / "import_toc.py", out / "scripts" / "import_toc.py")
    shutil.copy2(ROOT / "scripts" / "configure_api.py", out / "scripts" / "configure_api.py")
    shutil.copy2(ROOT / "scripts" / "release_demo_cards.py", out / "scripts" / "release_demo_cards.py")
    (out / "data" / "imports").mkdir(parents=True, exist_ok=True)
    for s in SUBJECTS:
        toc = ROOT / s["toc"]
        if toc.is_file():
            shutil.copy2(toc, out / s["toc"])

    (out / "启动学习星图.bat").write_text(
        "@echo off\r\nchcp 65001 >nul\r\ncd /d \"%~dp0\"\r\ntitle 学习星图\r\necho.\r\n"
        "echo   学习星图正在启动，浏览器会自动打开。\r\n"
        "echo   这个黑窗口就是服务本身，用的时候别关。\r\n"
        "echo   关掉它就等于退出。\r\necho.\r\n"
        "start \"\" cmd /c \"timeout /t 2 /nobreak >nul & start \"\" http://127.0.0.1:8765\"\r\n"
        "\"%~dp0python.exe\" \"%~dp0run.py\"\r\necho.\r\necho 服务已停止。按任意键关闭。\r\n"
        "pause >nul\r\n", encoding="utf-8")
    (out / "配置API.bat").write_text(
        "@echo off\r\nchcp 65001 >nul\r\ncd /d \"%~dp0\"\r\ntitle 学习星图 - 配置 API\r\n"
        "\"%~dp0python.exe\" \"%~dp0scripts\\configure_api.py\" %*\r\necho.\r\npause\r\n",
        encoding="utf-8")
    (out / "先看我.txt").write_text(
        """学习星图 · 使用说明
======================

一、第一次用
------------
1. 双击「配置API.bat」，按提示填一个 API Key（DeepSeek、硅基流动、Kimi 都行）。
   脚本会当场发一次请求验证，不通过就不会写进去。

2. 双击「启动学习星图.bat」。
   浏览器会自动打开 http://127.0.0.1:8765，看到的就是你的学习星图。

3. 那个黑色窗口是服务本身，用的时候别关。关掉就等于退出。


二、里面已经有什么
------------------
两棵知识树已经建好了：数学分析、C++。
每棵树的「章 / 节 / 知识点」都在，外加几张标了「示例卡」的演示卡。
其余的卡要你自己聊出来——卡是学习过程中长出来的。


三、它是怎么工作的
------------------
上传材料 → 出知识树 → 聊天 → 从对话里抽出一张卡 → 卡挂到树上

抽卡是有意向的：只有「推翻了原来的做法」「卡住之后通了」「自己推出来的」
「能迁移到别的题」这四类，才值得记。


四、常见问题
------------
Q: 提示端口 8765 被占用？
A: 多半是上次没关干净。把这个黑窗口都关掉再启动。

Q: 换了 API 怎么办？
A: 重跑「配置API.bat」就行，会覆盖旧的。

Q: 数据在哪？
A: 这个文件夹里的 data\\ 目录。整个文件夹拷走就是完整备份。

Q: 没网能用吗？
A: 不能。聊天、建树、抽卡都要调云端模型。


五、想自己改
------------
源码在 app\\ 目录。改完直接重启「启动学习星图.bat」即可。
""", encoding="utf-8")
    log("写好启动脚本与说明")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="已准备好的干净源码目录")
    ap.add_argument("--skip-download", action="store_true")
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args()

    src = Path(args.src).resolve()
    if not (src / "app" / "main.py").is_file():
        raise SystemExit(f"--src 不是一个源码目录：{src}")
    log(f"源码：{src}")

    out = ROOT / "dist" / OUT_NAME
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    py_dir = ensure_portable_python(args.skip_download)
    for item in py_dir.iterdir():
        dest = out / item.name
        shutil.copytree(item, dest) if item.is_dir() else shutil.copy2(item, dest)

    install_dependencies(out / "Lib" / "site-packages", src)
    write_pth(out)

    for name in COPY_DIRS:
        shutil.copytree(src / name, out / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in COPY_FILES:
        shutil.copy2(src / name, out / name)
    log("程序复制完成")

    write_extras(out, src)

    config = out / "config.local.toml"
    write_seed_config(config, (out / "data").as_posix())
    build_seed(out, src, out / "python.exe", config)
    # 改回相对路径：运行时就是发行版自己的 data/
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            f"data_dir = '{(out / 'data').as_posix()}'", 'data_dir = "data"'),
        encoding="utf-8")
    log("配置里的 data_dir 已改回相对路径")

    total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    log(f"完成：{out}  体积 {total / 1024 / 1024:.1f} MB")

    if not args.no_zip:
        zip_path = ROOT / "dist" / f"{OUT_NAME}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for f in out.rglob("*"):
                if f.is_file():
                    info = zipfile.ZipInfo.from_file(f, f.relative_to(out.parent))
                    info.flag_bits |= 0x800          # 中文文件名必须是 UTF-8
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with f.open("rb") as s, zf.open(info, "w") as d:
                        shutil.copyfileobj(s, d)
        log(f"zip {zip_path.stat().st_size / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
