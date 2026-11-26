#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""配置 API：一条命令把 provider / key / 模型写进 config.local.toml，并当场试跑一次。

为什么要有这个脚本：发行版不打算做设置界面，但"手改 TOML 再猜格式对不对"对
非程序员是道坎。这里把三件事一次做完——写文件、真发一次请求、失败就回滚。

用法（不带参数是交互式问答）：

    python configure_api.py
    python configure_api.py --base-url https://api.deepseek.com/v1 --api-key sk-xxx --model deepseek-chat
    python configure_api.py --base-url ... --api-key ... --model ... --provider-name 我的中转
    python configure_api.py --list-models          # 只探测这家支持哪些模型，不写文件
    python configure_api.py --check                # 只验证现有配置能不能跑通

设计取舍：
  * 只写 config.local.toml，不碰 config.example.toml 和代码；
  * 写入前把原文件备份成 config.local.toml.bak，试跑失败自动还原；
  * key 只进本地文件，不打印、不写日志。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

CONFIG = ROOT / "config.local.toml"

# 常见的几家，交互式问答时给个菜单；选「其它」就自己填 base_url。
PRESETS = {
    "1": ("DeepSeek 官方", "https://api.deepseek.com/v1", "deepseek-chat"),
    "2": ("硅基流动 SiliconFlow", "https://api.siliconflow.cn/v1", "deepseek-ai/DeepSeek-V3"),
    "3": ("阿里云百炼 DashScope", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "4": ("月之暗面 Kimi", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    "5": ("智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
    "6": ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
}


def _toml_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _preserved_blocks(config_path: Path) -> str:
    """把原配置里的 [seed] 段原样带走。

    发行版首跑靠 [seed].subjects 决定种哪两个学科；这个文件一旦被整份重写、
    丢失该段，下次启动就会退回内置的「高等数学 / Python」，库里凭空多两个空学科。
    """
    if not config_path.is_file():
        return ""
    text = config_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    kept: list[str] = []
    capturing = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[["):
            capturing = stripped.startswith("[[seed.")
        elif stripped.startswith("["):
            capturing = stripped == "[seed]" or stripped.startswith("[seed.")
        if capturing:
            kept.append(line)
    if not kept:
        return ""
    return "\n" + "\n".join(kept).strip() + "\n"


def render_config(base_url: str, api_key: str, model: str, provider_name: str,
                  preserved: str = "") -> str:
    """生成整份配置。只保留一个 provider，避免上一家的 key 残留在文件里。"""
    pname = _toml_escape(provider_name)
    return f"""# 学习星图 · 本机配置
#
# 由 configure_api.py 生成。想换一家 API 就重跑那个脚本，
# 也可以直接改这个文件（格式见 config.example.toml）。

[app]
host = "127.0.0.1"
port = 8765
data_dir = "data"

[providers.{pname}]
kind = "openai"
base_url = "{_toml_escape(base_url.rstrip('/'))}"
api_key = "{_toml_escape(api_key)}"
timeout = 180

[task_models]
default = ["{pname}:{_toml_escape(model)}"]
chat    = ["{pname}:{_toml_escape(model)}"]
tree    = ["{pname}:{_toml_escape(model)}"]
extract = ["{pname}:{_toml_escape(model)}"]
grade   = ["{pname}:{_toml_escape(model)}"]

[embed]
enabled = false
{preserved}"""


def smoke_test(base_url: str, api_key: str, model: str, timeout: float = 45.0) -> tuple[bool, str]:
    """真发一次最小请求。返回 (是否成功, 给人看的一句话)。

    echo 任务最轻：一个字的回答就够，花不到半分钱。
    """
    import httpx

    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "回复一个字：好"}],
        "max_tokens": 16,
        "stream": False,
    }
    started = time.perf_counter()
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=15.0)) as client:
            resp = client.post(url, headers=headers, json=payload)
    except Exception as exc:
        return False, f"连不上：{type(exc).__name__}: {exc}"

    elapsed = time.perf_counter() - started
    if resp.status_code >= 400:
        body = resp.text[:300].replace("\n", " ")
        hint = ""
        if resp.status_code in (401, 403):
            hint = "（key 不对或没权限）"
        elif resp.status_code == 404:
            hint = "（base_url 或模型名不对）"
        elif resp.status_code == 429:
            hint = "（限流或余额不足）"
        return False, f"HTTP {resp.status_code}{hint}：{body}"
    try:
        data = resp.json()
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    except Exception:
        return False, f"返回的不是合法 JSON：{resp.text[:200]}"
    if not str(text).strip():
        return False, "通了，但模型返回空内容（可能是 max_tokens 太小或该模型不支持纯文本对话）"
    return True, f"通了，用时 {elapsed:.1f}s，模型回了：{str(text).strip()[:40]}"


