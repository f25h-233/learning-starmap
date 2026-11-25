"""材料：入库、解析，以及**把材料变成模型能吃的输入**（设计 §8.0）。

材料不一定是文本。原生多模态模型对文本和图片的输入是等价的，
所以这里不把图片先转成文字再喂过去——`material_parts()` 直接吐
OpenAI 兼容的 content parts：该是文本就给文本，该是图就给图。

扫描版 PDF 的状态是 `scanned`（有内容、只是没有文字层），不是 `failed`。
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

# ── 空白页防线（spec M1-4 / H5）────────────────────────────────────────
# 实测（同济高数上册扫描件）：空白页 p17 墨迹 0.0000%，正文页 p12/p13/p100 为 2.3–2.9%，
# 页图解码 10–33ms/页。阈值取 0.1%，两类之间有一到两个数量级的空隙。
INK_MAX_GRAY = 128     # 灰度 < 128 记作墨迹
INK_RATIO_MIN = 0.001  # 0.1%


def ink_ratio(image_bytes: bytes) -> float:
    """墨迹占比：灰度 <128 的像素 / 总像素。

    解码失败返回 1.0（保守：宁可把图送出去，也不误杀一页可能有内容的东西）。
    """
    from PIL import Image

    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            histogram = image.convert("L").histogram()
    except Exception:
        return 1.0
    total = sum(histogram)
    if not total:
        return 1.0
    return sum(histogram[:INK_MAX_GRAY]) / total


def _decode_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_pdf(data: bytes) -> tuple[str, str, int]:
    from pypdf import PdfReader  # 纯 Python，BSD-3

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"这个 PDF 打不开：{exc}") from exc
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
        note += "；没有文字层（扫描件，按图读）"
    return body, note, pages


def _extract_text(filename: str, mime: str | None, data: bytes) -> tuple[str, str, int | None]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf" or (mime or "") == "application/pdf":
        return _extract_pdf(data)
    text = _decode_bytes(data)
    return text, f"文本直读，{len(text)} 字", None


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

    text, note, page_total = _extract_text(filename, mime, data)
    is_pdf = suffix == ".pdf" or (mime or "") == "application/pdf"
    text_name = f"{stem}.txt"

    # 材料只有两种形态：有文字层（parsed）/ 只有图像（scanned）。
    # 没有「失败」——解析不出文字不是材料坏了，是它本来就只有图；
    # 真正的失败（超时、断连）发生在调用模型那一刻，属于另一种错误，不写进材料状态。
    if text.strip():
        (settings.materials_dir / text_name).write_text(text, encoding="utf-8")
        text_path = text_name
        status = "parsed"
    elif is_pdf:
        text_path = None
        status = "scanned"
        note = f"扫描件（{page_total or '?'} 页，无文字层）：按图喂给多模态模型"
    else:
        text_path = text_name
        (settings.materials_dir / text_name).write_text("", encoding="utf-8")
        status = "parsed"
        note = note or "文本为空"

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
                "page_count": page_total,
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


# ── 材料 → 模型输入 ────────────────────────────────────────────────────
# 原生多模态模型对「文本」和「图片」的输入是等价的。所以这里不把图先 OCR 成字，
# 而是直接产出一段 OpenAI 兼容的 content parts：该给文字给文字，该给图给图。


def page_count(pdf_path: Path) -> int:
    from pypdf import PdfReader

    try:
        return len(PdfReader(str(pdf_path)).pages)
    except Exception:
        return 0


def page_image(pdf_path: Path, page_no: int, max_side: int = 1600) -> bytes | None:
    """取某一页的图（扫描件一页通常就是一张整页图）。取不到返回 None。"""
    from PIL import Image
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    if page_no < 1 or page_no > len(reader.pages):
        return None
    try:
        images = list(reader.pages[page_no - 1].images)
    except Exception:
        return None
    if not images:
        return None
    biggest = max(images, key=lambda item: len(item.data))
    try:
        image = Image.open(io.BytesIO(biggest.data))
    except Exception:
        return None
    if image.mode not in ("L", "RGB"):
        image = image.convert("RGB")
    if max(image.size) > max_side:
        ratio = max_side / max(image.size)
        image = image.resize((max(1, int(image.width * ratio)), max(1, int(image.height * ratio))))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def parse_page_spec(spec: str | None, total: int, default_count: int = 6) -> list[int]:
    """'12-16' / '1,3,5' / '12-' / 空（取前 default_count 页）→ 页码列表。

    ⚠️ 三处都是 `isdecimal` 而不是 `isdigit`：`pages` 是**用户输入**，从 PDF 复制页码
    常带上标（`'1-²'`）。`'²'.isdigit()` 是 True 而 `int('²')` 抛 ValueError →
    **上传材料直接崩**。`isdecimal` 只为 False 时走「该端不认识 → 用默认值」那条路。
    """
    if total <= 0:
        return []
    if not spec or not str(spec).strip():
        return list(range(1, min(total, default_count) + 1))
    text = str(spec).strip()
    pages: list[int] = []
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            left, _, right = chunk.partition("-")
            start = int(left) if left.strip().isdecimal() else 1
            end = int(right) if right.strip().isdecimal() else start + default_count - 1
            pages.extend(range(start, end + 1))
        elif chunk.isdecimal():
            pages.append(int(chunk))
    seen: list[int] = []
    for page in pages:
        if 1 <= page <= total and page not in seen:
            seen.append(page)
    return seen[:50]  # 一次别塞太多图，token 会爆


def material_parts_detail(
    settings: "Settings",
    material: dict,
    *,
    pages: str | None = None,
    max_pages: int = 6,
    text_limit: int = 40_000,
    ink_min: float = INK_RATIO_MIN,
) -> dict:
    """把一份材料变成 content parts，并报告每一页的去向。

    返回：
      {"parts": list[dict], "has_image": bool, "has_text": bool,
       "sent_pages": list[int], "skipped_pages": list[int]}

    `skipped_pages` 包含两类：墨迹 < ink_min 的空白页，以及取不出图的页。
    空白页在送模型之前就被拦下——实测视觉模型会把一页 0.0000% 墨迹的空白页
    编成一整套目录和假页码。
    """
    import base64

    title = material.get("title") or material.get("filename") or "材料"
    info: dict = {
        "parts": [],
        "has_image": False,
        "has_text": False,
        "sent_pages": [],
        "skipped_pages": [],
    }
    if material.get("text_path"):
        text = read_material_text(settings, material, limit=text_limit)
        if text.strip():
            info["parts"].append({"type": "text", "text": f"### 材料：{title}\n{text}"})
            info["has_text"] = True
            return info

    filename = material.get("filename")
    if not filename:
        info["parts"].append({"type": "text", "text": f"### 材料：{title}\n（没有可用的内容）"})
        return info

    path = settings.materials_dir / str(filename)
    if path.suffix.lower() != ".pdf" or not path.is_file():
        info["parts"].append({"type": "text", "text": f"### 材料：{title}\n（没有可用的内容）"})
        return info

    total = int(material.get("page_count") or 0) or page_count(path)
    wanted = parse_page_spec(pages, total, max_pages) if pages else list(range(1, min(total, max_pages) + 1))
    images: list[dict] = []
    for page_no in wanted:
        data = page_image(path, page_no)
        if not data or ink_ratio(data) < ink_min:
            info["skipped_pages"].append(page_no)
            continue
        images.append(
            {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")},
            }
        )
        info["sent_pages"].append(page_no)

    sent_label = "、".join(str(n) for n in info["sent_pages"]) if info["sent_pages"] else "（无）"
    header = (
        f"### 材料：{title}（扫描件，共 {total} 页）\n"
        f"下面是第 {sent_label} 页的扫描图，按页码顺序排列。直接看图，不要依赖任何文字层。"
    )
    if info["skipped_pages"]:
        skipped_label = "、".join(str(n) for n in info["skipped_pages"])
        header += f"\n（第 {skipped_label} 页没有可读内容，已跳过——不要在输出里补这些页。）"
    info["parts"].append({"type": "text", "text": header})
    info["parts"].extend(images)
    info["has_image"] = bool(images)
    return info


def material_parts(
    settings: "Settings",
    material: dict,
    *,
    pages: str | None = None,
    max_pages: int = 6,
    text_limit: int = 40_000,
) -> tuple[list[dict], bool]:
    """把一份材料变成 content parts。返回 (parts, has_image)。"""
    info = material_parts_detail(
        settings, material, pages=pages, max_pages=max_pages, text_limit=text_limit
    )
    return info["parts"], bool(info["has_image"])
