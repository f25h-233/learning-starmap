"""文本小工具：slug、别名归一化、标签解析。

slug 是换树时重挂卡片的唯一依据（设计 §8.1），所以它必须**稳定**：
  * 优先用模型给出的语义化 slug（lhopital / continuity）；
  * 给不出时退化为标题的哈希——难看，但同样的标题一定得到同样的 slug。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata

_PUNCT = re.compile(r"[·・\-_—–.。,，、;；:：'\"“”‘’()（）\[\]【】《》<>!?！？/\\|]+")
_SPACES = re.compile(r"[\s　]+")
_ASCII_BAD = re.compile(r"[^a-zA-Z0-9]+")


def norm_alias(text: str | None) -> str:
    """别名归一化：NFKC 全半角统一 → 小写 → 去空白与标点。"""
    s = unicodedata.normalize("NFKC", text or "").lower()
    s = _SPACES.sub("", s)
    s = _PUNCT.sub("", s)
    return s


def slugify_ascii(text: str | None, fallback_prefix: str = "n") -> str:
    raw = text or ""
    ascii_text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    s = _ASCII_BAD.sub("-", ascii_text).strip("-").lower()
    s = re.sub(r"-{2,}", "-", s)
    if not s:
        digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
        s = f"{fallback_prefix}-{digest}"
    return s[:64]


def make_slug(parent_slug: str, title: str, given: str | None = None) -> str:
    segment = slugify_ascii(given if given else title)
    return f"{parent_slug}.{segment}" if parent_slug else segment


def parse_tags(raw: object) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [str(t).strip() for t in raw if str(t).strip()]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                return parse_tags(json.loads(text))
            except Exception:
                pass
        return [part.strip() for part in re.split(r"[,，、;；\s]+", text) if part.strip()]
    return []


def clean_text(value: object, limit: int | None = None) -> str:
    """把模型给的任意值压成单行（或限长）文本。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        text = "；".join(str(v).strip() for v in value if str(v).strip())
    else:
        text = str(value)
    text = text.strip()
    if limit is not None and len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def like_pattern(text: str) -> str:
    """把用户输入转成安全的 LIKE 模式（转义 \\ % _，配合 SQL 的 ESCAPE '\\'）。"""
    escaped = (text or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def make_snippet(text: str | None, query: str, width: int = 80) -> str:
    """给搜索结果做一段带命中词的上下文：压成单行，命中词两侧各留 width 个字符。"""
    flat = _SPACES.sub(" ", (text or "").replace("\r", " ")).strip()
    if not flat:
        return ""
    q = (query or "").strip()
    index = flat.lower().find(q.lower()) if q else -1
    if index < 0:
        clipped = flat[: width * 2]
        return clipped + ("…" if len(flat) > len(clipped) else "")
    start = max(0, index - width)
    end = min(len(flat), index + len(q) + width)
    return ("…" if start > 0 else "") + flat[start:end] + ("…" if end < len(flat) else "")


_ENTRY_CHAR = re.compile(r"[0-9A-Za-z一-鿿]")


def outline_entry_count(text: str | None) -> int:
    """数材料里的「条目行」：非空、且含字母/数字/汉字。

    这是 M1-5 的机械尺：材料只到大纲粒度时，能支撑的叶子数不会超过它的条目数。
    代码围栏、空白行、纯分隔线都不算。
    """
    count = 0
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.count("`") >= 3:
            continue
        if _ENTRY_CHAR.search(line):
            count += 1
    return count
