"""从教材目录文本确定性建树（不经模型）。

设计文档 §8.1 的原话：有材料时，树是「把材料搬进结构里」，不是让模型凭空想一个学科。
目录本身已经是层级结构，连转格式都不需要——直接搬运，一个模型调用都不发。

格式见 data/imports/gaoshu-shang-toc.md：
    不缩进 = 章；两个空格 = 节；四个空格 = 知识点；行尾 `| 页码`

用法：
    .venv\\Scripts\\python.exe scripts/import_toc.py --file data/imports/gaoshu-shang-toc.md --subject math
    .venv\\Scripts\\python.exe scripts/import_toc.py --file data/imports/python-toc.md --subject python `
        --title "Python语言程序设计基础（第3版）· 目录"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from app import db, store  # noqa: E402
from app.config import load_settings  # noqa: E402
from app.services import materials as materials_svc  # noqa: E402
from app.textutil import norm_alias, slugify_ascii  # noqa: E402


def parse(path: Path) -> list[dict]:
    roots: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()
        if "|" in body:
            title, _, page = body.rpartition("|")
            title, page = title.strip(), page.strip()
        else:
            title, page = body, ""
        node = {"title": title, "page": page, "children": []}
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if stack:
            stack[-1][1]["children"].append(node)
        else:
            roots.append(node)
        stack.append((indent, node))
    return roots


def _appendix_slug(title: str) -> str:
    """附录A/B/C 各自一个 slug。

    第一版把所有附录都写成同一个 `appendix`，于是第二份起会被 node_by_slug
    判成「已存在」而被静默跳过——高数只有一个附录，Python 教材有三个才暴露。
    """
    segment = slugify_ascii(title.replace("附录", "appendix-", 1))
    return segment or "appendix"


def aliases_for(title: str) -> list[str]:
    """中文序号 + 全角/半角等写法都收进来，方便以后按名字找回同一个节点。"""
    out = [title]
    # 「第1章 函数与极限」→「第1章」「第一章」
    head, _, rest = title.partition(" ")
    if head.startswith("第") and (head.endswith("章") or head.endswith("节")):
        out.append(head)
        digits = head[1:-1]
        if digits.isdigit():
            mapping = "零一二三四五六七八九十"
            n = int(digits)
            if 1 <= n <= 10:
                cn = "十" if n == 10 else mapping[n]
                out.append(head.replace(digits, cn))
    if rest:
        out.append(rest)
    return [a for a in dict.fromkeys(out) if a.strip()]


def title_from_file(path: Path) -> str:
    """没有 --title 时，用文件首行注释当标题（`# 高等数学（上册）第八版 · 目录`）。"""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
        if line.strip() and not line.startswith("#"):
            break
    return f"{path.stem} · 目录"


def walk(
    conn,
    subject_id: int,
    nodes: list[dict],
    parent_id: int | None,
    parent_slug: str,
    depth: int,
    material_id: int,
    counters: dict,
) -> None:
    for index, node in enumerate(nodes, start=1):
        title: str = node["title"]
        children: list[dict] = node["children"]

        if depth == 0:
            slug = _appendix_slug(title) if title.startswith("附录") else f"ch{index:02d}"
        elif depth == 1:
            slug = f"{parent_slug}.s{index:02d}"
        else:
            slug = f"{parent_slug}.t{index:02d}"

        if depth == 0:
            kind = "chapter"
        elif depth == 1:
            kind = "section" if children else "leaf"
        else:
            kind = "leaf"

        existing = store.node_by_slug(conn, subject_id, slug)
        if existing:
            node_id = int(existing["id"])
            counters["skipped"] += 1
        else:
            node_id = store.insert_node(
                conn,
                subject_id,
                title,
                parent_id=parent_id,
                slug=slug,
                kind=kind,
                summary=None,
                sort_order=index,
                origin="material",
            )
            counters["created"] += 1
            counters[{"chapter": "chapter", "section": "section", "leaf": "leaves"}[kind]] += 1
            for alias in aliases_for(title):
                store.add_alias(conn, node_id, alias)
            conn.execute(
                "INSERT INTO node_source(node_id, material_id, locator, created_at) VALUES (?,?,?,?)",
                (node_id, material_id, f"目录 p.{node['page']}" if node["page"] else None, db.utcnow()),
            )

        if children:
            walk(conn, subject_id, children, node_id, slug, depth + 1, material_id, counters)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="data/imports/gaoshu-shang-toc.md")
    ap.add_argument("--subject", default="math")
    ap.add_argument("--title", default=None, help="材料标题；不给就用文件名")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    settings = load_settings(args.config)
    path = Path(args.file)
    if not path.is_absolute():
        path = ROOT / path
    if not path.is_file():
        print(f"目录文件不存在：{path}", file=sys.stderr)
        return 1

    tree = parse(path)
    print(f"解析到 {len(tree)} 个顶层条目：{[n['title'] for n in tree]}")

    conn = db.connect(settings.db_path)
    try:
        db.migrate(conn)
        subject = store.get_subject(conn, args.subject)
        if subject is None:
            print(f"学科不存在：{args.subject}", file=sys.stderr)
            return 1

        material = materials_svc.save_material(
            conn,
            settings,
            int(subject["id"]),
            path.name,
            path.read_bytes(),
            kind="textbook",
            title=args.title or title_from_file(path),
        )
        print(f"材料 #{material['id']} {material['title']}（{material['status']}，{material['text_chars']} 字）")

        counters = {"created": 0, "skipped": 0, "chapter": 0, "section": 0, "leaves": 0}
        with conn:
            walk(conn, int(subject["id"]), tree, None, "", 0, int(material["id"]), counters)
        conn.commit()

        print(
            f"建树完成：新建 {counters['created']} 个节点"
            f"（章 {counters['chapter']} / 节 {counters['section']} / 叶子 {counters['leaves']}），"
            f"跳过已存在 {counters['skipped']} 个"
        )
        print("统计：", store.subject_stats(conn, int(subject["id"])))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
