"""生成 / 替换知识树（设计 §8.1）。

材料到手时：培养方案 → 课程大纲 → 教材，LLM 只负责转格式、分块、去重。
材料没到手时：让模型按学科通用结构生成一副粗骨架，允许粗糙，材料到了整棵换掉。

换树时卡片按「稳定 slug」做 ID 映射，不按语义相似度重挂——语义最近邻挂错是
静默失败，不报错、不抛异常，只会让图慢慢变脏，而你看不见。
"""

from __future__ import annotations

import json
from typing import Any, Iterable

from .. import prompts, store
from ..config import Settings
from ..db import insert, utcnow
from ..llm import complete_json
from ..textutil import clean_text, make_slug
from .materials import material_parts

MAX_DEPTH = 3  # 章 / 节 / 叶子

SKELETON_NOTE = (
    "这次没有材料，请你按中国工科本科教材的通用章节结构，生成一副**粗骨架**：\n"
    "只到「章 / 大块」级别，允许粗糙、允许不完整——它之后会被材料生成的树整棵替换。"
)

MATERIAL_NOTE = (
    "这次有材料。**以材料为准**：材料里有的章节才写，没写的不要补；\n"
    "材料只到大纲粒度就只给到章/节，不要硬编叶子。"
)


def _gather_parts(settings: Settings, materials: Iterable[dict], pages: str | None) -> tuple[list[dict], bool]:
    """材料 → 消息内容块。文本材料给文本，扫描件给扫描页的图，两者一视同仁。"""
    parts: list[dict] = []
    has_image = False
    for material in materials:
        material_parts_list, is_image = material_parts(settings, material, pages=pages)
        parts.extend(material_parts_list)
        has_image = has_image or is_image
    return parts, has_image


def _validate(data: Any) -> None:
    if not isinstance(data, dict):
        raise ValueError("顶层必须是对象")
    chapters = data.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise ValueError("chapters 必须是非空数组")
    for chapter in chapters[:1]:
        if not isinstance(chapter, dict) or not (chapter.get("title") or chapter.get("name")):
            raise ValueError("chapter 缺少 title")


def _children_of(item: dict) -> list:
    for key in ("sections", "children", "leaves"):
        value = item.get(key)
        if isinstance(value, list) and value:
            return value
    return []


def _walk(
    conn,
    subject_id: int,
    parent_id: int | None,
    parent_slug: str,
    items: list,
    depth: int,
    origin: str,
    counter: list[int],
) -> int:
    made = 0
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        title = clean_text(item.get("title") or item.get("name"), 200)
        if not title:
            continue
        children = _children_of(item) if depth + 1 < MAX_DEPTH else []
        if children:
            kind = "chapter" if depth == 0 else "section"
        else:
            kind = "leaf" if depth > 0 else "chapter"

        given = clean_text(item.get("slug"), 80) or None
        slug = make_slug(parent_slug, title, given)
        node_id = store.insert_node(
            conn,
            subject_id,
            title,
            parent_id=parent_id,
            slug=slug,
            kind=kind,
            summary=clean_text(item.get("summary"), 500) or None,
            sort_order=index,
            origin=origin,
        )
        node = store.node_by_id(conn, node_id)
        counter[0] += 1
        made += 1

        store.add_alias(conn, node_id, title)
        if given:
            store.add_alias(conn, node_id, given, lang="en")
        for alias in item.get("aliases") or []:
            alias_text = clean_text(alias, 120)
            if alias_text:
                store.add_alias(conn, node_id, alias_text)

        if children:
            made += _walk(
                conn,
                subject_id,
                node_id,
                str(node["slug"]),
                children,
                depth + 1,
                origin,
                counter,
            )
    return made


def _remap_cards(conn, subject_id: int, build_id: int, old_nodes: list[dict]) -> list[dict]:
    """旧节点 → 新节点。slug 相同直接对接；对不上的记录一条待人工确认。"""
    unresolved: list[dict] = []
    for old in old_nodes:
        new = store.node_by_slug(conn, subject_id, str(old["slug"]))
        if new is not None:
            # 先删掉会撞 UNIQUE(card_id, node_id) 的那些，再整体改指向
            conn.execute(
                "DELETE FROM card_node WHERE node_id = ? AND card_id IN "
                "(SELECT card_id FROM card_node WHERE node_id = ?)",
                (old["id"], new["id"]),
            )
            conn.execute("UPDATE card_node SET node_id = ? WHERE node_id = ?", (new["id"], old["id"]))
            conn.execute(
                "INSERT INTO node_remap(tree_build_id, from_node_id, to_node_id, method, confidence, confirmed, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (build_id, old["id"], new["id"], "slug", 1.0, 1, utcnow()),
            )
        else:
            unresolved.append(old)
            conn.execute(
                "INSERT INTO node_remap(tree_build_id, from_node_id, to_node_id, method, confidence, confirmed, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (build_id, old["id"], None, "semantic", None, 0, utcnow()),
            )
        conn.execute("UPDATE node SET status = 'retired', updated_at = ? WHERE id = ?", (utcnow(), old["id"]))
    return unresolved


