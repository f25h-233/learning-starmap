# M1 第二轮 · 空白页 / 树粒度 / 选区图片（M1 收口）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 M1 剩下的三个缺口补上——空白页在送模型前被拦下、树粒度不再比大纲还碎、选区里的图片真正进入抽卡调用；同时清掉第一轮 triage 留给第二轮的测试加固项，最后跑 M1 全量冒烟（工程证据 1–5）。

**Architecture:** 单进程 Python（FastAPI + Jinja2 + 原生 JS）。墨迹检测放在 `services/materials.py`，用 Pillow 灰度直方图（<128 记墨迹）；树侧把 `material_parts` 扩成 `material_parts_detail`（返回送出的页/跳过的页），并在生成后做两件事：`source_page → node_source` 的可追溯校验、按材料条目数压平叶子。选区图片由 `/api/capture` 解析 `/media/<name>` 后作为原生多模态 part 传给 `extract_from_turn`。嵌入侧补三处健壮性：`available` 精确匹配、进程重启对账、陈旧向量清理。

**Tech Stack:** Python 3.14 / FastAPI / SQLite（FTS5 trigram + sqlite-vec）/ Pillow（已装）/ pypdf（已装）/ httpx / Jinja2 / 原生 JS。**不新增依赖。**

**Spec:** `docs/superpowers/specs/2026-11-15-milestone-spec.md`（§6.2 M1-4/M1-5/M1-6、§6.3 工程证据 1–5、§6.5 风险、§12 契约、§2 GC）

**Base commit:** `340db76`（master；第一轮收尾 HEAD）

**本计划的边界（M1 第二轮 = M1 收口）：**

- 覆盖 spec §6.2 的 **M1-4 / M1-5 / M1-6**，以及 §6.3 工程证据 **3、4**（1、2、5 已在第一轮落地，本轮只复核）；
- 覆盖第一轮 ledger `R-TRIAGE-1` 里明确留给「下一里程碑 M1 第二轮」的全部条目；
- **不覆盖** M2 闸门、M3 判分、M4 衰减、M5 导出、M6 视图；**不新增**任何 spec 之外的功能；
- M1 里程碑状态在本文执行完 + 全量冒烟通过后，才在 spec §4 改「✅ 已实现（工程证据；使用证据待 3–5 天）」。

**执行模式：** `Mode: pipeline`（SDD 默认；单 implementer 顺序执行，天然零冲突）。

---

## Global Constraints（reviewer 的注意力透镜，逐行扫 diff）

数据与隐私

- **GC1** 不上云：数据留本机；只有生成与判分走云端 API；嵌入、分诊、聚类全在本地。
- **GC2** 送云的只有摘要文本，不是全量原文（旧账导入尤其）。

模型调用

- **GC3** 代码里不许出现模型名字面量，一律走 `config.py` 的 `task_models`。
- **GC4** 不做成本路由；只做故障降级（候选名单按序退）+ 按任务分流。
- **GC5** 提示前缀稳定：系统提示里不许放时间戳、随机 ID、每次重排的结果。
- **GC6** 多模态原生：不许引入 OCR 中转；不许新增 `vision` 任务档。

知识模型

- **GC7** 接触 ≠ 提取：`grade IS NULL` ≠ `grade = 0`；只有带评分的提取事件更新 S/D。
- **GC8** 卡不许批量生成——唯一入口是从真实学习过程抽卡（含手动划重点）。
- **GC9** 卡默认 `draft`，人工确认才 `active`。
- **GC10** 不许静默挂：对不上节点的进 `inbox`；换树走 slug 映射，语义兜底必须列出来让人确认。
- **GC11** slug 稳定且语义化，`(subject_id, slug)` 唯一；换树时旧节点退役不删除。
- **GC12** 叶子判据双条件：能单独成题且能单独估分；粒度宁可偏粗；`MAX_DEPTH=3`。

检索与存储

- **GC13** 中文 FTS 必须 `tokenize='trigram'`；<3 字查询走 LIKE 兜底。
- **GC14** 向量表与模型名+维度绑死；换模型必须重建全部向量；不许混用。
- **GC15** 迁移只加不改：已发布的 `.sql` 不许改，新字段走新文件。
- **GC16** 单进程 SQLite：连接 `check_same_thread=False`；vec0 不支持 `INSERT OR REPLACE`。

交互语义

- **GC17** 闸门三段顺序不可换：先试一步 → 再递卡 → 最后给跳转；递完卡 AI 闭嘴。
- **GC18** 闸门必须有一扇一按就开的门，不用解释理由。
- **GC19** 复习不排程：不得引入任何按日历触发的路径。
- **GC20** 交错是硬规则：一份测验跨 ≥2 知识点，且必须代码校验，不能只在提示词里请求。

前端与呈现

- **GC21** 颜色的身份区分必须配形状/纹理 + 图例。
- **GC22** 导出命名诚实：「仅你会了的」=「没靠 AI 自己拿下的」。
- **GC23** KaTeX 走本地 vendor 不走 CDN；静态资源带 `?v=<mtime>`。
- **GC24** 抽卡禁语：认真审题 / 灵活运用 / 多加练习 / 注意细节 / 培养数学思维。

**本计划附加的项目硬约束**

- 模型名零字面量；**不新增第三方依赖**（Pillow / pypdf 已在用，不新增 pytest/numpy）。
- **本轮不新增迁移**：`node_source`、`ui_event` 都已存在；`node.origin` 已允许 `manual`。`0001–0005` 一个字节都不改。
- 所有向量表操作先 DELETE 再 INSERT；本轮不碰 FTS5。
- 静态资源（app.js / app.css）改动后无需手动改版本号——`ASSET_VERSION` 取 mtime。
- **真实数据只读**：测试与冒烟一律复制到临时目录，绝不写 `data/starmap.db`；真实 PDF 路径只允许出现在冒烟脚本里，且从 `data/materials/` 发现，不写死盘符。
- **逃逸舱（每个任务都适用）：** 若断言数字 / 测试顺序与实现不符，按实际修正并在报告里写明偏差，无需请示；**若需求自相矛盾或无法同时满足 → 停下报告，不许挑一半照做。**
- 每个任务 = 一次 TDD 红绿 + 一个独立 commit（commit 消息前缀 `M1R2-T<N>:`）。
- 每个任务收尾跑一次 `tests/smoke_slice.py`，必须仍然全绿（mock、不花钱）。

---

## Review Focus（spec 没说死、但真人一用就会撞上的五类输入）

1. **全白扫描页**（真实 p17，墨迹 0.0000%）：行为预期：送模型之前被拦下，那一页不产生任何 image part；如果选的页全是空白，整个建树请求在调用模型之前就失败，`llm_call` 增加 0。→ 测试在 Task 1、Task 2。
2. **只到大纲粒度的材料**（测试夹具 28 个条目）：行为预期：生成的叶子数 ≤ 条目数；模型硬拆时，代码把最下一层压平并把被压掉的标题收进上级别名，不静默丢内容。→ 测试在 Task 3。
3. **选区里只有图片 / 图片地址拿不到**：行为预期：只有图片也能抽卡；`/media/<name>` 找不到时返回 400 且不调用模型，报错说清是哪张图。→ 测试在 Task 5。
4. **Ollama 半死不活**（端口开着但模型没 pull / 批到一半掉线 / 进程重启留下 running / 删掉的实体还留着旧向量）：行为预期：`available=false` 而不是误报可用；批中途失败状态置 error 且已完成数如实；重启后僵尸态自动对账；重建时清掉陈旧向量；检索始终不抛异常。→ 测试在 Task 6、Task 7。
5. **搜索链路的边角**（卡片链接带 `from=search`、查询词带 `&`、焦点 id 的 JSON 注入、动态追加的用户消息没有 `data-message-id`）：行为预期：点开仍能记事件、`&` 不截断参数、焦点变量是合法 JS、动态消息也能被划重点定位。→ 测试在 Task 8。

---

## 文件结构（本轮改动面）

```
app/
  services/materials.py     改造：ink_ratio + material_parts_detail（空白页跳过）
  services/tree.py          改造：空白页拦截、source_page→node_source、条目上限+压平
  services/cards.py         改造：extract_from_turn 接受 image_parts
  services/indexer.py       改造：reconcile_stale（重启对账）+ prune_stale（陈旧向量）
  embed.py                  改造：available 精确匹配模型 tag
  main.py                   改造：/api/capture 接图、POST /api/nodes、启动对账
  prompts/tree.md           改造：source_page + {{entry_cap_note}}
  textutil.py               改造：outline_entry_count
templates/
  chat.html                 改造：STARMAP_FOCUS_MSG 走 |tojson
  node.html                 改造：手动加子节点表单
static/
  app.js                    改造：addChildNode、图片-only 划重点、流式 user 事件、轮询上限
tests/
  harness.py                改造：FakeOllama 可配置模型列表 / 中途失败
  m1_06_embed_health.py     改造：端口开但模型没 pull 的负例
  m1_02_page_events.py      改造：卡片链接直测
  m1_04_search_e2e.py       改造：& 断言钉消息 id
  m1_05_chat_jump.py        改造：tojson + 流式 user 事件
  m1_08_message_index.py    改造：空内容/纯图不索引断言
  m1_09_blank_page.py       新增
  m1_10_page_sources.py     新增
  m1_11_tree_granularity.py 新增
  m1_12_manual_child.py     新增
  m1_13_capture_images.py   新增
  m1_14_embed_robust.py     新增
docs/superpowers/specs/2026-11-15-milestone-spec.md   §12 变更记录（T9）
README.md                                             已知的坑 / 划重点 / 嵌入三处更新（T9）
```

---

