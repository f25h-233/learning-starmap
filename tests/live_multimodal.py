#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""原生多模态端到端：图片本身就是输入，不做 OCR 中转。

两件事：
  ① 材料是扫描件 → 直接把目录页的**图**交给视觉模型，让它直接出树 JSON；
  ② 聊天带图 → 图片作为 content part 跟文字一起进去，模型回看图作答。

    .venv\\Scripts\\python.exe tests/live_multimodal.py [--keep]
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

TMP = Path(tempfile.mkdtemp(prefix="starmap-mm-"))
os.environ["STARMAP_DATA_DIR"] = str(TMP)

from fastapi.testclient import TestClient  # noqa: E402

from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.materials import page_image, page_count  # noqa: E402

PDF = Path(r"D:\download\a\高等数学 上册 第八版 (同济大学数学科学院 编) (z-library.sk, 1lib.sk, z-lib.sk).pdf")


def main() -> int:
    settings = load_settings(ROOT / "config.local.toml")
    client = TestClient(create_app(settings))
    print(f"临时目录：{TMP}")
    print(f"vision 模型：{settings.model_label('vision')}")

    print("\n① 上传扫描版 PDF")
    with PDF.open("rb") as fh:
        resp = client.post(
            "/api/materials",
            files={"file": (PDF.name, fh.read(), "application/pdf")},
            data={"subject_id": "1", "kind": "textbook", "title": "高等数学 上册 第八版"},
        )
    if resp.status_code != 200:
        print("  失败：", resp.text[:800])
        return 1
    material = resp.json()["material"]
    print(f"  #{material['id']} {material['title']}")
    print(f"  状态 = {material['status']}（scanned 表示只有图），页数 = {material['page_count']}")
    print(f"  备注：{material['parse_note']}")

    print("\n② 直接拿目录页的图去生成树（不 OCR）")
    started = time.time()
    build = client.post(
        "/api/tree/build",
        json={"subject_id": 1, "material_ids": [material["id"]], "replace": False, "pages": "12-16"},
    )
    if build.status_code != 200:
        print("  失败：", build.text[:1500])
        return 1
    built = build.json()
    print(f"  {built['nodes']} 个节点，{time.time() - started:.1f}s，"
          f"{built['tokens_in']} in / {built['tokens_out']} out，mode={built['mode']}")

    tree = client.get("/api/tree/1").json()["tree"]
    for chapter in tree[:8]:
        kids = chapter.get("children") or []
        print(f"  - {chapter['title']}  ({len(kids)} 个子节点)")
        for section in kids[:3]:
            print(f"      {section['title']}")

    print("\n③ 聊天带一张图（第 129 页，洛必达法则）")
    image = page_image(PDF, 129)
    if not image:
        print("  取图失败")
        return 1
    shot = TMP / "p129.jpg"
    shot.write_bytes(image)
    with shot.open("rb") as fh:
        up = client.post("/api/images", files={"file": ("p129.jpg", fh.read(), "image/jpeg")})
    print(f"  图片上传：{up.status_code}，{len(image) / 1024:.0f} KB")

    session_id = client.post("/api/sessions", json={"subject_id": 1, "title": "看图问"}).json()["session_id"]
    started = time.time()
    turn = client.post(
        f"/api/chat/{session_id}/turn",
        json={
            "text": "这一页讲的是什么？用两句话概括，并指出它属于哪一章哪一节。",
            "extract": False,
            "image_paths": [up.json()["path"]],
        },
    )
    if turn.status_code != 200:
        print("  失败：", turn.text[:1500])
        return 1
    answer = turn.json()["message"]["content"]
    print(f"  {time.time() - started:.1f}s，模型 = {turn.json().get('model')}")
    print("  " + answer.replace("\n", "\n  ")[:700])
    return 0


if __name__ == "__main__":
    code = main()
    if "--keep" not in sys.argv:
        import shutil

        shutil.rmtree(TMP, ignore_errors=True)
    else:
        print(f"\n保留：{TMP}")
    raise SystemExit(code)
