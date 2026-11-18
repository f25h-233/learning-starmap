#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""垂直切片冒烟测试。

验收标准（设计文档里写死的那条）：
    上传一段材料 → 出粗骨架树 → 聊一轮 → 从中抽出一张卡
    → 这张卡挂到树上某个节点、并且看得见

用 mock provider 跑，不联网、不花钱、可重复。
    .venv/Scripts/python.exe tests/smoke_slice.py [--keep]
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

TMP = Path(tempfile.mkdtemp(prefix="starmap-smoke-"))
os.environ["STARMAP_CONFIG"] = str(ROOT / "tests" / "config.mock.toml")
os.environ["STARMAP_DATA_DIR"] = str(TMP)

from fastapi.testclient import TestClient  # noqa: E402

from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402

FAILURES: list[str] = []


def check(label: str, condition: object, detail: str = "") -> None:
    ok = bool(condition)
    mark = "PASS" if ok else "FAIL"
    line = f"  [{mark}] {label}"
    if detail and not ok:
        line += f"  ← {detail}"
    print(line)
    if not ok:
        FAILURES.append(label)


def main() -> int:
    settings = load_settings(os.environ["STARMAP_CONFIG"])
    app = create_app(settings)
    client = TestClient(app)

    print(f"临时数据目录：{TMP}")
    print("\n① 服务起来了吗")
    health = client.get("/api/health")
    check("GET /api/health 200", health.status_code == 200, health.text[:300])
    body = health.json()
    check("科目已种子化", len(body.get("subjects", [])) >= 2, str(body.get("subjects")))
    math_id = 1

    print("\n② 上传一段材料")
    fixture = ROOT / "tests" / "fixtures" / "syllabus-gaoshu.md"
    with fixture.open("rb") as fh:
        upload = client.post(
            "/api/materials",
            files={"file": (fixture.name, fh.read(), "text/markdown")},
            data={"subject_id": str(math_id), "kind": "syllabus", "title": "高数上册大纲（测试夹具）"},
        )
    check("POST /api/materials 200", upload.status_code == 200, upload.text[:500])
    material = upload.json().get("material", {})
    check("材料状态 parsed", material.get("status") == "parsed", str(material))
    check("解析出文字", (material.get("text_chars") or 0) > 100, str(material.get("text_chars")))

    print("\n③ 用材料生成树")
    build = client.post(
        "/api/tree/build",
        json={"subject_id": math_id, "material_ids": [material["id"]], "replace": False},
    )
    check("POST /api/tree/build 200", build.status_code == 200, build.text[:800])
    built = build.json()
    check("树节点数 > 0", built.get("nodes", 0) > 0, str(built))
    check("模式 = material", built.get("mode") == "material", str(built))

    tree = client.get(f"/api/tree/{math_id}").json()
    leaves = []

    def walk(nodes):
        for node in nodes:
            if node["kind"] in ("leaf", "inbox"):
                leaves.append(node)
            walk(node.get("children") or [])

    walk(tree.get("tree") or [])
    leaf_by_slug = {n["slug"]: n for n in leaves}
    check("叶子已建出来", len(leaves) >= 2, str([n["slug"] for n in leaves]))
    target_slug = "ch02-derivative.rules.lhopital"
    check(f"稳定 slug 可寻址（{target_slug}）", target_slug in leaf_by_slug, str(list(leaf_by_slug)))

    print("\n④ 开一个会话，聊一轮")
    session_resp = client.post("/api/sessions", json={"subject_id": math_id, "title": "洛必达"})
    session_id = session_resp.json()["session_id"]
    turn = client.post(
        f"/api/chat/{session_id}/turn",
        json={"text": "lim(x→0) sin x / x 怎么做？我直接把 0 代进去了，得到 0/0。", "extract": False},
    )
    check("POST turn 200", turn.status_code == 200, turn.text[:800])
    payload = turn.json()
    check("助手有回复", bool(payload.get("message", {}).get("content")), str(payload)[:300])
    extract_resp = client.post(f"/api/sessions/{session_id}/extract")
    check("POST extract 200", extract_resp.status_code == 200, extract_resp.text[:500])
    extraction = extract_resp.json() if extract_resp.status_code == 200 else {}
    cards = extraction.get("cards") or []
    check("抽出了至少一张卡", len(cards) >= 1, str(extraction))

    print("\n⑤ 卡片已挂到树上（此时是草稿）")
    card_id = cards[0]["id"]
    check("卡挂到了目标知识点", cards[0].get("node_id") == leaf_by_slug[target_slug]["id"], str(cards[0]))
    check("不是掉进未归类", cards[0].get("unclassified") is False, str(cards[0]))
    chat_page = client.get(f"/chat?session_id={session_id}")
    check("聊天页能看到这张卡", cards[0]["title"] in chat_page.text, "页面上没出现卡片标题")
    active_now = client.get(f"/cards?subject=math&status=active")
    check("抽出来就直接在卡库里（自动收下）", cards[0]["title"] in active_now.text)

    print("\n⑥ 自动收下 + 撤销窗口")
    card = client.get(f"/api/cards/{card_id}").json()
    check("卡片状态 = active", card.get("status") == "active", str(card.get("status")))
    check("accepted_by = auto", card.get("accepted_by") == "auto", str(card.get("accepted_by")))
    undo = client.post(f"/api/cards/{card_id}/undo")
    check("撤销 200", undo.status_code == 200, undo.text[:300])
    again = client.post(f"/api/cards/{card_id}/confirm")
    check("再收下 200", again.status_code == 200, again.text[:300])
    card = client.get(f"/api/cards/{card_id}").json()
    check("恢复 active", card.get("status") == "active", str(card.get("status")))
    check("卡片有主节点", bool(card.get("nodes")), str(card.get("nodes")))
    if card.get("nodes"):
        check("主节点 slug 对得上", card["nodes"][0]["slug"] == target_slug, str(card["nodes"][0]))

    print("\n⑦ 树上看得见")
    node_id = leaf_by_slug[target_slug]["id"]
    node_page = client.get(f"/node/{node_id}")
    check("GET /node 200", node_page.status_code == 200, str(node_page.status_code))
    check("节点页列出这张卡", cards[0]["title"] in node_page.text, "节点页没有这张卡")
    tree_page = client.get("/tree")
    check("GET /tree 200", tree_page.status_code == 200, str(tree_page.status_code))
    card_page = client.get(f"/card/{card_id}")
    check("GET /card 200", card_page.status_code == 200, str(card_page.status_code))
    check("卡片页显示触发", "分子分母同时趋于零" in card_page.text)
    cards_page = client.get("/cards?subject=math&status=active")
    check("卡库里能搜到", cards[0]["title"] in cards_page.text)

    print("\n⑧ 检索")
    search = client.get("/api/search", params={"q": "洛必达", "subject_id": math_id})
    check("GET /api/search 200", search.status_code == 200, search.text[:300])
    found_nodes = [n["slug"] for n in search.json().get("nodes", [])]
    check("关键词能搜到知识点", target_slug in found_nodes, str(found_nodes))

    print("\n⑨ 数据库记账")
    from app import db as appdb

    conn = appdb.connect(settings.db_path)
    try:
        calls = appdb.scalar(conn, "SELECT COUNT(*) FROM llm_call WHERE status='ok'", (), 0)
        check("llm_call 有成功记录", calls >= 3, f"只有 {calls} 条")
        ev = appdb.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE card_id = ?", (card_id,), 0)
        check("证据表有来源记录", ev >= 1, f"{ev} 条")
        prob = appdb.scalar(conn, "SELECT COUNT(*) FROM problem", (), 0)
        check("题目已抽出", prob >= 1, f"{prob} 条")
    finally:
        conn.close()

    print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} 项没过 → {FAILURES}")
        return 1
    print("全部通过：材料 → 树 → 聊天 → 抽卡 → 挂节点 → 看得见，这条线通了。")
    return 0


if __name__ == "__main__":
    keep = "--keep" in sys.argv
    code = main()
    if keep:
        print(f"\n保留临时目录：{TMP}")
    else:
        shutil.rmtree(TMP, ignore_errors=True)
    raise SystemExit(code)
