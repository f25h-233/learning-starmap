"""启动：python run.py

浏览器打开 http://127.0.0.1:8765 即可。手机访问把 config 里的 host 改成 0.0.0.0，
再用电脑的局域网 IP 打开同一个端口（数据只有一份，天然免同步）。
"""

from __future__ import annotations

import os
import sys

import uvicorn

from app import db, embed
from app.config import ConfigError, load_settings
from app.main import create_app


def main() -> int:
    try:
        settings = load_settings(os.environ.get("STARMAP_CONFIG"))
    except ConfigError as exc:
        print(f"[配置错误] {exc}", file=sys.stderr)
        return 1

    app = create_app(settings)
    host = str(settings.app_section.get("host", "127.0.0.1"))
    port = int(settings.app_section.get("port", 8765))

    print("学习星图")
    print(f"  配置：{' + '.join(str(p) for p in settings.sources)}")
    print(f"  数据：{settings.db_path}")
    print(f"  嵌入：{embed.model_name(settings)}（{'在线' if embed.available(settings) else '未启用，退化关键词检索'}）")
    print(f"  地址：http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
