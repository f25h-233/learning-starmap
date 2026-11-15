"""材料入库与解析（设计 §8.0：树的质量几乎完全由材料决定）。

第一版只处理三类：纯文本 / Markdown、PDF（pypdf 取文字层）、其它按字节硬解。
扫描版 PDF 出来是空字符串——这时状态记 failed 并在 parse_note 里写清楚，
不要假装成功（假材料会生成假树）。
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
from pathlib import Path

from .. import store
from ..config import Settings

PDF_MAX_PAGES = 400
PDF_MAX_CHARS = 2_000_000


def _decode_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_pdf(data: bytes) -> tuple[str, str]:
    from pypdf import PdfReader  # 纯 Python，BSD-3

    reader = PdfReader(io.BytesIO(data))
    chunks: list[str] = []
    total = 0
    pages = len(reader.pages)
    for index, page in enumerate(reader.pages[:PDF_MAX_PAGES]):
        try:
            text = page.extract_text() or ""
        except Exception as exc:  # 单页失败不拖垮整份
            text = f"\n[第 {index + 1} 页解析失败：{exc}]\n"
        if text.strip():
            chunks.append(f"\n\n=== p.{index + 1} ===\n{text}")
            total += len(text)
            if total > PDF_MAX_CHARS:
                chunks.append("\n\n[已达字符上限，后面截断]")
                break
    body = "".join(chunks).strip()
    note = f"{pages} 页，提取 {total} 字"
    if not body:
        note += "；没有文字层（大概是扫描版，需要 OCR）"
    return body, note


def _extract_text(filename: str, mime: str | None, data: bytes) -> tuple[str, str]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf" or (mime or "") == "application/pdf":
        return _extract_pdf(data)
    text = _decode_bytes(data)
    return text, f"文本直读，{len(text)} 字"


def save_material(
    conn,
    settings: Settings,
    subject_id: int | None,
    filename: str,
    data: bytes,
    *,
    kind: str = "other",
    title: str | None = None,
    mime: str | None = None,
) -> dict:
    digest = hashlib.sha256(data).hexdigest()
    existing = store.one(conn, "SELECT * FROM material WHERE sha256 = ?", (digest,))
    if existing:
        return existing

    settings.materials_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower() or ".bin"
    stem = uuid.uuid4().hex[:12]
    stored = settings.materials_dir / f"{stem}{suffix}"
    stored.write_bytes(data)

    text, note = _extract_text(filename, mime, data)
    text_name = f"{stem}.txt"
    if text.strip():
        (settings.materials_dir / text_name).write_text(text, encoding="utf-8")
        text_path = text_name
        status = "parsed"
    else:
        text_path = None
        status = "failed"
        note = note or "没有解析出任何文本"

    return store.get_material(
        conn,
        store.insert_material(
            conn,
            {
                "subject_id": subject_id,
                "kind": kind,
                "title": title or Path(filename).stem,
                "filename": stored.name,
                "mime": mime,
                "size_bytes": len(data),
                "sha256": digest,
                "status": status,
                "parse_note": note,
                "text_path": text_path,
                "text_chars": len(text.strip()),
            },
        ),
    )  # type: ignore[return-value]


def read_material_text(settings: Settings, material: dict, limit: int = 40_000) -> str:
    rel = material.get("text_path")
    if not rel:
        return ""
    path = settings.materials_dir / str(rel)
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text) > limit:
        text = text[:limit] + "\n\n[材料过长，已截断]"
    # 压掉多余空行，省 token
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