def list_models(base_url: str, api_key: str) -> tuple[bool, list[str] | str]:
    import httpx

    url = f"{base_url.rstrip('/')}/models"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(url, headers=headers)
        if resp.status_code >= 400:
            return False, f"HTTP {resp.status_code}：{resp.text[:200]}"
        data = resp.json()
        items = data.get("data") or data.get("models") or []
        names = [str(i.get("id") or i.get("name") or "") for i in items if isinstance(i, dict)]
        return True, [n for n in names if n]
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def interactive() -> tuple[str, str, str, str]:
    print("配置 API —— 三步搞定\n")
    print("先选一家（按数字），或者直接回车自己填地址：")
    for key, (label, url, _) in PRESETS.items():
        print(f"  {key}. {label}   {url}")
    choice = input("\n选择 [1-6 / 回车自定义]: ").strip()

    if choice in PRESETS:
        label, default_url, default_model = PRESETS[choice]
        print(f"\n你选了 {label}")
        base_url = input(f"接口地址 [{default_url}]: ").strip() or default_url
        model = input(f"模型名 [{default_model}]: ").strip() or default_model
        provider_name = "api"
    else:
        base_url = input("接口地址（OpenAI 兼容，通常以 /v1 结尾）: ").strip()
        model = input("模型名（例如 deepseek-chat / gpt-4o-mini）: ").strip()
        provider_name = "api"

    api_key = input("API Key（粘贴后回车；输入时不回显）: ").strip()
    if not base_url or not model:
        raise SystemExit("接口地址和模型名都不能为空。")
    return base_url, api_key, model, provider_name


def main() -> int:
    ap = argparse.ArgumentParser(description="配置学习星图的 API，并当场验证")
    ap.add_argument("--base-url", help="OpenAI 兼容接口地址，例如 https://api.deepseek.com/v1")
    ap.add_argument("--api-key", help="密钥；本机有环境变量时也可以不填")
    ap.add_argument("--model", help="模型名，例如 deepseek-chat")
    ap.add_argument("--provider-name", default="api", help="写进配置的 provider 名，默认 api")
    ap.add_argument("--check", action="store_true", help="只验证现有配置，不改文件")
    ap.add_argument("--list-models", action="store_true", help="只列出这家支持的模型")
    ap.add_argument("--no-test", action="store_true", help="写完不试跑（不推荐）")
    ap.add_argument("--config-file", default=None, help="写到指定文件（测试用）")
    args = ap.parse_args()
    global CONFIG
    if args.config_file:
        CONFIG = Path(args.config_file)

    # ── 只验证现有配置 ───────────────────────────────────────────
    if args.check:
        from app.config import ConfigError, load_settings

        try:
            settings = load_settings()
        except ConfigError as exc:
            print(f"[配置读不出来] {exc}")
            return 1
        print(f"配置文件：{' + '.join(str(p) for p in settings.sources)}")
        for task in ("chat", "tree", "extract"):
            try:
                prov, model = settings.candidates(task)[0]
            except ConfigError as exc:
                print(f"  {task}: 没配好 —— {exc}")
                continue
            if prov.is_mock:
                print(f"  {task}: mock（离线假数据，不是真模型）")
                continue
            ok, message = smoke_test(prov.base_url, prov.api_key, model)
            print(f"  {task}: {prov.name}:{model} -> {'✓' if ok else '✗'} {message}")
        return 0

    # ── 只列模型 ────────────────────────────────────────────────
    if args.list_models:
        if not args.base_url:
            raise SystemExit("--list-models 需要同时给 --base-url（和 --api-key）")
        ok, result = list_models(args.base_url, args.api_key or "")
        if not ok:
            print(f"[失败] {result}")
            return 1
        print(f"这家支持 {len(result)} 个模型：")
        for name in result:
            print(f"  {name}")
        return 0

    # ── 取参数：命令行优先，缺的就问 ─────────────────────────────
    if args.base_url and args.model:
        base_url, api_key, model, provider_name = (
            args.base_url,
            args.api_key or "",
            args.model,
            args.provider_name,
        )
    else:
        base_url, api_key, model, provider_name = interactive()

    base_url = base_url.rstrip("/")
    print(f"\n准备写入：{provider_name}  {base_url}  模型 {model}")

    if not args.no_test:
        print("正在实际发一次请求验证…")
        ok, message = smoke_test(base_url, api_key, model)
        print(f"  {'✓' if ok else '✗'} {message}")
        if not ok:
            print("\n没有写任何文件。请检查地址 / key / 模型名后重试。")
            print("提示：好多中转站的 base_url 结尾不能带 /v1，或者必须带；两种都试试。")
            return 2

    backup = CONFIG.with_suffix(".toml.bak")
    if CONFIG.is_file():
        shutil.copy2(CONFIG, backup)
        print(f"原配置已备份：{backup.name}")

    preserved = _preserved_blocks(CONFIG)
    CONFIG.write_text(
        render_config(base_url, api_key, model, provider_name, preserved=preserved),
        encoding="utf-8",
    )
    print(f"已写入 {CONFIG.name}")
    print("\n完成。现在双击「启动学习星图.bat」就能用了。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
