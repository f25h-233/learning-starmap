"""M1 测试共用装置：临时数据目录、mock 配置、断言汇总。

不是产品代码，只被 tests/m1_*.py 使用。
"""

from __future__ import annotations

import atexit
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_FAILURES: list[str] = []
_TEMP_DIRS: list[Path] = []


def check(label: str, condition: object, detail: str = "") -> None:
    ok = bool(condition)
    mark = "PASS" if ok else "FAIL"
    line = f"  [{mark}] {label}"
    if detail and not ok:
        line += f"  ← {detail}"
    print(line)
    if not ok:
        _FAILURES.append(label)


def finish(name: str) -> int:
    print()
    if _FAILURES:
        print(f"FAILED {name}: {len(_FAILURES)} 项没过 → {_FAILURES}")
        return 1
    print(f"全部通过：{name}")
    return 0


def temp_dir(prefix: str = "starmap-m1-") -> Path:
    path = Path(tempfile.mkdtemp(prefix=prefix))
    _TEMP_DIRS.append(path)
    return path


def _cleanup() -> None:
    for path in _TEMP_DIRS:
        shutil.rmtree(path, ignore_errors=True)


atexit.register(_cleanup)


def temp_settings(*, embed: dict | None = None):
    """临时数据目录 + tests/config.mock.toml；embed=... 覆盖写进 settings.raw。"""
    from app import config

    os.environ["STARMAP_DATA_DIR"] = str(temp_dir())
    settings = config.load_settings(ROOT / "tests" / "config.mock.toml")
    if embed is not None:
        settings.raw["embed"] = dict(embed)
    return settings


def set_mock_response(settings, task: str, text: str) -> None:
    mock = settings.providers["mock"]
    settings.providers["mock"] = dataclasses.replace(
        mock, responses={**mock.responses, task: text}
    )


def client(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app(settings))


class FakeOllama:
    """假 Ollama：/api/tags 报模型在线，/api/embed 按词表给确定性向量。

    词表向量让「含同一个词的不同句」距离为 0，测试里能断言向量路真的命中。
    models 可配置（用来模拟「端口开着但模型没 pull」）；
    fail_after 可配置（前 N 次 /api/embed 成功，之后返回 500，用来模拟批到一半掉线）。
    """

    VOCAB = ("极限", "导数", "泰勒", "洛必达", "积分", "函数", "向量", "矩阵")
    SYNONYMS = {"导数": ("求导",)}

    def __init__(self, models: list[str] | None = None, fail_after: int | None = None) -> None:
        fake = self
        self.models = list(models) if models is not None else ["qwen3-embedding:0.6b"]
        self.fail_after = fail_after
        self.embed_calls = 0

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/tags":
                    self._json({"models": [{"name": name} for name in fake.models]})
                else:
                    self.send_error(404)

            def do_POST(self) -> None:  # noqa: N802
                if self.path != "/api/embed":
                    self.send_error(404)
                    return
                fake.embed_calls += 1
                if fake.fail_after is not None and fake.embed_calls > fake.fail_after:
                    self.send_error(500)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                texts = body.get("input") or []
                if isinstance(texts, str):
                    texts = [texts]
                self._json({"embeddings": [fake.vector(text) for text in texts]})

            def _json(self, payload: dict) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def vector(self, text: str) -> list[float]:
        text = text or ""
        return [
            1.0
            if word in text or any(syn in text for syn in self.SYNONYMS.get(word, ()))
            else 0.0
            for word in self.VOCAB
        ]

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
