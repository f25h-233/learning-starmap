"""生成 / 替换知识树（设计 §8.1）。

材料到手时：培养方案 → 课程大纲 → 教材，LLM 只负责转格式、分块、去重。
材料没到手时：让模型按学科通用结构生成一副粗骨架，允许粗糙，材料到了整棵换掉。

换树时卡片按「稳定 slug」做 ID 映射，不按语义相似度重挂——语义最近邻挂错是
静默失败，不报错、不抛异常，只会让图慢慢变脏，而你看不见。
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable

from .. import prompts, store
from ..config import Settings
from ..db import insert, utcnow
from ..llm import complete_json
from ..textutil import clean_text, make_slug, outline_entry_count
from .materials import material_parts_detail, read_material_text

MAX_DEPTH = 3  # 章 / 节 / 叶子

SKELETON_NOTE = (
    "这次没有材料，请你按中国工科本科教材的通用章节结构，生成一副**粗骨架**：\n"
    "只到「章 / 大块」级别，允许粗糙、允许不完整——它之后会被材料生成的树整棵替换。"
)

MATERIAL_NOTE = (
    "这次有材料。**以材料为准**：材料里有的章节才写，没写的不要补；\n"
    "材料只到大纲粒度就只给到章/节，不要硬编叶子。"
)


def _gather_parts(
    settings: Settings, materials: Iterable[dict], pages: str | None
) -> tuple[list[dict], bool, list[dict]]:
    """材料 → 消息内容块。返回 (parts, has_content, sources)。

    sources 只记录**真正送出去的扫描页**：source_page → material 的映射靠它。
    模型给出没送过的页码时不能静默写进 node_source。
    """
    parts: list[dict] = []
    has_content = False
    sources: list[dict] = []
    for material in materials:
        info = material_parts_detail(settings, material, pages=pages)
        parts.extend(info["parts"])
        has_content = has_content or bool(info["has_text"] or info["has_image"])
        sources.append(
            {
                "material_id": int(material["id"]),
                "sent_pages": list(info["sent_pages"]),
                "skipped_pages": list(info["skipped_pages"]),
            }
        )
    return parts, has_content, sources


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


def _pick_page(value: Any) -> int | None:
    """模型给的 source_page → 页码。

    只认干净的数字：12 / 12.0 / '12' / 'p.12' / 'P 12' / '第 12 页'。
    '1.2' / '12.0' / '1-2' 一律当没有——不能剥掉非数字再拼接，
    否则 '1.2' 会拼成 12、'12.0' 会拼成 120，恰好撞上真正送出的页，静默写错出处。
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float):
        return int(value) if value.is_integer() and value > 0 else None
    if isinstance(value, str):
        match = re.fullmatch(r"(?:[pP]\.?\s*|第\s*)?(\d+)\s*(?:页)?", value)
        if not match:
            return None
        page = int(match.group(1))
        return page if page > 0 else None
    return None


def _walk(
    conn,
    subject_id: int,
    parent_id: int | None,
    parent_slug: str,
    items: list,
    depth: int,
    origin: str,
    counter: dict,
    source_ctx: dict,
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
        counter["nodes"] += 1
        if kind == "leaf":
            counter["leaves"] += 1
        made += 1

        store.add_alias(conn, node_id, title)
        if given:
            store.add_alias(conn, node_id, given, lang="en")
        for alias in item.get("aliases") or []:
            alias_text = clean_text(alias, 120)
            if alias_text:
                store.add_alias(conn, node_id, alias_text)

        # 模型说这个节点来自哪一页：只认真正送出去的页码；判不了就计数，不静默写
        raw_page = item.get("source_page")
        page = _pick_page(raw_page)
        if page is None:
            # 显式写了 source_page 却解析不出页码（'1.2' / 12.5 / '12.0'…）也算对不上，
            # 否则模型编的花样页码会从统计里消失；字段缺席 / null 才是「没给」。
            if raw_page is not None:
                source_ctx["unmatched"] += 1
        else:
            owners = source_ctx["page_to_materials"].get(page) or []
            if len(owners) == 1:
                conn.execute(
                    "INSERT INTO node_source(node_id, material_id, locator, created_at) VALUES (?,?,?,?)",
                    (node_id, owners[0], f"p.{page}", utcnow()),
                )
                source_ctx["written"] += 1
            else:
                source_ctx["unmatched"] += 1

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
                source_ctx,
            )
    return made