def build_tree(
    conn,
    settings: Settings,
    subject_id: int,
    material_ids: list[int] | None = None,
    *,
    replace: bool = False,
    pages: str | None = None,
) -> dict:
    subject = store.get_subject(conn, subject_id)
    if subject is None:
        raise ValueError(f"学科不存在：{subject_id}")

    materials = store.materials_by_ids(conn, material_ids or [])
    parts, has_image = _gather_parts(settings, materials, pages)
    mode = "material" if materials else "skeleton"

    # 材料里有扫描页 → 换能看图的模型；纯文本材料仍走 tree 那条。
    task = "vision" if has_image else "tree"

    prompt = prompts.render(
        "tree",
        subject_name=subject["name"],
        mode_note=MATERIAL_NOTE if materials else SKELETON_NOTE,
    )

    build_id = insert(
        conn,
        "tree_build",
        {
            "subject_id": subject_id,
            "status": "running",
            "mode": mode,
            "model": settings.model_label(task),
            "material_ids": json.dumps(material_ids) if material_ids else None,
            "prompt_version": prompts.version("tree"),
            "created_at": utcnow(),
        },
    )
    conn.commit()

    try:
        content = [{"type": "text", "text": prompt}, *parts]
        data, result = complete_json(
            task,
            [{"role": "user", "content": content}],
            settings,
            validate=_validate,
            max_tokens=16000,  # 一整本书的 TOC 可能上百个叶子，8000 会截断
            temperature=0.2,
            conn=conn,
        )
    except Exception as exc:
        with conn:
            conn.execute(
                "UPDATE tree_build SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
                (str(exc)[:2000], utcnow(), build_id),
            )
        raise

    old_nodes: list[dict] = []
    if replace:
        old_nodes = store.rows(
            conn,
            "SELECT id, slug FROM node WHERE subject_id = ? AND status = 'active' AND kind <> 'inbox'",
            (subject_id,),
        )

    counter = [0]
    try:
        with conn:
            made = _walk(
                conn,
                subject_id,
                None,
                "",
                list(data.get("chapters") or []),
                0,
                mode,
                counter,
            )
            unresolved = _remap_cards(conn, subject_id, build_id, old_nodes) if old_nodes else []
            conn.execute(
                "UPDATE tree_build SET status = 'done', node_count = ?, finished_at = ? WHERE id = ?",
                (made, utcnow(), build_id),
            )
    except Exception as exc:
        with conn:
            conn.execute(
                "UPDATE tree_build SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
                (str(exc)[:2000], utcnow(), build_id),
            )
        raise

    # 树建好后把节点索引进关键词/向量两路（失败不影响主流程）
    _index_nodes(conn, settings, subject_id)

    return {
        "tree_build_id": build_id,
        "mode": mode,
        "nodes": counter[0],
        "unresolved_remaps": len(unresolved),
        "model": result.model,
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
    }


def _index_nodes(conn, settings: Settings, subject_id: int) -> None:
    from .. import embed  # 局部导入，避免没装 sqlite-vec 时影响模块加载

    nodes = store.rows(
        conn,
        "SELECT id, title, COALESCE(summary, '') AS summary FROM node WHERE subject_id = ? AND status = 'active'",
        (subject_id,),
    )
    for node in nodes:
        text = f"{node['title']} {node['summary']}".strip()
        if text:
            embed.index_item(conn, settings, f"node:{node['id']}", text)


def tree_payload(conn, subject_id: int) -> dict:
    subject = store.get_subject(conn, subject_id)
    return {
        "subject": subject,
        "tree": store.node_tree(conn, subject_id),
        "counts": store.node_card_counts(conn, subject_id),
        "stats": store.subject_stats(conn, subject_id),
    }
