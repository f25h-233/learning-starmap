"""M1 测试共用装置：临时数据目录、mock 配置、断言汇总。

不是产品代码，只被 tests/m1_*.py 使用。
"""

from __future__ import annotations

import atexit
import dataclasses
import os
import shutil
import sys
import tempfile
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