## 任务总览（pipeline 顺序执行）

| 任务 | 交付 | 依赖 | Touches | implementer |
|---|---|---|---|---|
| 1 | 墨迹检测 + `material_parts_detail`（空白页跳过） | — | materials.py, m1_09 | haiku |
| 2 | 建树：全空白拦截 + `source_page → node_source` | 1 | tree.py, prompts/tree.md, m1_10 | sonnet |
| 3 | 树粒度：条目上限 + 生成后压平（别名收容） | 2 | textutil.py, tree.py, prompts/tree.md, m1_11 | sonnet |
| 4 | 手动加子节点出口（API + 节点页表单） | 3 | main.py, node.html, app.js, m1_12 | haiku |
| 5 | 选区 `<img>` 接进抽取调用；拿不到 400 | 4 | main.py, cards.py, app.js, m1_13 | sonnet |
| 6 | `embed.available` 精确匹配 + FakeOllama 负例 | — | embed.py, harness.py, m1_06 | haiku |
| 7 | 索引健壮性：重启对账 / 陈旧向量 / 轮询上限 / 测试补强 | 6 | indexer.py, main.py, app.js, m1_07, m1_14 | sonnet |
| 8 | 第一轮 triage 测试加固 + 流式 user 事件 | 5 | chat.py, chat.html, app.js, m1_02/04/05/08 | sonnet |
| 9 | 文档与 spec §12 变更记录 | 1–8 | README.md, milestone-spec.md | haiku |

---

### Task 1: 墨迹检测 + `material_parts_detail`

**Files:**
- Modify: `app/services/materials.py`
- Test: `tests/m1_09_blank_page.py`

**Interfaces:**
- Consumes: `app.services.materials.save_material(conn, settings, subject_id, filename, data, *, kind="other", title=None, mime=None) -> dict`；`page_image(pdf_path, page_no, max_side=1600) -> bytes | None`；`parse_page_spec(spec, total, default_count=6) -> list[int]`；`read_material_text(settings, material, limit=40_000) -> str`。
- Produces:
  - `materials.INK_MAX_GRAY = 128`；`materials.INK_RATIO_MIN = 0.001`
  - `materials.ink_ratio(image_bytes: bytes) -> float`
  - `materials.material_parts_detail(settings, material, *, pages=None, max_pages=6, text_limit=40_000, ink_min=INK_RATIO_MIN) -> dict`，键固定为：`parts: list[dict]`、`has_image: bool`、`has_text: bool`、`sent_pages: list[int]`、`skipped_pages: list[int]`
  - `materials.material_parts(...) -> tuple[list[dict], bool]`（签名不变，内部委托 detail）
  - `tests.harness` 无新增。

- [ ] **Step 1: 写失败测试 `tests/m1_09_blank_page.py`**

```python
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
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.venv\Scripts\python.exe tests\m1_09_blank_page.py`
Expected: FAIL —— `materials_svc.ink_ratio` / `material_parts_detail` 不存在（AttributeError）。

- [ ] **Step 3: 在 `app/services/materials.py` 增加常量与 `ink_ratio`**

在 `PDF_MAX_CHARS = 2_000_000` 之后加：

```python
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
```

- [ ] **Step 4: 用 `material_parts_detail` 替换 `material_parts` 的实现**

把 `app/services/materials.py` 里现有的 `material_parts`（第 219–273 行）整段替换为下面两个函数：

```python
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
```

- [ ] **Step 5: 跑测试，确认通过**

Run: `.venv\Scripts\python.exe tests\m1_09_blank_page.py`
Expected: 全部通过（`全部通过：T1 空白页防线`）。

- [ ] **Step 6: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/services/materials.py tests/m1_09_blank_page.py
git commit -m "M1R2-T1: 空白页墨迹检测 + material_parts_detail"
```

---

### Task 2: 建树全空白拦截 + `source_page → node_source`

**Files:**
- Modify: `app/services/tree.py`
- Modify: `app/prompts/tree.md`
- Test: `tests/m1_10_page_sources.py`

**Interfaces:**
- Consumes:
  - Task 1 的 `materials.material_parts_detail(...) -> dict`（键 `parts/has_image/has_text/sent_pages/skipped_pages`）
  - `materials.read_material_text(settings, material, limit=40_000) -> str`
  - `store.materials_by_ids(conn, ids) -> list[dict]`；`store.insert_node(...) -> int`；`store.node_by_id`；`store.add_alias`
  - `db.insert` / `db.utcnow`
- Produces:
  - `tree._gather_parts(settings, materials, pages) -> tuple[list[dict], bool, list[dict]]`（第三项每条形如 `{"material_id": int, "sent_pages": list[int], "skipped_pages": list[int]}`）
  - `tree._pick_page(value: Any) -> int | None`
  - `tree._walk(..., counter: dict, source_ctx: dict) -> int`（`counter` 键 `nodes` / `leaves`；`source_ctx` 键 `page_to_materials` / `written` / `unmatched`）
  - `tree.build_tree(...) -> dict` 新增键：`leaves`、`sources_written`、`sources_unmatched`、`skipped_pages`
  - `prompts/tree.md` 模板变量新增 `source_page` 规则（不新增 render 变量）

- [ ] **Step 1: 写失败测试 `tests/m1_10_page_sources.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T2（第二轮）：全空白页在建树前被拦下；source_page 能对回 node_source。"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from PIL import Image, ImageDraw

settings = harness.temp_settings()
harness.client(settings)

from app import db, store
from app.services import materials as materials_svc
from app.services import tree as tree_svc


def make_pdf(kinds: list[str]) -> bytes:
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


conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
settings.materials_dir.mkdir(parents=True, exist_ok=True)

print("① 全空白 PDF：模型调用 0 次")
allblank = materials_svc.save_material(conn, settings, mid, "allblank.pdf", make_pdf(["blank", "blank"]))
try:
    tree_svc.build_tree(conn, settings, mid, [int(allblank["id"])], pages="1,2")
    harness.check("全空白必须报错", False)
except ValueError as exc:
    harness.check("报错提到没有可读内容", "没有可读内容" in str(exc), str(exc))
harness.check("llm_call 仍是 0", db.scalar(conn, "SELECT COUNT(*) FROM llm_call", (), 0) == 0,
              str(db.scalar(conn, "SELECT COUNT(*) FROM llm_call", (), 0)))
harness.check("tree_build 没有记录", db.scalar(conn, "SELECT COUNT(*) FROM tree_build", (), 0) == 0,
              str(db.scalar(conn, "SELECT COUNT(*) FROM tree_build", (), 0)))

print("② 合法页：source_page 写进 node_source")
ink_pdf = materials_svc.save_material(conn, settings, mid, "ink.pdf", make_pdf(["ink", "ink"]))
mock_tree = {
    "chapters": [
        {
            "title": "第一章 极限",
            "slug": "ch01",
            "summary": "",
            "source_page": 2,
            "sections": [
                {
                    "title": "第一节 极限",
                    "slug": "s01",
                    "summary": "",
                    "leaves": [
                        {"title": "洛必达法则", "slug": "lhopital", "summary": "", "source_page": 1}
                    ],
                }
            ],
        }
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock_tree, ensure_ascii=False))
result = tree_svc.build_tree(conn, settings, mid, [int(ink_pdf["id"])], pages="1,2")
harness.check("sources_written = 2", result["sources_written"] == 2, str(result))
harness.check("sources_unmatched = 0", result["sources_unmatched"] == 0, str(result))
harness.check("sent_pages 全送", result["skipped_pages"] == [], str(result))
rows = db.rows(
    conn,
    "SELECT n.title, s.material_id, s.locator FROM node_source s JOIN node n ON n.id = s.node_id",
)
harness.check("node_source 两条", len(rows) == 2, str(rows))
by_title = {row["title"]: row for row in rows}
harness.check("章对回 p.2", by_title.get("第一章 极限", {}).get("locator") == "p.2", str(by_title))
harness.check("叶子对回 p.1", by_title.get("洛必达法则", {}).get("locator") == "p.1", str(by_title))
harness.check("material_id 正确", all(int(row["material_id"]) == int(ink_pdf["id"]) for row in rows), str(rows))

print("③ 模型编页码：不静默写，计入 unmatched")
conn.execute("DELETE FROM node_source")
conn.commit()
mock_bad = {"chapters": [{"title": "第九章 编的", "slug": "ch99", "summary": "", "source_page": 99}]}
harness.set_mock_response(settings, "tree", json.dumps(mock_bad, ensure_ascii=False))
result2 = tree_svc.build_tree(conn, settings, mid, [int(ink_pdf["id"])], pages="1,2")
harness.check("unmatched = 1", result2["sources_unmatched"] == 1, str(result2))
harness.check("written = 0", result2["sources_written"] == 0, str(result2))
harness.check("node_source 仍是空的", db.scalar(conn, "SELECT COUNT(*) FROM node_source", (), 0) == 0,
              str(db.scalar(conn, "SELECT COUNT(*) FROM node_source", (), 0)))

print("④ 提示词已经要求 source_page")
prompt = (Path(__file__).resolve().parent.parent / "app" / "prompts" / "tree.md").read_text(encoding="utf-8")
harness.check("tree.md 有 source_page", "source_page" in prompt)
harness.check("tree.md 要求实际看到的页码", "实际看到" in prompt)

conn.close()
raise SystemExit(harness.finish("T2 空白页拦截与页面出处"))
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.venv\Scripts\python.exe tests\m1_10_page_sources.py`
Expected: FAIL —— 全空白 PDF 仍会调用 mock 模型（`llm_call` 不是 0）；`result` 没有 `sources_written` 键；`node_source` 没有写入。

- [ ] **Step 3: 改 `app/services/tree.py` 的导入与 `_gather_parts`**

导入改为：

```python
import json
import re
from typing import Any, Iterable