def _leaf_count(items: list, depth: int = 0) -> int:
    """按 _walk 的规则数叶子：depth≥1 且没有下级算叶子；章本身不算。"""
    total = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        children = _children_of(item) if depth + 1 < MAX_DEPTH else []
        if children:
            total += _leaf_count(children, depth + 1)
        elif depth > 0:
            total += 1
    return total


def _drop_leaf_level(chapters: list) -> int:
    """把 section 的 leaves 并进 section 别名，section 自己变叶子。返回删掉的叶子数。"""
    removed = 0
    for chapter in chapters:
        if not isinstance(chapter, dict):
            continue
        for section in _children_of(chapter):
            if not isinstance(section, dict):
                continue
            leaves = _children_of(section)
            if not leaves:
                continue
            aliases = section.get("aliases")
            if not isinstance(aliases, list):
                aliases = []
            for leaf in leaves:
                if not isinstance(leaf, dict):
                    continue
                removed += 1
                title = clean_text(leaf.get("title") or leaf.get("name"), 120)
                if title and title not in aliases:
                    aliases.append(title)
            section["aliases"] = aliases
            for key in ("sections", "children", "leaves"):
                section.pop(key, None)
    return removed


def _drop_section_level(chapters: list) -> int:
    """还不够粗就压到只剩章：section / leaf 的标题全部并进章的别名。"""
    removed = 0
    for chapter in chapters:
        if not isinstance(chapter, dict):
            continue
        children = _children_of(chapter)
        if not children:
            continue
        aliases = chapter.get("aliases")
        if not isinstance(aliases, list):
            aliases = []
        for child in children:
            if not isinstance(child, dict):
                continue
            removed += 1
            title = clean_text(child.get("title") or child.get("name"), 120)
            if title and title not in aliases:
                aliases.append(title)
            for sub in _children_of(child):
                if isinstance(sub, dict):
                    sub_title = clean_text(sub.get("title") or sub.get("name"), 120)
                    if sub_title and sub_title not in aliases:
                        aliases.append(sub_title)
        chapter["aliases"] = aliases
        for key in ("sections", "children", "leaves"):
            chapter.pop(key, None)
    return removed


def _flatten_outline(data: dict, entry_cap: int) -> tuple[int, int]:
    """叶子数超过材料条目数时往下压。返回 (删掉的节点数, 压平的层数 0/1/2)。

    被压掉的标题全部变成上级节点的别名——搜索和卡片重挂还能找到它们，树上看不见而已。
    粒度上宁可偏粗（GC12），需要更细就手动加子节点。
    """
    chapters = data.get("chapters")
    if not isinstance(chapters, list) or entry_cap <= 0:
        return 0, 0
    if _leaf_count(chapters) <= entry_cap:
        return 0, 0
    removed = _drop_leaf_level(chapters)
    levels = 1
    if _leaf_count(chapters) > entry_cap:
        removed += _drop_section_level(chapters)
        levels = 2
    return removed, levels


def _entry_cap(settings: Settings, materials: Iterable[dict]) -> int | None:
    """大纲条目数 = 所有文本材料的条目行数之和；扫描件数不出来，返回 None。"""
    counts: list[int] = []
    for material in materials:
        if not material.get("text_path"):
            continue
        count = outline_entry_count(read_material_text(settings, material))
        if count:
            counts.append(count)
    return sum(counts) if counts else None


