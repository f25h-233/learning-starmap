#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T1（第二轮）：空白页墨迹检测 —— 空白页在送模型之前被拦下。"""

from __future__ import annotations

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from PIL import Image, ImageDraw

settings = harness.temp_settings()
harness.client(settings)  # create_app 会跑迁移、种两个学科

from app import db, store
from app.services import materials as materials_svc


def make_pdf(kinds: list[str]) -> bytes:
    """纯图 PDF：'ink' = 一条条黑色横线；'blank' = 纯白。没有文字层。"""
    images = []
    for kind in kinds:
        image = Image.new("RGB", (800, 1000), "white")
        if kind == "ink":
            draw = ImageDraw.Draw(image)
            for y in range(100, 900, 20):
                draw.rectangle([60, y, 740, y + 8], fill="black")
        images.append(image)
    buf = io.BytesIO()
    images[0].save(buf, format="PDF", save_all=True, append_images=images[1:], resolution=72)
    return buf.getvalue()


def image_bytes(kind: str) -> bytes:
    image = Image.new("RGB", (800, 1000), "white")
    if kind == "ink":
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, 0, 800, 100], fill="black")  # 12.5% 墨迹
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
settings.materials_dir.mkdir(parents=True, exist_ok=True)

print("① ink_ratio：空白 vs 有墨")
harness.check("空白页墨迹 = 0", materials_svc.ink_ratio(image_bytes("blank")) == 0.0,
              str(materials_svc.ink_ratio(image_bytes("blank"))))
ink = materials_svc.ink_ratio(image_bytes("ink"))
harness.check("有墨页墨迹 > 1%", ink > 0.01, str(ink))

print("② 第 1 页空白、第 2 页有内容：只送第 2 页")
blank_pdf_bytes = make_pdf(["blank", "ink"])
material = materials_svc.save_material(conn, settings, mid, "blank.pdf", blank_pdf_bytes)
harness.check("材料状态是 scanned", material["status"] == "scanned", str(material))
info = materials_svc.material_parts_detail(settings, material, pages="1,2")
harness.check("只送第 2 页", info["sent_pages"] == [2], str(info))
harness.check("第 1 页记为跳过", info["skipped_pages"] == [1], str(info))
image_parts = [p for p in info["parts"] if p["type"] == "image_url"]
harness.check("只产生一张图", len(image_parts) == 1, str(len(image_parts)))
harness.check("头文本说明跳过", "第 1 页没有可读内容" in info["parts"][0]["text"],
              info["parts"][0]["text"])
parts, has_image = materials_svc.material_parts(settings, material, pages="1,2")
harness.check("material_parts 保持(parts, has_image)二元返回",
              isinstance(parts, list) and has_image is True, str((len(parts), has_image)))

print("③ 全是空白：没有图，也没有文字")
allblank = materials_svc.save_material(conn, settings, mid, "allblank.pdf", make_pdf(["blank", "blank"]))
info2 = materials_svc.material_parts_detail(settings, allblank, pages="1,2")
harness.check("has_image False", info2["has_image"] is False, str(info2))
harness.check("has_text False", info2["has_text"] is False, str(info2))
harness.check("两页都跳过", info2["skipped_pages"] == [1, 2], str(info2))
harness.check("没有任何 image part",
              all(p["type"] != "image_url" for p in info2["parts"]), str(info2["parts"]))

conn.close()
raise SystemExit(harness.finish("T1 空白页防线"))