from .. import prompts, store
from ..config import Settings
from ..db import insert, utcnow
from ..llm import complete_json
from ..textutil import clean_text, make_slug
from .materials import material_parts_detail, read_material_text
```

`_gather_parts` 整段替换为：

```python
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
```

- [ ] **Step 4: 在 `app/services/tree.py` 增加 `_pick_page`，并改 `_walk`**

在 `_children_of` 之后加：

```python
def _pick_page(value: Any) -> int | None:
    """模型给的 source_page → 页码。'p.12' / '第 12 页' / 12 都认；其它当没有。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    digits = re.sub(r"\D", "", str(value))
    if not digits:
        return None
    page = int(digits)
    return page if page > 0 else None
```

`_walk` 的签名与函数体改为（`counter` 从 `list[int]` 改成 dict，`source_ctx` 新增）：

```python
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
        page = _pick_page(item.get("source_page"))
        if page is not None:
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
```

- [ ] **Step 5: 改 `build_tree`：拦截全空白 + 构造 source 映射 + 新返回值**

在 `materials = store.materials_by_ids(...)` 之后：

```python
    parts, has_content, sources = _gather_parts(settings, materials, pages)
    if materials and not has_content:
        skipped = sorted({p for item in sources for p in item["skipped_pages"]})
        if skipped:
            detail = "、".join(str(p) for p in skipped)
            raise ValueError(f"所选材料没有可读内容（空白页已跳过：{detail}），没有调用模型")
        raise ValueError("所选材料没有可读内容，没有调用模型")
    mode = "material" if materials else "skeleton"
```

把原来的 `parts = _gather_parts(...)` 和 `mode = ...` 两行删掉（由上面替代）。

在 `counter = [0]` 处改成：

```python
    counter = {"nodes": 0, "leaves": 0}
    source_ctx = {"page_to_materials": {}, "written": 0, "unmatched": 0}
    for item in sources:
        for page in item["sent_pages"]:
            source_ctx["page_to_materials"].setdefault(int(page), []).append(int(item["material_id"]))
```

`_walk(...)` 调用末尾补 `source_ctx`；`UPDATE tree_build ... node_count` 改用 `counter["nodes"]`。

返回字典整段改为：

```python
    return {
        "tree_build_id": build_id,
        "mode": mode,
        "nodes": counter["nodes"],
        "leaves": counter["leaves"],
        "unresolved_remaps": len(unresolved),
        "sources_written": source_ctx["written"],
        "sources_unmatched": source_ctx["unmatched"],
        "skipped_pages": sorted({p for item in sources for p in item["skipped_pages"]}),
        "model": result.model,
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
    }
```

- [ ] **Step 6: 在 `app/prompts/tree.md` 加 `source_page`**

在 JSON 样例的 `sections` 第一项里加一行 `"source_page": 12,`（放在 `"summary"` 之后），并在「硬规则」末尾加第 7 条：

```markdown
7. `source_page` 只用于扫描页：写**你实际看到的页码**（整数）；从文字材料读到的内容不要写。
   不要根据章节序号猜页码——猜出来的页码会被校验拦下，不会写进节点出处。
```

- [ ] **Step 7: 跑测试，确认通过**

Run: `.venv\Scripts\python.exe tests\m1_10_page_sources.py`
Expected: 全部通过（`全部通过：T2 空白页拦截与页面出处`）。

- [ ] **Step 8: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/services/tree.py app/prompts/tree.md tests/m1_10_page_sources.py
git commit -m "M1R2-T2: 建树拦截空白页 + source_page 写 node_source"
```

---

### Task 3: 树粒度收紧（条目上限 + 生成后压平）

**Files:**
- Modify: `app/textutil.py`
- Modify: `app/services/tree.py`
- Modify: `app/prompts/tree.md`
- Test: `tests/m1_11_tree_granularity.py`

**Interfaces:**
- Consumes:
  - Task 2 的 `tree._walk(..., counter, source_ctx)`、`tree._children_of`、`tree.MAX_DEPTH`、`tree.build_tree` 返回值
  - `materials.read_material_text(settings, material, limit=40_000) -> str`
- Produces:
  - `textutil.outline_entry_count(text: str | None) -> int`
  - `tree._leaf_count(items: list, depth: int = 0) -> int`
  - `tree._drop_leaf_level(chapters: list) -> int`
  - `tree._drop_section_level(chapters: list) -> int`
  - `tree._flatten_outline(data: dict, entry_cap: int) -> tuple[int, int]`（返回 `(压掉的节点数, 压平的层数 0/1/2)`）
  - `tree._entry_cap(settings, materials) -> int | None`；`tree._entry_cap_note(entry_cap: int | None) -> str`
  - `build_tree` 结果新增 `entry_cap`、`flattened_nodes`、`flattened_levels`
  - `prompts/tree.md` 新增模板变量 `{{entry_cap_note}}`

- [ ] **Step 1: 写失败测试 `tests/m1_11_tree_granularity.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T3（第二轮）：大纲粒度材料不往下硬拆 —— 条目上限 + 生成后压平。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
harness.client(settings)

from app import db, store
from app.services import materials as materials_svc
from app.services import tree as tree_svc
from app import textutil

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
settings.materials_dir.mkdir(parents=True, exist_ok=True)

print("① 条目计数")
fixture = (Path(__file__).resolve().parent / "fixtures" / "syllabus-gaoshu.md").read_text(encoding="utf-8")
harness.check("夹具数出 28 个条目", textutil.outline_entry_count(fixture) == 28,
              str(textutil.outline_entry_count(fixture)))
harness.check("空文本 0", textutil.outline_entry_count("  \n\n") == 0)
harness.check("表格分隔线不算", textutil.outline_entry_count("| --- | --- |\n| 极限 | 导数 |") == 1,
              str(textutil.outline_entry_count("| --- | --- |\n| 极限 | 导数 |")))

mini = materials_svc.save_material(conn, settings, mid, "mini-outline.md", "极限\n导数\n".encode("utf-8"))
harness.check("小材料两条目", textutil.outline_entry_count("极限\n导数\n") == 2)

print("② 叶子超过条目数：压掉叶子层，标题收进 section 别名")
mock1 = {
    "chapters": [
        {
            "title": "第一章 极限",
            "slug": "ch01",
            "summary": "",
            "sections": [
                {
                    "title": "第一节 极限",
                    "slug": "s01",
                    "summary": "",
                    "leaves": [
                        {"title": "夹逼准则", "slug": "squeeze", "summary": ""},
                        {"title": "两个重要极限", "slug": "two-limits", "summary": ""},
                        {"title": "无穷小比较", "slug": "infinitesimal", "summary": ""},
                    ],
                }
            ],
        }
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock1, ensure_ascii=False))
result = tree_svc.build_tree(conn, settings, mid, [int(mini["id"])])
harness.check("entry_cap = 2", result["entry_cap"] == 2, str(result))
harness.check("压平 1 层", result["flattened_levels"] == 1, str(result))
harness.check("压掉 3 个叶子", result["flattened_nodes"] == 3, str(result))
harness.check("生成 1 个叶子", result["leaves"] == 1, str(result))
section = store.node_by_slug(conn, mid, "ch01.s01")
harness.check("section 变成叶子", section is not None and section["kind"] == "leaf", str(section))
if section:
    aliases = store.node_aliases(conn, int(section["id"]))
    harness.check("被压的标题进别名", "夹逼准则" in aliases and "无穷小比较" in aliases, str(aliases))

print("③ 还超：压到只剩章（标题仍进别名）")
mock2 = {
    "chapters": [
        {
            "title": "第二章 连续",
            "slug": "ch02",
            "summary": "",
            "sections": [
                {"title": "第一节 连续", "slug": "s01", "summary": ""},
                {"title": "第二节 间断点", "slug": "s02", "summary": ""},
                {"title": "第三节 初等函数连续性", "slug": "s03", "summary": ""},
            ],
        }
    ]
}
harness.set_mock_response(settings, "tree", json.dumps(mock2, ensure_ascii=False))
result2 = tree_svc.build_tree(conn, settings, mid, [int(mini["id"])])
harness.check("entry_cap = 2", result2["entry_cap"] == 2, str(result2))
harness.check("压平 2 层", result2["flattened_levels"] == 2, str(result2))
harness.check("生成 0 个叶子", result2["leaves"] == 0, str(result2))
chapter = store.node_by_slug(conn, mid, "ch02")
harness.check("章把 section 标题收进别名", chapter is not None and "第二节 间断点" in store.node_aliases(conn, int(chapter["id"])),
              str(store.node_aliases(conn, int(chapter["id"]))) if chapter else "")

print("④ 提示词有条目上限占位符")
template = (Path(__file__).resolve().parent.parent / "app" / "prompts" / "tree.md").read_text(encoding="utf-8")
harness.check("tree.md 有 entry_cap_note", "{{entry_cap_note}}" in template)
harness.check("render 会替换它", "上限测试" in tree_svc.prompts.render("tree", entry_cap_note="上限测试", subject_name="x", mode_note=""))

conn.close()
raise SystemExit(harness.finish("T3 树粒度收紧"))
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.venv\Scripts\python.exe tests\m1_11_tree_granularity.py`
Expected: FAIL —— `textutil.outline_entry_count` 不存在；`result` 没有 `entry_cap` / `flattened_levels`。

- [ ] **Step 3: 在 `app/textutil.py` 增加 `outline_entry_count`**

在 `make_snippet` 之后加：

```python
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
```

- [ ] **Step 4: 在 `app/services/tree.py` 增加计数/压平函数**

在 `_remap_cards` 之前加：

```python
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
        "条目本身就是大纲粒度时，直接让「节」当叶子，不要往下编更细的知识点；判不准就并到上一级。"
    )
```

- [ ] **Step 5: 在 `build_tree` 里接入条目上限**

导入行改为：

```python
from ..textutil import clean_text, make_slug, outline_entry_count
```

在 `mode = ...` 之后加：

```python
    entry_cap = _entry_cap(settings, materials)
    entry_cap_note = _entry_cap_note(entry_cap)
```

`prompts.render("tree", ...)` 调用补一个参数：

```python
        entry_cap_note=entry_cap_note,
```

在 `complete_json(...)` 成功之后、`old_nodes = []` 之前加：

```python
    flattened_nodes, flattened_levels = _flatten_outline(data, entry_cap or 0)
```

返回字典补三个键（放在 `leaves` 之后）：

```python
        "entry_cap": entry_cap,
        "flattened_nodes": flattened_nodes,
        "flattened_levels": flattened_levels,
```

- [ ] **Step 6: 在 `app/prompts/tree.md` 加条目上限占位符**

在 `{{mode_note}}` 之后加一行：

```markdown
{{entry_cap_note}}
```

- [ ] **Step 7: 跑测试，确认通过**

Run: `.venv\Scripts\python.exe tests\m1_11_tree_granularity.py`
Expected: 全部通过（`全部通过：T3 树粒度收紧`）。

- [ ] **Step 8: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/textutil.py app/services/tree.py app/prompts/tree.md tests/m1_11_tree_granularity.py
git commit -m "M1R2-T3: 树粒度按材料条目数收紧 + 生成后压平"
```

---

### Task 4: 手动加子节点出口

**Files:**
- Modify: `app/main.py`
- Modify: `templates/node.html`
- Modify: `static/app.js`
- Test: `tests/m1_12_manual_child.py`

**Interfaces:**
- Consumes:
  - `store.node_by_id(conn, node_id) -> dict | None`（字段 `id/subject_id/kind/status`）
  - `store.insert_node(conn, subject_id, title, *, parent_id=None, slug=None, kind="leaf", summary=None, sort_order=None, origin="skeleton") -> int`
  - `store.add_alias(conn, node_id, alias, lang=None) -> None`
- Produces:
  - `app.main.NodeIn(subject_id: int, parent_id: int, title: str, summary: str | None = None)`
  - `POST /api/nodes` → `{"ok": True, "node": dict}`；失败：空标题 400、父节点不存在/跨学科 404、叶子下加子节点 400
  - `static/app.js:addChildNode(event, parentId, subjectId) -> Promise<void>`
  - `templates/node.html` 里 `node.kind in ('chapter','section')` 时显示表单

- [ ] **Step 1: 写失败测试 `tests/m1_12_manual_child.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T4（第二轮）：手动加子节点 —— 给「压平后想补细」留的出口。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
python = store.get_subject(conn, "python")
pid = int(python["id"])
chapter_id = store.insert_node(conn, mid, "第一章 极限", slug="manual-ch01", kind="chapter")
section_id = store.insert_node(conn, mid, "第一节 极限", parent_id=chapter_id, slug="manual-ch01.s01", kind="section")
leaf_id = store.insert_node(conn, mid, "洛必达法则", parent_id=section_id, slug="manual-ch01.s01.lhopital", kind="leaf")
conn.commit()

print("① 章 → 节")
resp = client.post("/api/nodes", json={"subject_id": mid, "parent_id": chapter_id, "title": "第二节 连续"})
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
node = resp.json().get("node") or {}
harness.check("kind = section", node.get("kind") == "section", str(node))
harness.check("origin = manual", node.get("origin") == "manual", str(node))
harness.check("depth = 1", int(node.get("depth", -1)) == 1, str(node))

print("② 节 → 叶子")
resp2 = client.post("/api/nodes", json={"subject_id": mid, "parent_id": section_id, "title": "夹逼准则"})
harness.check("POST 200", resp2.status_code == 200, resp2.text[:300])
node2 = resp2.json().get("node") or {}
harness.check("kind = leaf", node2.get("kind") == "leaf", str(node2))
harness.check("depth = 2", int(node2.get("depth", -1)) == 2, str(node2))

print("③ 叶子下面不许再加（最多三层）")
resp3 = client.post("/api/nodes", json={"subject_id": mid, "parent_id": leaf_id, "title": "再往下一层"})
harness.check("拒绝 400", resp3.status_code == 400, resp3.text[:300])
harness.check("提示最多三层", "最多三层" in resp3.text, resp3.text[:300])

print("④ 空标题 / 跨学科父节点")
resp4 = client.post("/api/nodes", json={"subject_id": mid, "parent_id": chapter_id, "title": "  "})
harness.check("空标题 400", resp4.status_code == 400, resp4.text[:300])
resp5 = client.post("/api/nodes", json={"subject_id": pid, "parent_id": chapter_id, "title": "错学科"})
harness.check("跨学科 404", resp5.status_code == 404, resp5.text[:300])

print("⑤ 页面入口只在章/节显示")
html_chapter = client.get(f"/node/{chapter_id}").text
html_leaf = client.get(f"/node/{leaf_id}").text
harness.check("章页面有加子节点表单", "加子节点" in html_chapter and "addChildNode" in html_chapter)
harness.check("叶子页面没有表单", "加子节点" not in html_leaf)
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
harness.check("app.js 有 addChildNode", "function addChildNode" in js)

conn.close()
raise SystemExit(harness.finish("T4 手动加子节点"))
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.venv\Scripts\python.exe tests\m1_12_manual_child.py`
Expected: FAIL —— `/api/nodes` 返回 404/405；页面没有「加子节点」。

- [ ] **Step 3: 在 `app/main.py` 增加 `NodeIn` 与端点**

`CaptureIn` 之后加：

```python
class NodeIn(BaseModel):
    subject_id: int
    parent_id: int
    title: str
    summary: str | None = None
```

在 `/api/tree/{subject_id}` 端点之前加：

```python
    @app.post("/api/nodes")
    def api_add_node(payload: NodeIn, conn=Depends(get_conn)):
        """手动加子节点：压平后想补细时的出口（spec §6.5）。"""
        title = payload.title.strip()
        if not title:
            raise HTTPException(400, "标题不能为空")
        parent = store.node_by_id(conn, payload.parent_id)
        if parent is None or int(parent["subject_id"]) != int(payload.subject_id):
            raise HTTPException(404, "父节点不存在")
        if str(parent["status"]) != "active" or str(parent["kind"]) == "inbox":
            raise HTTPException(400, "这个节点下面不能加子节点")
        child_kind = {"chapter": "section", "section": "leaf"}.get(str(parent["kind"]))
        if child_kind is None:
            raise HTTPException(400, "最多三层：叶子下面不再加子节点")
        with conn:
            node_id = store.insert_node(
                conn,
                int(payload.subject_id),
                title,
                parent_id=int(parent["id"]),
                kind=child_kind,
                summary=(payload.summary or "").strip() or None,
                origin="manual",
            )
            store.add_alias(conn, node_id, title)
        return {"ok": True, "node": store.node_by_id(conn, node_id)}
```

- [ ] **Step 4: 在 `templates/node.html` 加表单**

在「下级」`{% endif %}` 之后（第 30 行附近）插入：

```html
    {% if node.kind in ('chapter', 'section') %}
    <h3>加子节点</h3>
    <form class="inline-form" onsubmit="addChildNode(event, {{ node.id }}, {{ node.subject_id }})">
      <input type="text" name="title" placeholder="新{{ '节' if node.kind == 'chapter' else '知识点' }}标题" required>
      <button class="btn btn-small" type="submit">加</button>
      <span class="hint" id="child-hint"></span>
    </form>
    {% endif %}
```

- [ ] **Step 5: 在 `static/app.js` 加 `addChildNode`**

在 `uploadMaterial` 之后加：

```js
// ── 手动加子节点：树被压平后想补细的出口 ─────────────────
async function addChildNode(event, parentId, subjectId) {
  event.preventDefault();
  const input = event.target.querySelector('input[name=title]');
  const hint = document.getElementById('child-hint');
  const title = (input && input.value ? input.value : '').trim();
  if (!title) return;
  try {
    await postJSON('/api/nodes', { subject_id: subjectId, parent_id: parentId, title });
    window.location.reload();
  } catch (err) {
    if (hint) hint.textContent = '没加上：' + err.message;
  }
}
```

- [ ] **Step 6: 跑测试，确认通过**

Run: `.venv\Scripts\python.exe tests\m1_12_manual_child.py`
Expected: 全部通过（`全部通过：T4 手动加子节点`）。

- [ ] **Step 7: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/main.py templates/node.html static/app.js tests/m1_12_manual_child.py
git commit -m "M1R2-T4: 手动加子节点出口"
```

---

### Task 5: 选区 `<img>` 接进抽取调用

**Files:**
- Modify: `app/services/cards.py`
- Modify: `app/main.py`
- Modify: `static/app.js`
- Modify: `docs/superpowers/specs/2026-11-15-milestone-spec.md`（§12 变更记录）
- Test: `tests/m1_13_capture_images.py`

**Interfaces:**
- Consumes:
  - `cards.extract_from_turn(conn, settings, session_id, *, messages=None, force=False, skip_value_filter=False, manual=False) -> dict`
  - `Settings.images_dir -> Path`
  - `app.main.CaptureIn(session_id, text, note, message_id)`
- Produces:
  - `cards.extract_from_turn(..., image_parts: list[dict] | None = None) -> dict`（新增可选参数，旧调用不变）
  - `app.main._capture_image_parts(settings, sources: list[str]) -> list[dict]`（找不到抛 `ValueError`）
  - `CaptureIn.images: list[str]`
  - `POST /api/capture`：`text` 与 `images` 至少有一个；图片找不到 → 400；模型失败仍是 502
  - `static/app.js`：只有图片也能提交划重点

- [ ] **Step 1: 写失败测试 `tests/m1_13_capture_images.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T5（第二轮）：选区里的 <img> 接进抽取调用；拿不到就明确报错。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from PIL import Image
from app import db, store
from app.services import cards as cards_svc

settings.images_dir.mkdir(parents=True, exist_ok=True)
Image.new("RGB", (8, 8), "red").save(settings.images_dir / "cap-test.png")

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="划重点图片")
conn.commit()
conn.close()

calls: list[dict] = []
original = cards_svc.extract_from_turn


def fake_extract(conn, settings, session_id, **kwargs):
    calls.append(kwargs)
    return {"worth_recording": True, "cards": []}


cards_svc.extract_from_turn = fake_extract

print("① 图片地址能解析成原生多模态 part")
resp = client.post(
    "/api/capture",
    json={"session_id": session_id, "text": "这段公式", "images": ["/media/cap-test.png"]},
)
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
harness.check("抽取被调用一次", len(calls) == 1, str(len(calls)))
image_parts = (calls[0].get("image_parts") or []) if calls else []
harness.check("传入 1 个 image part", len(image_parts) == 1, str(image_parts))
harness.check("是 data URL", str((image_parts[0].get("image_url") or {}).get("url", "")).startswith("data:image/png;base64,"),
              str(image_parts)[:200])

print("② 图片找不到：400，且不调用模型")
calls.clear()
resp2 = client.post(
    "/api/capture",
    json={"session_id": session_id, "text": "这段", "images": ["/media/not-there.png"]},
)
harness.check("返回 400", resp2.status_code == 400, resp2.text[:300])
harness.check("错误说清哪张图", "not-there.png" in resp2.text, resp2.text[:300])
harness.check("没有调用抽取", len(calls) == 0, str(len(calls)))

print("③ 只有图片也能提交")
calls.clear()
resp3 = client.post(
    "/api/capture",
    json={"session_id": session_id, "text": "", "images": ["/media/cap-test.png"]},
)
harness.check("POST 200", resp3.status_code == 200, resp3.text[:300])
harness.check("transcript 说明是图片",
              "只有图片" in str((calls[0].get("messages") or [{}])[0].get("content", "")) if calls else False,
              str(calls)[:300])

print("④ 空文本 + 空图片仍然拒绝")
calls.clear()
resp4 = client.post("/api/capture", json={"session_id": session_id, "text": "", "images": []})
harness.check("400", resp4.status_code == 400, resp4.text[:300])
harness.check("没有调用抽取", len(calls) == 0, str(len(calls)))

print("⑤ 前端不再要求必须有文字")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
harness.check("划重点允许纯图片", "还没划到内容" in js and "还没划到文字" not in js)

cards_svc.extract_from_turn = original
raise SystemExit(harness.finish("T5 选区图片"))
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.venv\Scripts\python.exe tests\m1_13_capture_images.py`
Expected: FAIL —— `CaptureIn` 没有 `images`（FastAPI 忽略）；`extract_from_turn` 收不到 `image_parts`；只有图片被 400 拒绝。

- [ ] **Step 3: 改 `app/services/cards.py`**

`extract_from_turn` 签名加参数：

```python
def extract_from_turn(
    conn,
    settings: Settings,
    session_id: int,
    *,
    messages: list[dict] | None = None,
    force: bool = False,
    skip_value_filter: bool = False,
    manual: bool = False,
    image_parts: list[dict] | None = None,
) -> dict:
```

把 `complete_json` 调用前的 `[{"role": "user", "content": prompt}]` 改成：

```python
    content: Any = prompt
    if image_parts:
        content = [{"type": "text", "text": prompt}, *image_parts]

    data, result = complete_json(
        "extract",
        [{"role": "user", "content": content}],
        settings,
        validate=_validate,
        max_tokens=4000,
        temperature=0.2,
        conn=conn,
        session_id=session_id,
    )
```

（`Any` 已经在文件顶部导入。）

- [ ] **Step 4: 改 `app/main.py`：`CaptureIn.images` + 图片解析 + 传参**

顶部 import 加：

```python
import base64
import mimetypes
```

`CaptureIn` 改为：

```python
class CaptureIn(BaseModel):
    session_id: int
    text: str = ""
    note: str = ""
    message_id: int | None = None
    images: list[str] = Field(default_factory=list)
```

在 `_enrich` 之后加模块级函数：

```python
def _capture_image_parts(settings: config.Settings, sources: list[str]) -> list[dict]:
    """选区里的 <img src> → 模型能吃的 image parts。拿不到就 ValueError（明确报错）。"""
    parts: list[dict] = []
    root = settings.images_dir.resolve()
    for raw in sources:
        name = Path(str(raw)).name
        if not name:
            raise ValueError(f"选区里的图片地址无法解析：{raw}")
        path = (root / name).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"选区里的图片不在 data/images 下：{raw}") from exc
        if not path.is_file():
            raise ValueError(f"选区里的图片找不到：{raw}")
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        parts.append(
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}
        )
    return parts
```

`api_capture` 的函数体开头改为：

```python
    @app.post("/api/capture")
    def api_capture(payload: CaptureIn, conn=Depends(get_conn)):
        """手动划重点兜底：用户自己圈出来的那段，按卡处理。"""
        excerpt = payload.text.strip()
        try:
            image_parts = _capture_image_parts(settings, payload.images)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if not excerpt and not image_parts:
            raise HTTPException(400, "没有划到任何内容")
```

transcript 构造改为：

```python
        NL = chr(10)
        if excerpt:
            transcript = "【用户自己在对话里划出的重点，请据此抽卡】" + NL + excerpt
        else:
            transcript = "【用户自己在对话里划出的重点只有图片，请看图抽卡】"
        if payload.note.strip():
            transcript += NL + NL + "【用户补充说明】" + NL + payload.note.strip()
```

`extract_from_turn` 调用补 `image_parts=image_parts or None`。

- [ ] **Step 5: 改 `static/app.js` 的 `confirm()`**

把：

```js
    const texts = strokes.map((s) => s.text).filter(Boolean);
    if (!texts.length) {
      setHint('还没划到文字', true);
      return;
    }
    const images = [...new Set(strokes.flatMap((s) => s.images || []))];
```

改成：

```js
    const texts = strokes.map((s) => s.text).filter(Boolean);
    const images = [...new Set(strokes.flatMap((s) => s.images || []))];
    if (!texts.length && !images.length) {
      setHint('还没划到内容', true);
      return;
    }
```

- [ ] **Step 6: 更新 spec §12 的契约变更记录**

在 `docs/superpowers/specs/2026-11-15-milestone-spec.md` §12 表格之后加：

```markdown
**M1 第二轮变更记录（2026-11-16）**

- `materials.material_parts`：内部改为 `material_parts_detail(...) -> dict`；`parts` 会跳过墨迹 < 0.1% 的空白页，`(parts, has_image)` 签名不变。
- `cards.extract_from_turn`：新增可选 `image_parts: list[dict] | None`，手动划重点的选区图片由此进入抽取调用；旧调用不受影响。
```

- [ ] **Step 7: 跑测试，确认通过**

Run: `.venv\Scripts\python.exe tests\m1_13_capture_images.py`
Expected: 全部通过（`全部通过：T5 选区图片`）。

- [ ] **Step 8: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/services/cards.py app/main.py static/app.js tests/m1_13_capture_images.py docs/superpowers/specs/2026-11-15-milestone-spec.md
git commit -m "M1R2-T5: 选区图片接进抽卡调用 + 明确报错"
```

---

### Task 6: `embed.available` 精确匹配 + FakeOllama 负例

**Files:**
- Modify: `app/embed.py`
- Modify: `tests/harness.py`
- Modify: `tests/m1_06_embed_health.py`

**Interfaces:**
- Consumes: 现有 `embed.model_name(settings) -> str`、`embed.base_url(settings) -> str`、`embed.reset_health_cache() -> None`
- Produces:
  - `embed.available(settings) -> bool`：配置带 tag 时**精确匹配**完整模型名；配置不带 tag 时才允许按基名匹配
  - `harness.FakeOllama(models: list[str] | None = None, fail_after: int | None = None)`；属性 `embed_calls: int`
  - `harness.FakeOllama.stop() -> None`（不变）

- [ ] **Step 1: 改 `tests/harness.py` 的 `FakeOllama`**

`__init__` 与 `/api/tags`、`/api/embed` 的 handler 改为支持可配置模型列表和中途失败：

```python
class FakeOllama:
    """假 Ollama：/api/tags 报模型在线，/api/embed 按词表给确定性向量。

    词表向量让「含同一个词的不同句」距离为 0，测试里能断言向量路真的命中。
    models 可配置（用来模拟「端口开着但模型没 pull」）；
    fail_after 可配置（前 N 次 /api/embed 成功，之后返回 500，用来模拟批到一半掉线）。
    """

    VOCAB = ("极限", "导数", "泰勒", "洛必达", "积分", "函数", "向量", "矩阵")
    SYNONYMS = {"导数": ("求导",)}

    def __init__(self, models: list[str] | None = None, fail_after: int | None = None) -> None:
        fake = self
        self.models = list(models) if models is not None else ["qwen3-embedding:0.6b"]
        self.fail_after = fail_after
        self.embed_calls = 0

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/tags":
                    self._json({"models": [{"name": name} for name in fake.models]})
                else:
                    self.send_error(404)

            def do_POST(self) -> None:  # noqa: N802
                if self.path != "/api/embed":
                    self.send_error(404)
                    return
                fake.embed_calls += 1
                if fake.fail_after is not None and fake.embed_calls > fake.fail_after:
                    self.send_error(500)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                texts = body.get("input") or []
                if isinstance(texts, str):
                    texts = [texts]
                self._json({"embeddings": [fake.vector(text) for text in texts]})

            def _json(self, payload: dict) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
```

- [ ] **Step 2: 改 `app/embed.py` 的 `available`**

把 `available` 里的模型名比较段替换为：

```python
            names = {
                str(m.get("name", "")).strip().lower()
                for m in resp.json().get("models", [])
            }
            wanted = model_name(settings).strip().lower()
            if wanted in names:
                ok = True
            elif ":" not in wanted:
                # 配置没写 tag 时 Ollama 会落到 :latest，这时才允许按基名匹配。
                # 配置写了 tag 就必须精确匹配：qwen3-embedding:0.6b 不能用 :8b 冒充。
                ok = any(name.split(":", 1)[0] == wanted for name in names)
```

- [ ] **Step 3: 在 `tests/m1_06_embed_health.py` 末尾加负例**

在 `fake2.stop()` 之前（或 `conn.close()` 之前）插入：

```python
print("⑤ 端口开着但模型没 pull：available 必须是 False")
fake3 = harness.FakeOllama(models=[])
settings3 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake3.base_url, "model": "qwen3-embedding:0.6b"}
)
embed.reset_health_cache()
harness.check("没有模型 → False", embed.available(settings3) is False)
harness.check("embed_texts 返回 None", embed.embed_texts(settings3, ["极限"]) is None)
fake3.stop()

print("⑥ 同名不同 tag：不能被前缀匹配糊弄")
fake4 = harness.FakeOllama(models=["qwen3-embedding:8b"])
settings4 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake4.base_url, "model": "qwen3-embedding:0.6b"}
)
embed.reset_health_cache()
harness.check(":8b 不算 :0.6b 已 pull", embed.available(settings4) is False)
fake4.stop()

print("⑦ 配置不写 tag 时才允许基名匹配")
fake5 = harness.FakeOllama(models=["qwen3-embedding:0.6b"])
settings5 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake5.base_url, "model": "qwen3-embedding"}
)
embed.reset_health_cache()
harness.check("不写 tag → True", embed.available(settings5) is True)
fake5.stop()
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `.venv\Scripts\python.exe tests\m1_06_embed_health.py`
Expected: 全部通过（`全部通过：T6 嵌入健康检查`）。

- [ ] **Step 5: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\m1_07_reindex.py
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/embed.py tests/harness.py tests/m1_06_embed_health.py
git commit -m "M1R2-T6: 嵌入健康检查精确匹配模型 tag + 假 Ollama 负例"
```

---

### Task 7: 索引健壮性（重启对账 / 陈旧向量 / 轮询上限 / T7 测试补强）

**Files:**
- Modify: `app/services/indexer.py`
- Modify: `app/main.py`（启动对账）
- Modify: `static/app.js`（轮询上限）
- Modify: `tests/m1_07_reindex.py`
- Test: `tests/m1_14_embed_robust.py`

**Interfaces:**
- Consumes:
  - `embed.model_name(settings) -> str`；`db.vec_available() -> bool`；`store.rows`
  - `indexer.get_progress(conn) -> dict`；`indexer.set_progress(conn, payload: dict) -> None`；`indexer.reindex_all(conn, settings, subject_id=None, batch_size=16) -> dict`
- Produces:
  - `indexer.reconcile_stale(conn) -> dict | None`（把 queued/running 改成 error；无僵尸返回 None）
  - `indexer.prune_stale(conn, settings) -> int`（删掉不存在实体的向量；返回删除条数）
  - `indexer._live_keys(conn) -> set[str]`
  - `reindex_all` 成功 payload 新增 `pruned: int`
  - `create_app` 启动时调用 `indexer_svc.reconcile_stale(boot)`
  - `static/app.js:reindexEmbed` 有 10 分钟硬上限 + 连续 5 次查询失败退出

- [ ] **Step 1: 写失败测试 `tests/m1_14_embed_robust.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T7（第二轮）：索引僵尸态对账、陈旧向量清理、批中途失败、第二学科隔离。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from app import db, embed, store
from app.services import indexer

print("① 进程重启：running / queued 自动对账成 error")
settings = harness.temp_settings()
client = harness.client(settings)
conn = db.connect(settings.db_path)
indexer.set_progress(conn, {"status": "running", "done": 3, "failed": 0, "total": 9})
conn.close()
client2 = harness.client(settings)  # 第二次 create_app 模拟重启
state = client2.get("/api/embed/reindex").json()
harness.check("僵尸态变成 error", state.get("status") == "error", str(state))
harness.check("错误说明进程重启", "进程重启" in str(state.get("error")), str(state))
harness.check("已完成数保留", state.get("done") == 3, str(state))

print("② 陈旧向量：重建时被清掉")
fake = harness.FakeOllama()
settings2 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
client3 = harness.client(settings2)
conn = db.connect(settings2.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "洛必达卡", "status": "active"})
conn.commit()
embed.reset_health_cache()
vec = embed.embed_texts(settings2, ["极限"])[0]
embed.store_vector(conn, settings2, "message:999999", vec)  # 不存在的消息
resp = client3.post("/api/embed/reindex", params={"subject_id": mid})
harness.check("reindex 200", resp.status_code == 200, resp.text[:300])
state2 = client3.get("/api/embed/reindex").json()
harness.check("pruned ≥ 1", int(state2.get("pruned") or 0) >= 1, str(state2))
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys = [r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')] if space else []
harness.check("陈旧键已删", "message:999999" not in keys, str(keys))

print("③ 批到一半 Ollama 掉线：状态 error，已完成数如实")
fake2 = harness.FakeOllama(fail_after=1)
settings3 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake2.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
harness.client(settings3)
conn = db.connect(settings3.db_path)
math3 = store.get_subject(conn, "math")
mid3 = int(math3["id"])
s3 = store.create_session(conn, mid3)
store.add_message(conn, s3, "user", "极限与导数")
store.add_message(conn, s3, "user", "洛必达与积分")
conn.commit()
embed.reset_health_cache()
payload = indexer.reindex_all(conn, settings3, mid3, batch_size=1)
harness.check("状态 error", payload.get("status") == "error", str(payload))
harness.check("done = 1", payload.get("done") == 1, str(payload))
harness.check("failed = 0", payload.get("failed") == 0, str(payload))
fake2.stop()

print("④ 按学科重建：只索引该学科")
fake3 = harness.FakeOllama()
settings4 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake3.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
harness.client(settings4)
conn = db.connect(settings4.db_path)
math4 = store.get_subject(conn, "math")
python4 = store.get_subject(conn, "python")
mid4, pid4 = int(math4["id"]), int(python4["id"])
m_card = store.insert_card(conn, {"subject_id": mid4, "card_type": "move", "title": "数学卡", "status": "active"})
p_card = store.insert_card(conn, {"subject_id": pid4, "card_type": "move", "title": "Python卡", "status": "active"})
conn.commit()
embed.reset_health_cache()
indexer.reindex_all(conn, settings4, mid4)
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys = {r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')} if space else set()
harness.check("数学卡被索引", f"card:{m_card}" in keys, str(keys))
harness.check("Python 卡没被索引", f"card:{p_card}" not in keys, str(keys))
fake3.stop()

print("⑤ 前端轮询有上限")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
harness.check("有 10 分钟硬上限", "ticks > 400" in js)
harness.check("连续失败会退出", "misses >= 5" in js)

print("⑥ 离线时材料页的重建按钮 disabled")
settings5 = harness.temp_settings(embed={"enabled": False})
client5 = harness.client(settings5)
html = client5.get("/materials", params={"subject": "math"}).text
harness.check("按钮 disabled", "重建嵌入索引</button>" in html and "disabled" in html, html[:300])

raise SystemExit(harness.finish("T7 索引健壮性"))
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.venv\Scripts\python.exe tests\m1_14_embed_robust.py`
Expected: FAIL —— `indexer.reconcile_stale` / `prune_stale` 不存在；启动不会对账；`pruned` 键不存在。

- [ ] **Step 3: 在 `app/services/indexer.py` 加对账与清理**

在 `set_progress` 之后加：

```python
def reconcile_stale(conn) -> dict | None:
    """进程重启后对账：上次的 queued/running 任务已经不可能在跑了。

    不做这一步，in-flight 守卫会让后续 POST 永远返回 started=False，
    只能手工清 app_config.embed_reindex（第一轮终审风险的落点）。
    """
    state = get_progress(conn)
    if state.get("status") not in ("queued", "running"):
        return None
    payload = {
        "status": "error",
        "error": "上次索引任务未完成（进程重启），可重新发起",
        "done": int(state.get("done") or 0),
        "failed": int(state.get("failed") or 0),
        "total": state.get("total"),
        "started_at": state.get("started_at"),
        "finished_at": db.utcnow(),
    }
    set_progress(conn, payload)
    return payload


def _live_keys(conn) -> set[str]:
    """当前还应该存在的向量键。口径与 _items 一致：active 卡 / active 节点 / 非空消息。"""
    keys = {f"card:{row['id']}" for row in store.rows(conn, "SELECT id FROM card WHERE status = 'active'")}
    keys |= {f"node:{row['id']}" for row in store.rows(conn, "SELECT id FROM node WHERE status = 'active'")}
    keys |= {
        f"message:{row['id']}"
        for row in store.rows(
            conn,
            "SELECT id FROM message WHERE role IN ('user', 'assistant') "
            "AND TRIM(COALESCE(content, '')) <> ''",
        )
    }
    return keys


def prune_stale(conn, settings: Settings) -> int:
    """删掉指向已不存在实体的向量（删除的卡、退役的节点、删掉的消息）。

    换模型留下的旧空间不在这里处理：GC14 要求换模型重建全部向量，
    旧表只是历史包袱，删它需要用户明确动作。
    """
    if not db.vec_available():
        return 0
    row = conn.execute(
        "SELECT table_name FROM embedding_space WHERE model = ? ORDER BY id DESC LIMIT 1",
        (embed.model_name(settings),),
    ).fetchone()
    if row is None:
        return 0
    table = str(row["table_name"])
    try:
        keys = [str(r["item_key"]) for r in conn.execute(f'SELECT item_key FROM "{table}"')]
    except Exception:
        return 0
    live = _live_keys(conn)
    stale = [key for key in keys if key not in live]
    for key in stale:
        conn.execute(f'DELETE FROM "{table}" WHERE item_key = ?', (key,))
    conn.commit()
    return len(stale)
```

在 `reindex_all` 的成功分支（`payload = {"status": "done", ...}`）之前加：

```python
    pruned = prune_stale(conn, settings)
```

成功 payload 加 `"pruned": pruned`。

- [ ] **Step 4: 在 `app/main.py` 启动时对账**

`boot` 连接内、种学科之后加：

```python
        indexer_svc.reconcile_stale(boot)
```

- [ ] **Step 5: 在 `static/app.js` 的 `reindexEmbed` 加轮询上限**

`reindexEmbed` 整个函数替换为：

```js
async function reindexEmbed(subjectId) {
  const hint = document.getElementById('embed-hint');
  try {
    const started = await postJSON('/api/embed/reindex?subject_id=' + subjectId, {});
    if (hint) {
      hint.textContent = started.started === false
        ? '已有索引任务在进行，直接看进度'
        : '已开始建索引，进度自动刷新…';
    }
    let misses = 0;
    let ticks = 0;
    const timer = setInterval(async () => {
      ticks += 1;
      if (ticks > 400) {  // 最多盯 10 分钟，别无限轮询
        clearInterval(timer);
        if (hint) hint.textContent = '进度盯太久了，刷新页面看结果';
        return;
      }
      try {
        const data = await (await fetch('/api/embed/reindex')).json();
        misses = 0;
        if (hint) {
          hint.textContent = '建索引：' + data.status +
            (data.total ? ' ' + (data.done || 0) + '/' + data.total : '');
        }
        if (data.status === 'done' || data.status === 'error') {
          clearInterval(timer);
          if (data.status === 'done') setTimeout(() => window.location.reload(), 800);
        }
      } catch (err) {
        misses += 1;
        if (misses >= 5) {
          clearInterval(timer);
          if (hint) hint.textContent = '进度查询连续失败，稍后刷新页面';
        }
      }
    }, 1500);
  } catch (err) {
    alert('启动失败：' + err.message);
  }
}
```

- [ ] **Step 6: 给 `tests/m1_07_reindex.py` 补三个缺口**

在文件末尾的 `raise SystemExit(harness.finish("T7 嵌入索引"))` 之前加：

```python
print("⑤ 按学科重建：第二学科不进来")
fake2 = harness.FakeOllama()
settings2 = harness.temp_settings(
    embed={"enabled": True, "base_url": fake2.base_url, "model": "qwen3-embedding:0.6b", "timeout": 10}
)
client2 = harness.client(settings2)
conn = db.connect(settings2.db_path)
math2 = store.get_subject(conn, "math")
python2 = store.get_subject(conn, "python")
mid2, pid2 = int(math2["id"]), int(python2["id"])
store.insert_card(conn, {"subject_id": mid2, "card_type": "move", "title": "数学卡", "status": "active"})
store.insert_card(conn, {"subject_id": pid2, "card_type": "move", "title": "Python 卡", "status": "active"})
conn.commit()
embed.reset_health_cache()
client2.post("/api/embed/reindex", params={"subject_id": mid2})
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys = {r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')} if space else set()
harness.check("只索引数学", len([k for k in keys if k.startswith("card:")]) == 1, str(keys))
conn.close()
fake2.stop()

print("⑥ 离线时材料页按钮 disabled")
settings3 = harness.temp_settings(embed={"enabled": False})
client3 = harness.client(settings3)
html3 = client3.get("/materials", params={"subject": "math"}).text
harness.check("按钮带 disabled", "重建嵌入索引</button>" in html3 and "disabled" in html3, html3[:300])
```

（原有 `fake.stop()` 之后测试 ④ 仍按原顺序执行；本段放在 ④ 之后即可。）

- [ ] **Step 7: 跑测试，确认通过**

Run:
```bash
.venv\Scripts\python.exe tests\m1_14_embed_robust.py
.venv\Scripts\python.exe tests\m1_07_reindex.py
```
Expected: 两个脚本都 `全部通过`。

- [ ] **Step 8: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/services/indexer.py app/main.py static/app.js tests/m1_07_reindex.py tests/m1_14_embed_robust.py
git commit -m "M1R2-T7: 索引重启对账 + 陈旧向量清理 + 轮询上限"
```

---

### Task 8: 第一轮 triage 测试加固 + 流式 user 事件

**Files:**
- Modify: `app/services/chat.py`
- Modify: `templates/chat.html`
- Modify: `static/app.js`
- Modify: `tests/m1_02_page_events.py`
- Modify: `tests/m1_04_search_e2e.py`
- Modify: `tests/m1_05_chat_jump.py`
- Modify: `tests/m1_08_message_index.py`

**Interfaces:**
- Consumes: `chat.stream_turn(...) -> Iterator[dict]`；`store.add_message` 返回值
- Produces:
  - `stream_turn` 在落库用户消息后、调用模型前 yield `{"type": "user", "message_id": int}`
  - `templates/chat.html`: `window.STARMAP_FOCUS_MSG = {{ focus_message_id | tojson }};`
  - `static/app.js`: `appendUser(...)` 返回 article；流式 `user` 事件设置 `userArticle.dataset.messageId`

- [ ] **Step 1: 先加代码改动（本任务的测试是既有脚本的加固，先让新行为存在）**

`app/services/chat.py` 的 `stream_turn`，在 `_auto_title(...)` 之后加：

```python
    yield {"type": "user", "message_id": int(user_message["id"])}
```

`templates/chat.html` 第 140 行改为：

```html
  window.STARMAP_FOCUS_MSG = {{ focus_message_id | tojson }};
```

`static/app.js`：
- `appendUser` 末尾 `messagesEl.appendChild(article);` 之后加 `return article;`
- 提交处理里 `appendUser(text, localFiles);` 改为 `const userArticle = appendUser(text, localFiles);`
- 事件处理里（`evt.type === 'done'` 分支之前）加：

```js
        } else if (evt.type === 'user' && evt.message_id) {
          userArticle.dataset.messageId = evt.message_id;
```

- [ ] **Step 2: 改 `tests/m1_02_page_events.py`：卡片链接直测**

在 `print("③ ...")` 段之后加：

```python
print("④ 卡片链接也能直接点开，并记 search_open")
conn2 = db.connect(settings.db_path)
card_id = store.insert_card(
    conn2, {"subject_id": mid, "card_type": "move", "title": "洛必达卡片", "status": "active"}
)
conn2.commit()
conn2.close()
before_views = count("card_view")
before_opens = count("search_open")
search_cards_html = client.get("/search?subject=math&q=洛必达卡片").text
harness.check("卡片链接带 from=search", f"/card/{card_id}?from=search" in search_cards_html,
              search_cards_html[:300])
client.get(f"/card/{card_id}?from=search&q=洛必达卡片")
harness.check("card_view +1", count("card_view") == before_views + 1, str(count("card_view")))
harness.check("search_open +1", count("search_open") == before_opens + 1, str(count("search_open")))
```

（用独立的 `conn2` 写卡，避免和脚本原有 `conn` 的关闭时机纠缠；`count()` 仍用原连接读。）

- [ ] **Step 3: 改 `tests/m1_04_search_e2e.py`：`&` 断言钉消息 id**

把 ④ 段替换为：

```python
print("④ 带 & 的查询词不破坏链接，且钉住命中的消息 id")
conn = db.connect(settings.db_path)
extra = store.add_message(conn, session_id, "user", "洛必达&极限 转义测试")
conn.commit()
conn.close()
html2 = client.get("/search", params={"subject": "math", "q": "洛必达&极限"}).text
escaped = quote("洛必达&极限")
harness.check("& 被转义成 %26",
              f"q={escaped}" in html2, "未找到转义后的 q")
harness.check("同一条链接里钉住消息 id",
              f"msg={extra['id']}&from=search&q={escaped}" in html2,
              html2[:500])
```

- [ ] **Step 4: 改 `tests/m1_05_chat_jump.py`：tojson + 流式 user 事件**

在 ③ 段之后加：

```python
print("④ 模板用 |tojson 注入焦点 id")
template = (Path(__file__).resolve().parent.parent / "templates" / "chat.html").read_text(encoding="utf-8")
harness.check("STARMAP_FOCUS_MSG 走 tojson", "focus_message_id | tojson" in template, template[-300:])

print("⑤ 流式先发用户消息 id，动态气泡可被定位")
resp = client.post(f"/api/chat/{s1}/stream", json={"text": "极限怎么算", "image_paths": []})
body = resp.text
harness.check("流式响应含 user 事件", '"type": "user"' in body and '"message_id"' in body, body[:300])
harness.check("app.js 设置动态用户气泡的 data-message-id",
              "userArticle.dataset.messageId = evt.message_id" in js, "")
```

- [ ] **Step 5: 改 `tests/m1_08_message_index.py`：空内容 / 纯图不索引**

在 ④ 段之后加：

```python
print("⑤ 空内容与纯图消息不索引")
from app.services import indexer as indexer_svc
harness.check("空字符串不索引",
              indexer_svc.index_message(conn, settings, {"id": 900001, "content": "   "}) is False)
img_msg = store.add_message(conn, session_id, "user", "", parts=[{"type": "image", "path": "/media/x.png"}])
conn.commit()
harness.check("纯图消息不索引",
              indexer_svc.index_message(conn, settings, img_msg) is False)
space = db.one(conn, "SELECT table_name FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
keys4 = {r["item_key"] for r in db.rows(conn, f'SELECT item_key FROM "{space["table_name"]}"')} if space else set()
harness.check("没有 900001 键", "message:900001" not in keys4, str(keys4))
harness.check("没有纯图消息键", f"message:{img_msg['id']}" not in keys4, str(keys4))
```

- [ ] **Step 6: 跑四个加固测试，确认通过**

Run:
```bash
.venv\Scripts\python.exe tests\m1_02_page_events.py
.venv\Scripts\python.exe tests\m1_04_search_e2e.py
.venv\Scripts\python.exe tests\m1_05_chat_jump.py
.venv\Scripts\python.exe tests\m1_08_message_index.py
```
Expected: 四个脚本都 `全部通过`。

- [ ] **Step 7: 回归 + commit**

```bash
.venv\Scripts\python.exe tests\smoke_slice.py
git add app/services/chat.py templates/chat.html static/app.js tests/m1_02_page_events.py tests/m1_04_search_e2e.py tests/m1_05_chat_jump.py tests/m1_08_message_index.py
git commit -m "M1R2-T8: 第一轮 triage 测试加固 + 流式用户消息 id"
```

---

### Task 9: 文档与 spec §4 状态

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-11-15-milestone-spec.md`（§4 状态列）

**Interfaces:**
- Consumes: 无（纯文档）
- Produces: 无

- [ ] **Step 1: 更新 README「已知的坑 / 现状」**

把两条旧描述替换为：

```markdown
* **空白页防线已经有了**（M1 第二轮）：送页图之前先测墨迹占比（灰度 <128 的像素比例），
  低于 0.1% 直接跳过；实测 p17 空白页 0.0000%、正文页 2.3–2.9%，分得很开。
  模型输出里的 `source_page` 只接受真正送过的页码，写进 `node_source`。
* **树的粒度**：材料只到大纲粒度时（文本材料数得出条目行），叶子总数不得超过条目数；
  模型硬拆时会在生成后压平，被压掉的标题收进上级节点的别名，不静默丢。
  觉得压太粗可以到节点页「加子节点」手动补。
```

- [ ] **Step 2: 更新 README「手动划重点」**

在「可靠性」段落之后加一句：

```markdown
选区里的 `<img>`（比如消息里附的图）会单独收集 `src` 一起提交；服务端按 `/media/<name>`
找得到就作为原生多模态输入喂给抽卡模型，找不到就明确报错并说清是哪张图。
```

- [ ] **Step 3: spec §4 的 M1 状态不在本任务改**

阶段④全量冒烟通过之前，不许把 M1 标成「工程证据已完成」。这一步只确认 §12 的变更记录已由 Task 5 写入；§4 状态列由阶段⑥收尾时改。

- [ ] **Step 4: commit**

```bash
git add README.md
git commit -m "M1R2-T9: README 收口说明"
```

---

## 计划自审（三件套）

### 1) Spec 覆盖对照表

| Spec 节 | 要求 | 落在哪个任务 |
|---|---|---|
| §6.2 M1-4 空白页防线 | 送页图前测墨迹 <0.1% 跳过；输出能对回原页 | Task 1、Task 2 |
| §6.2 M1-5 树粒度收紧 | 大纲粒度不往下拆（提示词 + 校验/压平）；留手动加子节点出口 | Task 3、Task 4 |
| §6.2 M1-6 选区 `<img>` | 接进抽取调用；拿不到明确报错 | Task 5 |
| §6.3 工程证据 1 | 真实旧词命中三类 + 跳转高亮 | 第一轮 T2–T5 + Task 8 加固 + 阶段④冒烟 |
| §6.3 工程证据 2 | 双路融合；停 Ollama 退化不抛异常 | 第一轮 T6–T8 + Task 6 负例 + 阶段④冒烟 |
| §6.3 工程证据 3 | p17 空白页拦截，模型调用 0 | Task 1、Task 2 + 阶段④冒烟（真实 p17） |
| §6.3 工程证据 4 | 大纲材料生成树的叶子数 ≤ 条目数 | Task 3 + 阶段④冒烟（真实模型） |
| §6.3 工程证据 5 | 一条 SQL 算确认率且页面可见 | 第一轮 T1/T2 + 阶段④冒烟复核 |
| §6.5 风险 | Ollama 不在时退化全绿；索引有进度；粒度压粗留出口 | Task 7、Task 4、Task 6 |
| §12 契约变更 | `material_parts` 墨迹检测；`extract_from_turn` 加 `image_parts` | Task 5、Task 9 |
| R-TRIAGE-1（M1 第二轮项） | T2 卡片链接、T4 & 钉 id、T5 tojson/appendUser、T6 负例、T7 测试缺口/僵尸态/陈旧向量、T8 空内容 | Task 8、Task 6、Task 7 |
| R-TRIAGE-1（M2 项） | `schema_version == 5` 硬编码 | **不做**（M2 加 0006 时改 `>=`） |

### 2) 占位符扫描

- 全文无 `TBD` / `TODO` / `FIXME` / 悬空 stub；
- 新函数都有完整实现：`ink_ratio`、`material_parts_detail`、`_pick_page`、`_leaf_count`、`_drop_leaf_level`、`_drop_section_level`、`_flatten_outline`、`_entry_cap`、`_entry_cap_note`、`_capture_image_parts`、`reconcile_stale`、`_live_keys`、`prune_stale`、`addChildNode`；
- 新测试脚本都有完整的 setup / 断言 / `harness.finish`。

### 3) 跨任务类型/签名一致性

- `material_parts_detail` 的键：Task 1 定义 `parts/has_image/has_text/sent_pages/skipped_pages`；Task 2 只读这些键，一致。
- `_walk` 的 `counter`：Task 2 改成 dict（`nodes/leaves`）；Task 3 的 `_leaf_count` 独立，不依赖 `counter`，一致。
- `build_tree` 返回键：Task 2 加 `leaves/sources_*`；Task 3 加 `entry_cap/flattened_*`；Task 4–8 不消费这些键，冒烟只读，一致。
- `extract_from_turn`：Task 5 加 `image_parts` 关键字参数；Task 8 不动它，一致。
- `CaptureIn`：Task 5 加 `images`；前端 Task 5 发送 `images`，一致。
- `FakeOllama`：Task 6 改构造签名 `(models=None, fail_after=None)`；Task 7 使用 `fail_after=1` 和普通构造，一致；第一轮 m1_07/m1_08 用无参构造，默认值兼容。
- `reindex_all` 返回 payload：Task 7 加 `pruned`；m1_07 原有断言只读 `status/done/total`，不受影响。

---

## 阶段③ 最终全分支审查（预置）

- `review-package <计划> 340db76 <HEAD>` → 派 **opus** code-reviewer；
- 输入必须带：本计划、本轮 ledger 的 deferred-minor / parked 清单、第一轮 R-TRIAGE-1 未做项（M2 项）；
- findings → **一个** fix agent 修全部 → 一次 scoped re-review；残余按 5 轮 breaker 裁决。

## 阶段④ 冒烟 = M1 出口证据（预置）

脚本：`.superpowers/sdd/2026-11-16-m1-round2-closure/smoke_round2.py`

- 复制 `data/starmap.db` + `data/materials/` 到临时目录；独立端口 8799 起真实 uvicorn；
- 证据 1：真实旧词「洛必达」命中 cards / nodes / messages；`/chat?...&msg=` 注入焦点；
- 证据 2：本机无 Ollama → `embed.available=false` 时检索仍可用；双路由 `m1_08` 的假 Ollama 机械证明；
- 证据 3：真实 p17（`data/materials/14759a67327c.pdf`，从 DB 的 material #2 找）`pages="17"` 建树 → 502 且错误提到空白/无内容；`llm_call` 计数不变；
- 证据 4：把 `tests/fixtures/syllabus-gaoshu.md` 作为材料入库，**真模型**建树（临库、replace=true），叶子数 ≤ 条目数；
- 证据 5：`/chat` 页面可见「确认率」；
- M1-6：真实图片 `POST /api/capture` 的 400 路径（找不到图）不调用模型；有效图片路径由单测覆盖。
- Windows 坑：curl 中文 JSON 用 `--data @file`；GBK 控制台乱码是显示假象。

## 阶段⑤ 收尾

调 `superpowers:finishing-a-development-branch`：全量回归（9 个第一轮套件 + 6 个第二轮套件 + smoke）→ 呈现 merge/push/keep 选项 → **推送前向用户确认**。

## 阶段⑥ 记忆埋点

更新 `learning-starmap-project.md` 的「🚩 开工钩子」与状态段：M1 工程证据已收口，下一里程碑 M2（闸门）开工钩子；ledger 写 `.superpowers/sdd/2026-11-16-m1-round2-closure/progress.md`。
