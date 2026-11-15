"""提示词加载。提示词用 .md 文件存，方便直接改、也方便版本化对比。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


@lru_cache(maxsize=None)
def load(name: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    if not path.is_file():
        raise FileNotFoundError(f"提示词文件不存在：{path}")
    return path.read_text(encoding="utf-8")


def render(name: str, **values: object) -> str:
    text = load(name)
    for key, val in values.items():
        text = text.replace("{{" + key + "}}", str(val))
    return text


def version(name: str) -> str:
    """提示词指纹，写进 tree_build 便于回溯是哪一版生成的。"""
    import hashlib

    return hashlib.sha1(load(name).encode("utf-8")).hexdigest()[:10]
