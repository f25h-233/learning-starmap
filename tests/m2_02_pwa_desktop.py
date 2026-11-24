#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-2：添加到桌面（PWA）——清单、Service Worker、安装入口、启动器识别。

页面与静态文件走 TestClient（mock provider，不花钱）。
真浏览器里的行为（SW 注册成功、手机 UA 下按钮出现、引导浮层弹出、截图）
由 .superpowers 下的 Playwright 冒烟脚本核，不在本套件里。
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BASE = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
CHAT = (ROOT / "templates" / "chat.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
SW = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")

settings = harness.temp_settings()
client = harness.client(settings)

print("① 应用清单 /manifest.webmanifest")
resp = client.get("/manifest.webmanifest")
harness.check("HTTP 200", resp.status_code == 200, str(resp.status_code))
ctype = resp.headers.get("content-type", "")
harness.check("Content-Type 是 manifest+json", "application/manifest+json" in ctype, ctype)
manifest = resp.json()
harness.check(
    "name / short_name",
    manifest.get("name") == "学习星图" and manifest.get("short_name") == "学习星图",
    str(manifest.get("name")),
)
harness.check("scope=/ start_url=/chat", manifest.get("scope") == "/" and manifest.get("start_url") == "/chat",
              f"{manifest.get('scope')} {manifest.get('start_url')}")
harness.check("display=standalone", manifest.get("display") == "standalone", str(manifest.get("display")))
harness.check("theme_color 与 CSS accent 同色", manifest.get("theme_color") == "#0f766e",
              str(manifest.get("theme_color")))
icons = manifest.get("icons") or []
sizes = {i.get("sizes") for i in icons}
harness.check("图标含 192 与 512", {"192x192", "512x512"} <= sizes, str(sizes))
harness.check("图标含 maskable", any(i.get("purpose") == "maskable" for i in icons), str(icons))

print("② 图标文件：存在、能取、尺寸对、maskable 在安全圆内")
for name, want in [
    ("icon-192.png", 192),
    ("icon-512.png", 512),
    ("icon-maskable-512.png", 512),
    ("apple-touch-icon.png", 180),
]:
    path = ROOT / "static" / "icons" / name
    harness.check(f"文件存在 {name}", path.is_file())
    got = client.get(f"/static/icons/{name}")
    harness.check(f"/static 能取 {name}", got.status_code == 200, str(got.status_code))
    if path.is_file():
        with Image.open(path) as im:
            harness.check(f"尺寸 {name}", im.size == (want, want), str(im.size))
            if name.startswith("icon-maskable"):
                gray = im.convert("L").point(lambda v: 255 if v > 200 else 0)
                box = gray.getbbox()
                half_w = (box[2] - box[0]) / 2 / im.size[0]
                half_h = (box[3] - box[1]) / 2 / im.size[1]
                corner = math.hypot(half_w, half_h)
                harness.check("maskable 内容在中心 80% 安全圆内", corner <= 0.40, f"corner={corner:.3f}")

print("③ Service Worker /sw.js")
sw = client.get("/sw.js")
harness.check("HTTP 200", sw.status_code == 200, str(sw.status_code))
harness.check("Content-Type 是 JS", "text/javascript" in sw.headers.get("content-type", ""),
              sw.headers.get("content-type"))
harness.check("no-cache（改了立刻生效）", "no-cache" in sw.headers.get("cache-control", ""),
              sw.headers.get("cache-control"))
harness.check("有 fetch 处理器", "self.addEventListener('fetch'" in SW)
harness.check("只接管页面导航", "mode !== 'navigate'" in SW)
harness.check("有离线壳文案", "连不上学习星图" in SW)
# 钉死设计：不缓存任何页面/资源，避免和 ?v=<mtime> 版本控制打架
harness.check("不碰 Cache Storage", "caches.open" not in SW and "caches.match" not in SW)

print("④ 页面头部与安装入口")
harness.check("viewport 带 viewport-fit=cover（刘海屏安全区）", "viewport-fit=cover" in BASE)
harness.check("base 链 manifest", 'rel="manifest" href="/manifest.webmanifest"' in BASE)
harness.check("base 有 apple-touch-icon", "apple-touch-icon" in BASE)
harness.check("base 有 theme-color", 'name="theme-color"' in BASE)
harness.check("base 有 iOS standalone 标记", "apple-mobile-web-app-capable" in BASE)
harness.check("base 顶栏有安装按钮", 'id="install-btn-top"' in BASE and "install-btn" in BASE)
harness.check("chat 抽屉底部有安装按钮", "install-btn-foot" in CHAT)

chat_html = client.get("/chat")
harness.check("/chat 渲染 200", chat_html.status_code == 200, str(chat_html.status_code))
html = chat_html.text
harness.check("渲染页带 manifest 链接", "/manifest.webmanifest" in html)
harness.check("渲染页带安装按钮（顶栏 + 抽屉）", 'id="install-btn-top"' in html and "install-btn-foot" in html)

print("⑤ 前端安装逻辑")
harness.check("监听 beforeinstallprompt", "beforeinstallprompt" in JS)
harness.check("有 triggerInstall", "function triggerInstall" in JS)
harness.check("有引导浮层", "install-guide" in JS and "showInstallGuide" in JS)
harness.check("注册 /sw.js 且 scope 是 /", "navigator.serviceWorker.register('/sw.js', { scope: '/' })" in JS)
harness.check("已安装（standalone）不显示按钮", "isStandaloneMode" in JS and "display-mode: standalone" in JS)
harness.check("iOS 走分享菜单文案", "分享" in JS and "添加到主屏幕" in JS)
harness.check("给冒烟脚本留了判断位", "STARMAP_INSTALL_READY" in JS)
harness.check("CSS 补了 [hidden] 兜底（作者样式会盖掉浏览器默认）", ".install-btn[hidden]" in CSS)
harness.check("CSS 有引导浮层样式", ".install-guide {" in CSS)

print("⑥ 启动器守卫：相对路径 + venv 转发器也要认")
spec = importlib.util.spec_from_file_location("start_starmap", ROOT / "scripts" / "start_starmap.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

venv_py = str(ROOT / ".venv" / "Scripts" / "python.exe")
rel_cmd = '".venv\\Scripts\\python.exe"  run.py'
# 本机真实形态：监听进程是基座解释器（项目外），父进程才是 venv 的转发器（项目内）
real_chain = [
    {"ProcessId": 13408, "CommandLine": rel_cmd, "ExecutablePath": "D:\\software\\python314\\python.exe",
     "ParentProcessId": 46436},
    {"ProcessId": 46436, "CommandLine": rel_cmd, "ExecutablePath": venv_py, "ParentProcessId": 21444},
]
harness.check("相对路径 + 链上有项目内 venv → 认（这正是 启动学习星图.bat 的形态）",
              mod.is_ours(rel_cmd, real_chain) is True)
harness.check("相对路径但链上全是项目外解释器 → 拒",
              mod.is_ours(rel_cmd, [{"ExecutablePath": "D:\\software\\python314\\python.exe"}]) is False)
harness.check("命令行带项目绝对路径 → 认（旧证据保留）",
              mod.is_ours(f'"{venv_py}" "{ROOT / "run.py"}"', []) is True)
harness.check("无关 node 进程 → 拒", mod.is_ours("node.exe server.js", []) is False)
harness.check("空命令行 → 拒", mod.is_ours("", []) is False)
harness.check("Popen 用绝对路径（下一代进程命令行自带项目路径）",
              'Popen([python, str(ROOT / "run.py")]' in (ROOT / "scripts" / "start_starmap.py").read_text(encoding="utf-8"))

print("⑦ 两个 bat 一律 %~dp0 绝对路径（防「从别的目录启动」）")
START = (ROOT / "start.bat").read_text(encoding="utf-8")
LAUNCH = (ROOT / "启动学习星图.bat").read_text(encoding="utf-8")
harness.check("start.bat 用 %~dp0 找 venv", "%~dp0.venv\\Scripts\\python.exe" in START)
harness.check("start.bat 用 %~dp0 找启动脚本", "%~dp0scripts\\start_starmap.py" in START)
harness.check("启动学习星图.bat 用 %~dp0 找 venv", "%~dp0.venv\\Scripts\\python.exe" in LAUNCH)
harness.check("启动学习星图.bat 用 %~dp0 找 run.py", "%~dp0run.py" in LAUNCH)

raise SystemExit(harness.finish("M2-2 添加到桌面（PWA）"))
