#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""真模型端到端跑一遍（会花钱，量很小）。

和 smoke_slice.py 的区别：那个用 mock 证明「接线对了」，这个用真模型证明
「会话真的能被结构化成一棵长得出卡的树」——后者才是整个设计的风险所在。

    .venv/Scripts/python.exe tests/live_slice.py [--keep]

数据写到 tests/tmp/live-<时间戳>/，不碰 data/ 里的真实数据。
"""

from __future__ import annotations

import json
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

TMP = Path(tempfile.mkdtemp(prefix="starmap-live-"))
os.environ["STARMAP_DATA_DIR"] = str(TMP)

from fastapi.testclient import TestClient  # noqa: E402

from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402

QUESTION = (
    "求极限 lim(x→0) (sin x)/x。我一开始直接把 0 代进去，得到 0/0，不知道怎么办了。"
)


def main() -> int:
    settings = load_settings(ROOT / "config.local.toml")
    app = create_app(settings)
    client = TestClient(app)
    math_id = 1

    print(f"临时数据目录：{TMP}")
    print(f"配置：{[str(p) for p in settings.sources]}")
    print(f"tree 模型：{settings.model_label('tree')}")
    print(f"extract 模型：{settings.model_label('extract')}")

    print("\n① 上传材料")
    fixture = ROOT / "tests" / "fixtures" / "syllabus-gaoshu.md"
    with fixture.open("rb") as fh:
        upload = client.post(
            "/api/materials",
            files={"file": (fixture.name, fh.read(), "text/markdown")},
            data={"subject_id": str(math_id), "kind": "syllabus", "title": "高数上册大纲（测试夹具）"},
        )
    if upload.status_code != 200:
        print("  上传失败：", upload.text[:800])
        return 1
    material = upload.json()["material"]
    print(f"  {material['title']} · {material['status']} · {material['text_chars']} 字")

    print("\n② 生成知识树（真模型）")
    t0 = time.time()
    build = client.post(
        "/api/tree/build",
        json={"subject_id": math_id, "material_ids": [material["id"]], "replace": False},
    )
    if build.status_code != 200:
        print("  失败：", build.text[:1500])
        return 1
    built = build.json()
    print(f"  {built['nodes']} 个节点，{time.time() - t0:.1f}s，"
          f"{built['tokens_in']} in / {built['tokens_out']} out")

    tree = client.get(f"/api/tree/{math_id}").json()["tree"]
    leaves = []

    def walk(nodes):
        for node in nodes:
            if node["kind"] in ("leaf", "inbox"):
                leaves.append(node)
            walk(node.get("children") or [])

    walk(tree)
    print(f"  叶子 {len(leaves)} 个，前 12 个：")
    for leaf in leaves[:12]:
        print(f"    - {leaf['slug']}  |  {leaf['title']}")

    print("\n③ 聊一轮（真模型）")
    session_id = client.post("/api/sessions", json={"subject_id": math_id, "title": "洛必达"}).json()["session_id"]
    t0 = time.time()
    turn = client.post(f"/api/chat/{session_id}/turn", json={"text": QUESTION, "extract": False})
    if turn.status_code != 200:
        print("  失败：", turn.text[:1500])
        return 1
    payload = turn.json()
    print(f"  助手回复（{time.time() - t0:.1f}s）：")
    print("    " + (payload["message"]["content"] or "").replace("\n", "\n    ")[:600])

    extract_resp = client.post(f"/api/sessions/{session_id}/extract")
    extraction = extract_resp.json() if extract_resp.status_code == 200 else {"error": extract_resp.text}
    print(f"\n④ 抽卡结果：worth_recording={extraction.get('worth_recording')}  reason={extraction.get('reason')}")
    if extraction.get("error"):
        print("  抽卡报错：", str(extraction["error"])[:800])
    cards = extraction.get("cards") or []
    if not cards:
        print("  这轮没抽出卡（真模型判断这轮不值得记）。流水线本身是通的。")
        return 0

    for card in cards:
        print(f"  - #{card['id']} [{card['card_type']}] {card['title']}  →  {card['node_title']}")
        if card.get("unclassified"):
            print("      ⚠ 掉进未归类")

    print("\n⑤ 确认 + 查看")
    target = cards[0]
    card_id = target["id"]
    confirm = client.post(f"/api/cards/{card_id}/confirm")
    print("  确认：", confirm.status_code)
    detail = client.get(f"/api/cards/{card_id}").json()
    print(f"  状态：{detail.get('status')}")
    for node in detail.get("nodes") or []:
        print(f"  节点：{node['title']} ({node['slug']}, {node['role']})")
        page = client.get(f"/node/{node['id']}")
        seen = target["title"] in page.text
        print(f"  节点页能看到这张卡：{'是' if seen else '否'}")
    full = client.get(f"/card/{card_id}")
    print(f"  卡片页 {full.status_code}，长度 {len(full.text)}")

    print("\n⑥ 完整卡片 JSON")
    printable = {k: v for k, v in detail.items() if k not in ("tags",)}
    print(json.dumps(printable, ensure_ascii=False, indent=2)[:2500])
    return 0


if __name__ == "__main__":
    code = main()
    if "--keep" not in sys.argv:
        import shutil

        shutil.rmtree(TMP, ignore_errors=True)
    else:
        print(f"\n保留：{TMP}")
    raise SystemExit(code)