def _entry_cap_note(entry_cap: int | None) -> str:
    if not entry_cap:
        return ""
    return (
        f"**材料条目上限：** 这份材料一共 {entry_cap} 个条目，"
        f"整棵树的叶子总数不得超过 {entry_cap}。"
        "条目本身就是大纲粒度时，直接让「节」当叶子，不要往下编更细的知识点；"
        "判不准就并到上一级。"
    )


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
    if material_ids and not materials:
        raise ValueError("指定的材料不存在")
    parts, has_content, sources = _gather_parts(settings, materials, pages)
    if materials and not has_content:
        skipped = sorted({p for item in sources for p in item["skipped_pages"]})
        if skipped:
            detail = "、".join(str(p) for p in skipped)
            raise ValueError(f"所选材料没有可读内容（空白页已跳过：{detail}），没有调用模型")
        raise ValueError("所选材料没有可读内容，没有调用模型")
    mode = "material" if materials else "skeleton"
    entry_cap = _entry_cap(settings, materials)
    entry_cap_note = _entry_cap_note(entry_cap)

    prompt = prompts.render(
        "tree",
        subject_name=subject["name"],
        mode_note=MATERIAL_NOTE if materials else SKELETON_NOTE,
        entry_cap_note=entry_cap_note,
    )

    build_id = insert(
        conn,
        "tree_build",
        {
            "subject_id": subject_id,
            "status": "running",
            "mode": mode,
            "model": settings.model_label("tree"),
            "material_ids": json.dumps(material_ids) if material_ids else None,
            "prompt_version": prompts.version("tree"),
            "created_at": utcnow(),
        },
    )
    conn.commit()

    try:
        content = [{"type": "text", "text": prompt}, *parts]
        data, result = complete_json(
            "tree",
            [{"role": "user", "content": content}],
            settings,
            validate=_validate,
            # 预算走配置（`[llm].tree`，默认 16000）：一整本书的 TOC 可能
            # 上百个叶子，8000 会截断。
            max_tokens=settings.token_budget("tree"),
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

    flattened_nodes, flattened_levels = _flatten_outline(data, entry_cap or 0)

    old_nodes: list[dict] = []
    if replace:
        old_nodes = store.rows(
            conn,
            "SELECT id, slug FROM node WHERE subject_id = ? AND status = 'active' AND kind <> 'inbox'",
            (subject_id,),
        )

    counter = {"nodes": 0, "leaves": 0}
    source_ctx = {"page_to_materials": {}, "written": 0, "unmatched": 0}
    for item in sources:
        for page in item["sent_pages"]:
            source_ctx["page_to_materials"].setdefault(int(page), []).append(int(item["material_id"]))
    try:
        with conn:
            if old_nodes:
                # replace 时新节点必须拿到原 slug，否则 _unique_slug 会加 -2，
                # _remap_cards 按旧 slug 查到的是旧节点自身，卡片会被静默脱离树。
                for old in old_nodes:
                    conn.execute(
                        "UPDATE node SET slug = ? WHERE id = ?",
                        (f"{old['slug']}__old_{build_id}", int(old["id"])),
                    )
            made = _walk(
                conn,
                subject_id,
                None,
                "",
                list(data.get("chapters") or []),
                0,
                mode,
                counter,
                source_ctx,
            )
            unresolved = _remap_cards(conn, subject_id, build_id, old_nodes) if old_nodes else []
            conn.execute(
                "UPDATE tree_build SET status = 'done', node_count = ?, finished_at = ? WHERE id = ?",
                (counter["nodes"], utcnow(), build_id),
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
        "nodes": counter["nodes"],
        "leaves": counter["leaves"],
        "entry_cap": entry_cap,
        "flattened_nodes": flattened_nodes,
        "flattened_levels": flattened_levels,
        "unresolved_remaps": len(unresolved),
        "sources_written": source_ctx["written"],
        "sources_unmatched": source_ctx["unmatched"],
        "skipped_pages": sorted({p for item in sources for p in item["skipped_pages"]}),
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
