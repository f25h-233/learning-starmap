# M1 第一轮 · 找得回（观测 + 召回）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让「十秒找回」从结构上可行：搜索能命中会话原文并跳回那一轮、嵌入能启用且可退化、回看行为有账可查、三个数在页面上可见。

**Architecture:** 单进程 Python（FastAPI + Jinja2 服务端渲染 + 原生 JS）。新增一张独立的 `ui_event` 轻表做观测；消息检索先走 `LIKE`（单用户规模，实测够快，O7 由数据回答）；向量路复用现有 `embed.py` + `sqlite-vec`，RRF 融合；嵌入索引做成带进度的后台任务，Ollama 不在时整条路自动退化。

**Tech Stack:** Python 3.14 / FastAPI / SQLite（FTS5 trigram + sqlite-vec）/ httpx / Jinja2 / 原生 JS。不引入新依赖。

**Spec:** `docs/superpowers/specs/2026-11-15-milestone-spec.md`（§6 M1、§5.4 缺口、§2 GC、§12 契约）

**Base commit:** `315ef12`（master）

**本计划的边界（一轮 ≠ 一个里程碑）：** 本计划只覆盖 **M1 第一轮**：

- 覆盖 spec §6.2 的 **M1-1 / M1-2 / M1-3**，以及 §6.3 工程证据 **1、2、5**；
- **不覆盖** M1-4（空白页）、M1-5（树粒度）、M1-6（选区图片）与工程证据 3、4 —— 那些属于 M1 第二轮，届时重写计划（前一轮的 Ruling 会改接口）。
- M1 里程碑状态在本文写完后仍是「进行中」，`spec §4` 的状态列等第二轮收尾时再改。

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

- 模型名零字面量；不新增第三方依赖（不装 pytest/numpy，测试沿用仓库的独立脚本风格）。
- 迁移只新增 `0005_ui_event.sql`，不改 `0001–0004`。
- 所有向量表操作先 DELETE 再 INSERT；FTS5 不变。
- 静态资源（app.js / app.css）改动后无需手动改版本号——`ASSET_VERSION` 取 mtime。
- **逃逸舱（每个任务都适用）：** 若断言数字 / 测试顺序与实现不符，按实际修正并在报告里写明偏差，无需请示；**若需求自相矛盾或无法同时满足 → 停下报告，不许挑一半照做。**
- 每个任务 = 一次 TDD 红绿 + 一个独立 commit（commit 消息前缀 `M1-T<N>:`）。
- 每个任务收尾跑一次 `tests/smoke_slice.py`，必须仍然全绿（mock、不花钱）。

---

## Review Focus（spec 没说死、但真人一用就会撞上的五类输入）

1. **两三个汉字的查询**（「极限」「导数」）：FTS5 trigram 命中不了。行为预期：LIKE 兜底照样搜得到消息/卡/节点。→ 测试在 Task 3。
2. **超长/带换行的消息**：搜索结果的上下文不能把版面撑爆，也不能把换行带进 `<li>`。行为预期：压成单行 + 命中词两侧上下文 + 省略号。→ 测试在 Task 3。
3. **Ollama 半死不活**（端口开着但模型没 pull / 调用超时）：行为预期：整条向量路退化，关键词照常，任何检索/聊天接口不抛异常。→ 测试在 Task 6、Task 7。
4. **搜索词里带 `&`、空格、中文**：链接拼 query string 必须转义。行为预期：点开仍命中同一查询、`from=search` 事件带原词。→ 测试在 Task 4。
5. **索引进行中重复点击 / 服务重启**：行为预期：进度状态机（queued/running/done/error）幂等可查，不会因为再点一次而崩。→ 测试在 Task 7。

---

## 文件结构（本轮改动面）

```
app/
  migrations/0005_ui_event.sql       新增：观测事件表
  services/observe.py                新增：record / summary（三个数）
  services/indexer.py                新增：卡片/节点/消息 → 向量索引 + 进度
  services/search.py                 改造：search_messages + search_all 加 messages
  services/chat.py                   改造：消息落库后增量索引
  store.py                           改造：like_search_messages
  textutil.py                        改造：make_snippet
  embed.py                           改造：enabled 检查 + reset_health_cache
  main.py                            改造：页面埋点、/api/search 扩 messages、/api/embed/reindex
templates/
  chat.html                          改造：侧栏三个数 + 跳转锚点 JS 变量
  search.html                        改造：链接带 from/q + 消息结果区
  materials.html                     改造：嵌入索引入口与进度
static/
  app.js                             改造：focusMessageFromQuery + reindexEmbed
  app.css                            改造：.msg.flash 高亮
tests/
  harness.py                         新增：临时环境 / mock / 假 Ollama / check
  m1_01_ui_event.py … m1_08_message_index.py   新增：每任务一个验收脚本
README.md                            改造：嵌入安装与索引说明
docs/superpowers/specs/2026-11-15-milestone-spec.md  不改（O7 的答案进 ledger）
```

---

## 任务总览（pipeline 顺序执行）

| 任务 | 交付 | 依赖 | Touches | implementer |
|---|---|---|---|---|
| 1 | `ui_event` 表 + observe 服务（三个数） | — | 0005.sql, observe.py, harness.py, m1_01 | haiku |
| 2 | 页面埋点接线 + 侧栏三个数显示 | 1 | main.py, chat.html, search.html, m1_02 | sonnet |
| 3 | 消息 LIKE 检索 + snippet（含 2000 条基准） | — | store.py, textutil.py, m1_03 | haiku |
| 4 | 消息检索服务（RRF）+ 搜索页消息区 + API | 3 | search.py, search.html, m1_04 | sonnet |
| 5 | 聊天页按 `message.id` 跳转定位高亮 | 2 | chat.html, app.js, app.css, m1_05 | haiku |
| 6 | 嵌入健康检查尊重 enabled + 假 Ollama 装置 | — | embed.py, harness.py, m1_06 | haiku |
| 7 | 全量索引 + 进度 + API + 材料页入口 + README | 1, 6 | indexer.py, main.py, materials.html, app.js, README, m1_07 | sonnet |
| 8 | 消息增量索引 | 7 | chat.py, m1_08 | haiku |

---

### Task 1: ui_event 迁移 + observe 服务

**Files:**
- Create: `app/migrations/0005_ui_event.sql`
- Create: `app/services/observe.py`
- Create: `tests/harness.py`
- Test: `tests/m1_01_ui_event.py`

**Interfaces:**
- Consumes: `app.db.insert(conn, table: str, values: dict) -> int`；`app.db.one/scalar/rows`；`app.db.utcnow() -> str`；`app.store.insert_card(conn, values: dict) -> int`；`app.store.get_subject(conn, ref) -> dict | None`。
- Produces:
  - `app.services.observe.record(conn, kind: str, *, subject_id=None, session_id=None, message_id=None, node_id=None, card_id=None, query: str | None = None) -> int`
  - `app.services.observe.summary(conn, subject_id: int | None = None) -> dict`，键固定为：`cards_active, cards_draft, cards_total, confirm_rate, confirm_pct, revisits, searches, search_opens, ten_sec_recalls`
  - `observe.EVENT_KINDS = ("tree_view","node_view","cards_view","card_view","search","search_open")`
  - `observe.REVISIT_KINDS = ("tree_view","cards_view","search_open")`
  - `tests.harness.check(label, condition, detail="") -> None`；`harness.finish(name) -> int`；`harness.temp_settings(*, embed: dict | None = None)`；`harness.set_mock_response(settings, task, text)`；`harness.client(settings)`（返回 `fastapi.testclient.TestClient`）

- [ ] **Step 1: 写失败测试 `tests/m1_01_ui_event.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T1：ui_event 迁移 + observe.record / observe.summary。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
harness.client(settings)  # create_app 会跑迁移、种两个学科

from app import db, store
from app.services import observe

conn = db.connect(settings.db_path)
subject = store.get_subject(conn, "math")
sid = int(subject["id"])

print("① 迁移")
version_max = db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0)
harness.check("schema_version 到 5", version_max == 5, str(version_max))
table = db.one(conn, "SELECT name FROM sqlite_master WHERE type='table' AND name='ui_event'")
harness.check("ui_event 表存在", table is not None, str(table))

print("② record 落库（记到另一个学科，避免污染下面 math 的计数）")
python = store.get_subject(conn, "python")
pid = int(python["id"])
event_id = observe.record(conn, "search", subject_id=pid, query="极限")
row = db.one(conn, "SELECT * FROM ui_event WHERE id = ?", (event_id,))
harness.check(
    "record 返回 id 且能读回",
    row is not None and row["kind"] == "search" and row["query"] == "极限",
    str(row),
)
try:
    observe.record(conn, "bogus")
    harness.check("未知事件要报错", False)
except ValueError:
    harness.check("未知事件要报错", True)

print("③ 三个数")
store.insert_card(conn, {"subject_id": sid, "card_type": "move", "title": "A", "status": "active"})
store.insert_card(conn, {"subject_id": sid, "card_type": "move", "title": "B", "status": "draft"})
conn.commit()
seeded = [
    ("search", "2026-11-16T01:00:00Z", "极限"),
    ("search_open", "2026-11-16T01:00:05Z", "极限"),
    ("search_open", "2026-11-16T01:00:30Z", "极限"),
    ("search_open", "2026-11-16T01:00:02Z", "导数"),
]
for kind, created_at, query in seeded:
    db.insert(
        conn,
        "ui_event",
        {"kind": kind, "subject_id": sid, "query": query, "created_at": created_at},
    )
conn.commit()
observe.record(conn, "tree_view", subject_id=sid)
summary = observe.summary(conn, sid)
harness.check("确认率 = 1/2", summary["confirm_rate"] == 0.5, str(summary))
harness.check("确认率显示 50%", summary["confirm_pct"] == "50%", summary["confirm_pct"])
harness.check("回看次数 = 1(tree) + 3(search_open)", summary["revisits"] == 4, str(summary["revisits"]))
harness.check("十秒找回只算 1 次（30 秒那次不算）", summary["ten_sec_recalls"] == 1, str(summary["ten_sec_recalls"]))
harness.check("搜索 1 次 / 点开 3 次", summary["searches"] == 1 and summary["search_opens"] == 3, str(summary))
harness.check("按学科过滤", observe.summary(conn, pid)["cards_total"] == 0)
conn.close()

raise SystemExit(harness.finish("T1 ui_event / observe"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_01_ui_event.py`
Expected: FAIL —— `ModuleNotFoundError: No module named 'app.services.observe'`（或 `tests.harness` 不存在）

- [ ] **Step 3: 写 `app/migrations/0005_ui_event.sql`**

```sql
-- 0005_ui_event.sql — 最小埋点：谁在什么时候看了什么（spec §17.4 的三个数）
--
-- 为什么和 evidence 分家（spec §6.4 D2）：evidence 是**评分事件**的语义，
-- 「看了一眼」不是提取；混进去会让 GC7（grade IS NULL ≠ 0）失去判据。
-- 这张表只回答「有没有回看」「有没有在十秒内找回」，不参与任何 S/D 计算。

CREATE TABLE IF NOT EXISTS ui_event (
  id         INTEGER PRIMARY KEY,
  kind       TEXT NOT NULL
             CHECK (kind IN ('tree_view','node_view','cards_view','card_view','search','search_open')),
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  session_id INTEGER REFERENCES session(id) ON DELETE SET NULL,
  message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  node_id    INTEGER REFERENCES node(id) ON DELETE SET NULL,
  card_id    INTEGER REFERENCES card(id) ON DELETE SET NULL,
  query      TEXT,                                  -- 搜索词原样；只有 search / search_open 用
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_ui_event_kind_time ON ui_event(kind, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ui_event_subject_time ON ui_event(subject_id, created_at DESC);
```

- [ ] **Step 4: 写 `app/services/observe.py`**

```python
"""最小埋点：谁在什么时候看了什么（spec §17.4 的三个数）。

和 evidence 分家的理由（spec D2）：evidence 是**评分事件**的语义，
「看了一眼」不是提取；把它混进去会让 GC7（grade IS NULL ≠ 0）失去判据。
所以这里是一张独立的轻表，只回答「有没有回看」「有没有在十秒内找回」。
"""

from __future__ import annotations

from .. import db
from ..db import insert, scalar, utcnow

EVENT_KINDS = (
    "tree_view",     # 点开知识树
    "node_view",     # 点开某个知识点
    "cards_view",    # 点开卡库
    "card_view",     # 点开某张卡
    "search",        # 发起一次搜索（query 原样）
    "search_open",   # 从搜索结果点开了某一项
)
REVISIT_KINDS = ("tree_view", "cards_view", "search_open")


def record(
    conn,
    kind: str,
    *,
    subject_id: int | None = None,
    session_id: int | None = None,
    message_id: int | None = None,
    node_id: int | None = None,
    card_id: int | None = None,
    query: str | None = None,
) -> int:
    if kind not in EVENT_KINDS:
        raise ValueError(f"未知事件：{kind}")
    with conn:
        return insert(
            conn,
            "ui_event",
            {
                "kind": kind,
                "subject_id": subject_id,
                "session_id": session_id,
                "message_id": message_id,
                "node_id": node_id,
                "card_id": card_id,
                "query": query,
                "created_at": utcnow(),
            },
        )


def _subject_clause(subject_id: int | None, column: str = "subject_id") -> tuple[str, tuple]:
    if subject_id is None:
        return "", ()
    return f" AND {column} = ?", (subject_id,)


def summary(conn, subject_id: int | None = None) -> dict:
    """§17.4 的三个数 + 分项。全是可直接复核的计数，不做加权。"""
    clause, params = _subject_clause(subject_id)
    cards = db.one(
        conn,
        "SELECT COALESCE(SUM(status = 'active'), 0) AS active, "
        "       COALESCE(SUM(status = 'draft'), 0) AS draft "
        "FROM card WHERE 1 = 1" + clause,
        params,
    ) or {}
    active = int(cards.get("active") or 0)
    draft = int(cards.get("draft") or 0)
    total = active + draft
    rate = round(active / total, 4) if total else None

    marks = ",".join("?" for _ in REVISIT_KINDS)
    revisits = int(
        scalar(
            conn,
            f"SELECT COUNT(*) FROM ui_event WHERE kind IN ({marks})" + clause,
            (*REVISIT_KINDS, *params),
            0,
        )
    )
    searches = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'search'" + clause, params, 0)
    )
    search_opens = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'search_open'" + clause, params, 0)
    )
    subject_where = " AND o.subject_id = ?" if subject_id is not None else ""
    ten_sec = int(
        scalar(
            conn,
            f"""
            SELECT COUNT(*) FROM ui_event o
            WHERE o.kind = 'search_open' AND COALESCE(o.query, '') <> ''{subject_where}
              AND EXISTS (
                SELECT 1 FROM ui_event s
                WHERE s.kind = 'search'
                  AND s.query = o.query
                  AND COALESCE(s.subject_id, -1) = COALESCE(o.subject_id, -1)
                  AND s.created_at <= o.created_at
                  AND (julianday(o.created_at) - julianday(s.created_at)) * 86400.0 <= 10.0
              )
            """,
            (subject_id,) if subject_id is not None else (),
            0,
        )
    )
    return {
        "cards_active": active,
        "cards_draft": draft,
        "cards_total": total,
        "confirm_rate": rate,
        "confirm_pct": f"{round(rate * 100)}%" if rate is not None else "—",
        "revisits": revisits,
        "searches": searches,
        "search_opens": search_opens,
        "ten_sec_recalls": ten_sec,
    }
```

- [ ] **Step 5: 写 `tests/harness.py`**

```python
"""M1 测试共用装置：临时数据目录、mock 配置、断言汇总。

不是产品代码，只被 tests/m1_*.py 使用。
"""

from __future__ import annotations

import atexit
import dataclasses
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_FAILURES: list[str] = []
_TEMP_DIRS: list[Path] = []


def check(label: str, condition: object, detail: str = "") -> None:
    ok = bool(condition)
    mark = "PASS" if ok else "FAIL"
    line = f"  [{mark}] {label}"
    if detail and not ok:
        line += f"  ← {detail}"
    print(line)
    if not ok:
        _FAILURES.append(label)


def finish(name: str) -> int:
    print()
    if _FAILURES:
        print(f"FAILED {name}: {len(_FAILURES)} 项没过 → {_FAILURES}")
        return 1
    print(f"全部通过：{name}")
    return 0


def temp_dir(prefix: str = "starmap-m1-") -> Path:
    path = Path(tempfile.mkdtemp(prefix=prefix))
    _TEMP_DIRS.append(path)
    return path


def _cleanup() -> None:
    for path in _TEMP_DIRS:
        shutil.rmtree(path, ignore_errors=True)


atexit.register(_cleanup)


def temp_settings(*, embed: dict | None = None):
    """临时数据目录 + tests/config.mock.toml；embed=... 覆盖写进 settings.raw。"""
    from app import config

    os.environ["STARMAP_DATA_DIR"] = str(temp_dir())
    settings = config.load_settings(ROOT / "tests" / "config.mock.toml")
    if embed is not None:
        settings.raw["embed"] = dict(embed)
    return settings


def set_mock_response(settings, task: str, text: str) -> None:
    mock = settings.providers["mock"]
    settings.providers["mock"] = dataclasses.replace(
        mock, responses={**mock.responses, task: text}
    )


def client(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app(settings))
```

- [ ] **Step 6: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_01_ui_event.py`
Expected: 全部 PASS，末行 `全部通过：T1 ui_event / observe`

- [ ] **Step 7: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
git add app/migrations/0005_ui_event.sql app/services/observe.py tests/harness.py tests/m1_01_ui_event.py
git commit -m "M1-T1: ui_event 轻表 + observe 服务（三个数）"
```

---

### Task 2: 页面埋点接线 + 侧栏三个数

**Files:**
- Modify: `app/main.py`（import、page_ctx、chat/tree/node/cards/card/search 六个页面处理器）
- Modify: `templates/chat.html`（侧栏观测行）
- Modify: `templates/search.html`（节点/卡片链接带 `from=search&q=`）
- Test: `tests/m1_02_page_events.py`

**Interfaces:**
- Consumes: Task 1 的 `observe.record` / `observe.summary`；`store.one`；`current_subject` / `page_ctx`（本文件内）；FastAPI `Request.query_params`。
- Produces: 页面上下文新增键 `observation: dict`（结构同 Task 1 的 summary）；事件语义：访问 `/tree`→`tree_view`，`/node/{id}`→`node_view`，`/cards`→`cards_view`，`/card/{id}`→`card_view`，`/search?q=…`→`search`，带 `from=search` 的 `/node`、`/card`、`/chat`→`search_open`。

- [ ] **Step 1: 写失败测试 `tests/m1_02_page_events.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T2：页面埋点接线 + 侧栏三个数可见。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import observe

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="观测测试")
conn.commit()
message = store.add_message(conn, session_id, "user", "洛必达怎么用？")
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "已确认卡", "status": "active"})
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "待确认卡", "status": "draft"})
node_id = store.insert_node(conn, mid, "观测测试知识点", slug="observe-test", kind="leaf")
conn.commit()
conn.close()

print("① 每次浏览都落一条事件")
client.get("/chat?subject=math")
client.get("/tree?subject=math")
client.get("/cards?subject=math")
client.get(f"/node/{node_id}?from=search&q=洛必达")
client.get("/search?subject=math&q=洛必达")
client.get(
    f"/chat?subject=math&session_id={session_id}&msg={message['id']}&from=search&q=洛必达"
)

conn = db.connect(settings.db_path)


def count(kind: str) -> int:
    return int(
        db.scalar(
            conn,
            "SELECT COUNT(*) FROM ui_event WHERE kind = ? AND subject_id = ?",
            (kind, mid),
            0,
        )
    )


harness.check("tree_view 记了 1 次", count("tree_view") == 1, str(count("tree_view")))
harness.check("cards_view 记了 1 次", count("cards_view") == 1, str(count("cards_view")))
harness.check("node_view 记了 1 次", count("node_view") == 1, str(count("node_view")))
search_row = db.one(
    conn, "SELECT query FROM ui_event WHERE kind = 'search' AND subject_id = ?", (mid,)
)
harness.check(
    "search 事件带原查询词",
    count("search") == 1 and search_row is not None and search_row["query"] == "洛必达",
    str(search_row),
)
harness.check("search_open 记了 2 次（节点 + 消息）", count("search_open") == 2, str(count("search_open")))
harness.check(
    "十秒找回 ≥ 1",
    observe.summary(conn, mid)["ten_sec_recalls"] >= 1,
    str(observe.summary(conn, mid)),
)

print("② 侧栏三个数可见")
chat_html = client.get("/chat?subject=math").text
harness.check("侧栏显示确认率 50%", "确认率 50%" in chat_html, chat_html[:200])
harness.check("侧栏显示回看次数", "回看" in chat_html)
harness.check("侧栏显示十秒找回", "十秒找回" in chat_html)

print("③ 搜索结果的链接带 from/q")
search_html = client.get("/search?subject=math&q=洛必达").text
harness.check("节点/卡片链接带 from=search", "from=search" in search_html)
conn.close()

raise SystemExit(harness.finish("T2 页面埋点"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_02_page_events.py`
Expected: FAIL —— `tree_view 记了 1 次` 等检查全红（事件数为 0），侧栏也没有「确认率」

- [ ] **Step 3: 改 `app/main.py`**

3a. 在 `from .services import cards as cards_svc` 旁边加一行：

```python
from .services import observe as observe_svc
```

3b. 把 `page_ctx` 整段替换为（新增最后一项 `observation`）：

```python
    def page_ctx(request: Request, conn, view: str, subject: dict, **extra: Any) -> dict:
        ctx = {
            "request": request,
            "view": view,
            "subjects": store.list_subjects(conn),
            "subject": subject,
            "stats": store.subject_stats(conn, int(subject["id"])),
            "embed_status": embed.status(settings),
            "card_tier": cards_svc.get_tier(conn),
            "asset_v": ASSET_VERSION,
            "observation": observe_svc.summary(conn, int(subject["id"])),
        }
        ctx.update(extra)
        return ctx
```

3c. `chat_page` 整段替换（新增 `msg` 参数、焦点校验、`search_open` 记录）：

```python
    @app.get("/chat", response_class=HTMLResponse)
    def chat_page(
        request: Request,
        subject: str | None = None,
        session_id: int | None = None,
        msg: int | None = None,
        conn=Depends(get_conn),
    ):
        subj = current_subject(conn, subject)
        sessions = store.list_sessions(conn, int(subj["id"]))
        if session_id is None and sessions:
            session_id = int(sessions[0]["id"])
        if session_id is None:
            session_id = store.create_session(conn, int(subj["id"]))
            sessions = store.list_sessions(conn, int(subj["id"]))
        session = store.get_session(conn, session_id)
        if session is None:
            raise HTTPException(404, "会话不存在")
        messages = _enrich(store.list_messages(conn, session_id))
        focus_message_id = None
        if msg is not None:
            anchor = store.one(
                conn,
                "SELECT id FROM message WHERE id = ? AND session_id = ?",
                (msg, session_id),
            )
            if anchor is not None:
                focus_message_id = int(anchor["id"])
        if request.query_params.get("from") == "search":
            observe_svc.record(
                conn,
                "search_open",
                subject_id=int(subj["id"]),
                session_id=session_id,
                message_id=focus_message_id,
                query=request.query_params.get("q") or None,
            )
        session_drafts = store.session_cards(conn, session_id, statuses=("draft",))
        session_active = store.session_cards(conn, session_id, statuses=("active",))
        return TEMPLATES.TemplateResponse(
            request,
            "chat.html",
            page_ctx(
                request,
                conn,
                "chat",
                subj,
                sessions=sessions,
                session=session,
                messages=messages,
                focus_message_id=focus_message_id,
                drafts=session_drafts,
                session_cards=session_active,
            ),
        )
```

3d. `tree_page`：在 `subj = current_subject(conn, subject)` 之后加一行：

```python
        observe_svc.record(conn, "tree_view", subject_id=int(subj["id"]))
```

3e. `node_page`：在 `node = store.node_by_id(...)` / 404 检查之后加：

```python
        observe_svc.record(
            conn, "node_view", subject_id=int(node["subject_id"]), node_id=node_id
        )
        if request.query_params.get("from") == "search":
            observe_svc.record(
                conn,
                "search_open",
                subject_id=int(node["subject_id"]),
                node_id=node_id,
                query=request.query_params.get("q") or None,
            )
```

3f. `cards_page`：在 `subj = current_subject(conn, subject)` 之后加一行：

```python
        observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
```

3g. `card_page`：在 `subj = ...` 之后加：

```python
        observe_svc.record(
            conn, "card_view", subject_id=int(subj["id"]), card_id=card_id
        )
        if request.query_params.get("from") == "search":
            observe_svc.record(
                conn,
                "search_open",
                subject_id=int(subj["id"]),
                card_id=card_id,
                query=request.query_params.get("q") or None,
            )
```

3h. `search_page` 整段替换（记录 search 事件；空结果的 result 补 `messages` 键）：

```python
    @app.get("/search", response_class=HTMLResponse)
    def search_page(request: Request, q: str = "", subject: str | None = None, conn=Depends(get_conn)):
        subj = current_subject(conn, subject)
        if q.strip():
            observe_svc.record(conn, "search", subject_id=int(subj["id"]), query=q.strip())
        result = (
            search_svc.search_all(conn, settings, q, subject_id=int(subj["id"]))
            if q
            else {"cards": [], "nodes": [], "messages": []}
        )
        return TEMPLATES.TemplateResponse(
            request,
            "search.html",
            page_ctx(request, conn, "search", subj, q=q, result=result),
        )
```

- [ ] **Step 4: 改 `templates/chat.html`**

侧栏 `.sidebar-foot` 里、现有 `.stat` 那行下面加：

```html
      <div class="stat observe">
        确认率 {{ observation.confirm_pct }}（{{ observation.cards_active }}/{{ observation.cards_total }}）
        · 回看 {{ observation.revisits }} 次 · 十秒找回 {{ observation.ten_sec_recalls }} 次
      </div>
```

- [ ] **Step 5: 改 `templates/search.html`**

把节点链接与卡片链接加上来源参数：

```html
        <li><a href="/node/{{ n.id }}?from=search&q={{ q | urlencode }}">{{ n.title }}</a> <small class="muted">{{ n.slug }}</small></li>
```

```html
          <a href="/card/{{ c.id }}?from=search&q={{ q | urlencode }}">{{ c.title }}</a>
```

- [ ] **Step 6: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_02_page_events.py`
Expected: 全 PASS，末行 `全部通过：T2 页面埋点`

- [ ] **Step 7: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
git add app/main.py templates/chat.html templates/search.html tests/m1_02_page_events.py
git commit -m "M1-T2: 页面埋点接线 + 侧栏三个数"
```

---

### Task 3: 消息 LIKE 检索 + snippet（含 2000 条基准）

**Files:**
- Modify: `app/store.py`（末尾「短词兜底」区域加 `like_search_messages`）
- Modify: `app/textutil.py`（加 `make_snippet`）
- Test: `tests/m1_03_message_search.py`

**Interfaces:**
- Consumes: 现有 `store.rows(conn, sql, params) -> list[dict]`；`message` / `session` 表。
- Produces:
  - `store.like_search_messages(conn, query: str, *, subject_id: int | None = None, limit: int = 20) -> list[dict]`，返回行含 `id, session_id, seq, role, content, created_at, session_title, subject_id`
  - `textutil.make_snippet(text: str | None, query: str, width: int = 80) -> str`

**决定记录（写进报告与 ledger）：** spec O7（消息检索要不要建 `message_fts`）本轮用数据回答——真实库 10 条消息实测 `LIKE` 单次 1.2ms；本任务带 2000 条消息的基准断言（<100ms）。单用户规模不建 `message_fts`。

- [ ] **Step 1: 写失败测试 `tests/m1_03_message_search.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T3：消息 LIKE 检索 + snippet + 2000 条基准。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
harness.client(settings)

from app import db, store
from app.textutil import make_snippet

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
python = store.get_subject(conn, "python")
mid = int(math["id"])
pid = int(python["id"])
s1 = store.create_session(conn, mid, title="高数会话")
s2 = store.create_session(conn, pid, title="Python 会话")
conn.commit()
m1 = store.add_message(conn, s1, "user", "洛必达法则用之前要检查什么？")
store.add_message(conn, s1, "assistant", "先判型：分子分母同时趋零才是 0/0。")
m3 = store.add_message(conn, s2, "user", "Python 里的极限？不存在的。")

print("① 命中与学科过滤")
hits = store.like_search_messages(conn, "洛必达", subject_id=mid)
harness.check("高数会话命中 1 条", len(hits) == 1 and int(hits[0]["id"]) == int(m1["id"]), str(hits))
harness.check("命中行带会话标题", hits and hits[0]["session_title"] == "高数会话", str(hits[:1]))

print("② 两个字也能搜（trigram 失效的兜底）")
two = store.like_search_messages(conn, "极限", subject_id=pid)
harness.check("两字查询命中 Python 会话", any(int(r["id"]) == int(m3["id"]) for r in two), str(two))

print("③ snippet")
long_text = "甲" * 200 + "洛必达" + "乙" * 200
snippet = make_snippet(long_text, "洛必达")
harness.check("snippet 含命中词", "洛必达" in snippet, snippet)
harness.check("snippet 两侧有省略号", snippet.startswith("…") and snippet.endswith("…"), snippet)
flat = make_snippet("第一行\n第二行 极限", "极限")
harness.check("snippet 不含换行", "\n" not in flat, repr(flat))

print("④ 2000 条消息基准（O7 的数据）")
with conn:
    conn.executemany(
        "INSERT INTO message(session_id, seq, role, content, created_at) VALUES (?,?,?,?,?)",
        [
            (s1, 1000 + i, "user", f"第 {i} 条消息：极限、导数、洛必达", db.utcnow())
            for i in range(2000)
        ],
    )
started = time.perf_counter()
for _ in range(20):
    store.like_search_messages(conn, "极限", subject_id=mid, limit=20)
avg_ms = (time.perf_counter() - started) / 20 * 1000
harness.check("2000 条下 LIKE 平均 < 100ms", avg_ms < 100, f"{avg_ms:.1f}ms")
print(f"      实测：{avg_ms:.1f} ms/次")

conn.close()
raise SystemExit(harness.finish("T3 消息检索数据层"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_03_message_search.py`
Expected: FAIL —— `AttributeError: module 'app.store' has no attribute 'like_search_messages'`

- [ ] **Step 3: 在 `app/textutil.py` 末尾加 `make_snippet`**

```python
def make_snippet(text: str | None, query: str, width: int = 80) -> str:
    """给搜索结果做一段带命中词的上下文：压成单行，命中词两侧各留 width 个字符。"""
    flat = _SPACES.sub(" ", (text or "").replace("\r", " ")).strip()
    if not flat:
        return ""
    q = (query or "").strip()
    index = flat.lower().find(q.lower()) if q else -1
    if index < 0:
        clipped = flat[: width * 2]
        return clipped + ("…" if len(flat) > len(clipped) else "")
    start = max(0, index - width)
    end = min(len(flat), index + len(q) + width)
    return ("…" if start > 0 else "") + flat[start:end] + ("…" if end < len(flat) else "")
```

- [ ] **Step 4: 在 `app/store.py` 末尾（`like_search_cards` 之后）加 `like_search_messages`**

```python
def like_search_messages(
    conn, query: str, *, subject_id: int | None = None, limit: int = 20
) -> list[dict]:
    """消息级检索的关键词路（含两字中文）。

    单用户规模下 LIKE 足够：本机真实库 10 条消息单次 1.2ms；
    tests/m1_03_message_search.py 用 2000 条消息把「<100ms」钉住（spec O7 的数据）。
    """
    q = (query or "").strip()
    if not q:
        return []
    pattern = f"%{q}%"
    sql = (
        "SELECT m.id, m.session_id, m.seq, m.role, m.content, m.created_at, "
        "s.title AS session_title, s.subject_id "
        "FROM message m JOIN session s ON s.id = m.session_id "
        "WHERE m.role IN ('user', 'assistant') AND m.content LIKE ?"
    )
    params: list[Any] = [pattern]
    if subject_id is not None:
        sql += " AND s.subject_id = ?"
        params.append(subject_id)
    sql += " ORDER BY m.id DESC LIMIT ?"
    params.append(limit)
    return rows(conn, sql, params)
```

- [ ] **Step 5: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_03_message_search.py`
Expected: 全 PASS，含一行实测毫秒数

- [ ] **Step 6: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
git add app/store.py app/textutil.py tests/m1_03_message_search.py
git commit -m "M1-T3: 消息 LIKE 检索 + snippet（O7 基准）"
```

---

### Task 4: 消息检索服务（RRF）+ 搜索页消息区

**Files:**
- Modify: `app/services/search.py`
- Modify: `templates/search.html`（消息结果区 + 输入提示语）
- Test: `tests/m1_04_search_e2e.py`

**Interfaces:**
- Consumes: Task 3 的 `store.like_search_messages` / `textutil.make_snippet`；现有 `embed.search(conn, settings, query, k) -> list[(item_key, distance)]`；现有 `rrf_fuse(rankings, k=60)`；现有 `store.rows`。
- Produces: `search.search_messages(conn, settings, query, *, subject_id=None, limit=10) -> list[dict]`（每行含 `snippet`）；`search.search_all(...)` 的返回 dict 新增 `"messages"` 键；`GET /api/search` 因此自动返回 messages。

- [ ] **Step 1: 写失败测试 `tests/m1_04_search_e2e.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T4：消息检索服务 + 搜索页消息区 + /api/search。"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="洛必达会话")
conn.commit()
user = store.add_message(conn, session_id, "user", "洛必达法则用之前要检查什么？我老是直接套。")
store.add_message(conn, session_id, "assistant", "先判型：分子分母同时趋零才是 0/0。")
conn.commit()
conn.close()

print("① API 返回三类")
resp = client.get("/api/search", params={"q": "洛必达", "subject_id": mid})
harness.check("GET /api/search 200", resp.status_code == 200, resp.text[:300])
body = resp.json()
harness.check("有 messages 键", "messages" in body, str(body)[:200])
messages = body.get("messages") or []
harness.check("消息命中 1 条", len(messages) == 1, str(messages)[:300])
if messages:
    hit = messages[0]
    harness.check("命中 id 正确", int(hit["id"]) == int(user["id"]), str(hit))
    harness.check("带 snippet", "洛必达" in (hit.get("snippet") or ""), str(hit.get("snippet")))
    harness.check("带会话标题", hit.get("session_title") == "洛必达会话", str(hit))

print("② 两个字查询")
resp2 = client.get("/api/search", params={"q": "极限", "subject_id": mid})
harness.check("两字查询 200 且返回 messages 键", resp2.status_code == 200 and "messages" in resp2.json(), resp2.text[:200])

print("③ 搜索页消息区 + 跳转链接")
html = client.get("/search", params={"subject": "math", "q": "洛必达"}).text
harness.check("页面出现会话消息区", "会话消息" in html)
harness.check("消息链接带 msg 锚点", f"msg={user['id']}" in html, html[:300])
expected_q = quote("洛必达")
harness.check("链接里的查询词已转义", f"q={expected_q}" in html, expected_q)

print("④ 带 & 的查询词不破坏链接")
conn = db.connect(settings.db_path)
store.add_message(conn, session_id, "user", "洛必达&极限 转义测试")
conn.commit()
conn.close()
html2 = client.get("/search", params={"subject": "math", "q": "洛必达&极限"}).text
harness.check("& 被转义成 %26", "q=%E6%B4%9B%E5%BF%85%E8%BE%BE%26%E6%9E%81%E9%99%90" in html2, "未找到转义后的 q")

raise SystemExit(harness.finish("T4 消息检索服务"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_04_search_e2e.py`
Expected: FAIL —— `有 messages 键` 红；`search_messages` 不存在时页面区也不出现

- [ ] **Step 3: 改 `app/services/search.py`**

3a. 顶部导入改为（加 `make_snippet`）：

```python
from ..textutil import make_snippet, parse_tags
```

3b. 在 `search_all` 之前插入两个函数：

```python
def _load_messages(
    conn, ids: Sequence[int], query: str, *, subject_id: int | None, limit: int
) -> list[dict]:
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    sql = (
        "SELECT m.id, m.session_id, m.seq, m.role, m.content, m.created_at, "
        "s.title AS session_title, s.subject_id "
        "FROM message m JOIN session s ON s.id = m.session_id "
        f"WHERE m.id IN ({marks})"
    )
    params: list[Any] = list(ids)
    if subject_id is not None:
        sql += " AND s.subject_id = ?"
        params.append(subject_id)
    found = {int(row["id"]): row for row in store.rows(conn, sql, params)}
    out: list[dict] = []
    for message_id in ids:
        row = found.get(message_id)
        if row is None:
            continue
        row["snippet"] = make_snippet(row.get("content"), query)
        out.append(row)
        if len(out) >= limit:
            break
    return out


def search_messages(
    conn,
    settings: Settings,
    query: str,
    *,
    subject_id: int | None = None,
    limit: int = 10,
) -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    keyword_ids = [
        int(row["id"])
        for row in store.like_search_messages(
            conn, query, subject_id=subject_id, limit=limit * 3
        )
    ]
    if len(query) < 3:
        # trigram 索引不到 3 字以下，向量路对短词的收益也不稳；直接走关键词
        return _load_messages(conn, keyword_ids, query, subject_id=subject_id, limit=limit)
    keyword_hits = [f"message:{message_id}" for message_id in keyword_ids]
    vector_hits = [
        key
        for key, _distance in embed.search(conn, settings, query, k=limit * 3)
        if key.startswith("message:")
    ]
    fused = rrf_fuse([keyword_hits, vector_hits])
    ids: list[int] = []
    for key, _score in fused:
        try:
            ids.append(int(key.split(":", 1)[1]))
        except (ValueError, IndexError):
            continue
    return _load_messages(conn, ids, query, subject_id=subject_id, limit=limit)
```

3c. `search_all` 整段替换：

```python
def search_all(conn, settings: Settings, query: str, *, subject_id: int | None = None, limit: int = 10) -> dict:
    return {
        "query": query,
        "cards": search_cards(conn, settings, query, subject_id=subject_id, limit=limit),
        "nodes": search_nodes(conn, settings, query, subject_id=subject_id, limit=limit),
        "messages": search_messages(conn, settings, query, subject_id=subject_id, limit=limit),
    }
```

- [ ] **Step 4: 改 `templates/search.html`**

4a. 输入框提示语改成：

```html
    <input type="search" name="q" value="{{ q }}" placeholder="搜知识点、卡片、会话原文…" autofocus>
```

4b. 在 `{% if q %}` 之后、`<h3>知识点` 之前插入消息区：

```html
    <h3>会话消息（{{ result.messages | length }}）</h3>
    {% if result.messages %}
      <ul class="plain-list">
        {% for m in result.messages %}
        <li>
          <a href="/chat?subject={{ subject.slug }}&session_id={{ m.session_id }}&msg={{ m.id }}&from=search&q={{ q | urlencode }}">{{ m.snippet }}</a>
          <small class="muted">{{ '我' if m.role == 'user' else '老师' }} · {{ m.session_title or '未命名会话' }} · {{ m.created_at[:16] | replace('T', ' ') }}</small>
        </li>
        {% endfor %}
      </ul>
    {% else %}<p class="muted small">没有命中。</p>{% endif %}
```

- [ ] **Step 5: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_04_search_e2e.py`
Expected: 全 PASS，末行 `全部通过：T4 消息检索服务`

- [ ] **Step 6: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
git add app/services/search.py templates/search.html tests/m1_04_search_e2e.py
git commit -m "M1-T4: 消息检索 RRF + 搜索页消息区"
```

---

### Task 5: 聊天页按 message.id 跳转定位高亮

**Files:**
- Modify: `templates/chat.html`（`window.STARMAP_FOCUS_MSG`）
- Modify: `static/app.js`（focus 函数 + DOMContentLoaded）
- Modify: `static/app.css`（`.msg.flash`）
- Test: `tests/m1_05_chat_jump.py`

**Interfaces:**
- Consumes: Task 2 已把 `focus_message_id: int | None` 放进 chat 模板上下文。
- Produces: `window.STARMAP_FOCUS_MSG`（int 或 null）；`focusMessageFromQuery()`（app.js 内，无返回值）。

- [ ] **Step 1: 写失败测试 `tests/m1_05_chat_jump.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T5：聊天页按 message.id 跳转定位高亮。"""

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
s1 = store.create_session(conn, mid, title="会话一")
s2 = store.create_session(conn, mid, title="会话二")
conn.commit()
m1 = store.add_message(conn, s1, "user", "目标这一轮")
m2 = store.add_message(conn, s2, "user", "别的会话")
conn.commit()
conn.close()

print("① 跳转锚点")
html = client.get(f"/chat?subject=math&session_id={s1}&msg={m1['id']}").text
harness.check("页面含该消息的 data-message-id", f'data-message-id="{m1["id"]}"' in html)
harness.check("页面注入焦点 id", f"window.STARMAP_FOCUS_MSG = {m1['id']}" in html, html[:300])
html_plain = client.get(f"/chat?subject=math&session_id={s1}").text
harness.check("不带 msg 时焦点为 null", "window.STARMAP_FOCUS_MSG = null" in html_plain)

print("② 跨会话的 msg 不生效")
html_other = client.get(f"/chat?subject=math&session_id={s1}&msg={m2['id']}").text
harness.check("别的会话的消息 id 被忽略", "window.STARMAP_FOCUS_MSG = null" in html_other)

print("③ 前端定位与高亮")
js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
css = (Path(__file__).resolve().parent.parent / "static" / "app.css").read_text(encoding="utf-8")
harness.check("app.js 有 focusMessageFromQuery", "function focusMessageFromQuery" in js)
harness.check("app.js 读取 STARMAP_FOCUS_MSG", "STARMAP_FOCUS_MSG" in js)
harness.check("app.js 滚到消息并加类", "scrollIntoView" in js and "classList.add('flash')" in js)
harness.check("app.css 有 .msg.flash", ".msg.flash" in css)

raise SystemExit(harness.finish("T5 聊天跳转"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_05_chat_jump.py`
Expected: FAIL —— `window.STARMAP_FOCUS_MSG` 不存在；app.js 也没有 `focusMessageFromQuery`

- [ ] **Step 3: 改 `templates/chat.html` 的 scripts 块**

```html
{% block scripts %}
<script>
  window.STARMAP_SESSION_ID = {{ session.id }};
  window.STARMAP_DRAFT_COUNT = {{ drafts | length }};
  window.STARMAP_FOCUS_MSG = {{ focus_message_id or 'null' }};
  bindComposer({{ session.id }});
</script>
{% endblock %}
```

- [ ] **Step 4: 改 `static/app.js`**

4a. 在 `document.addEventListener('DOMContentLoaded', () => { renderMath(document); });` 之后加：

```js
// ── 从搜索结果跳回来的那一轮：滚到它、闪一下 ─────────────
function focusMessageFromQuery() {
  const id = window.STARMAP_FOCUS_MSG;
  if (!id) return;
  const el = document.querySelector('.msg[data-message-id="' + id + '"]');
  if (!el) return;
  el.scrollIntoView({ block: 'center' });
  el.classList.add('flash');
  setTimeout(() => el.classList.remove('flash'), 4000);
}

document.addEventListener('DOMContentLoaded', focusMessageFromQuery);
```

4b. 在流式 `done` 事件里（`ui.body.dataset.streaming` 清理附近）加一行，让新消息也带 id：

```js
          ui.article.dataset.messageId = evt.message_id;
```

- [ ] **Step 5: 在 `static/app.css` 末尾加**

```css
/* 从搜索结果跳回来的那一轮：闪一下，别让眼睛找 */
.msg.flash { animation: msg-flash 1.1s ease-out 2; border-radius: 12px; }
@keyframes msg-flash {
  0% { background: rgba(255, 205, 86, 0.45); }
  100% { background: transparent; }
}
```

- [ ] **Step 6: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_05_chat_jump.py`
Expected: 全 PASS，末行 `全部通过：T5 聊天跳转`

- [ ] **Step 7: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
git add templates/chat.html static/app.js static/app.css tests/m1_05_chat_jump.py
git commit -m "M1-T5: 聊天页按 message.id 定位高亮"
```

---

### Task 6: 嵌入健康检查尊重 enabled + 假 Ollama 装置

**Files:**
- Modify: `app/embed.py`
- Modify: `tests/harness.py`（加 `FakeOllama`，其余不动）
- Test: `tests/m1_06_embed_health.py`

**Interfaces:**
- Consumes: 现有 `embed.base_url/model_name/_timeout`、`embed.embed_texts`、`embed.store_vector`、`embed.search`、`db.vec_available`。
- Produces:
  - `embed.available(settings: Settings) -> bool`：新增「`[embed].enabled=false` 一律 False」的前置判断（配置优先于探测）。
  - `embed.reset_health_cache() -> None`：清空 30 秒健康缓存（测试启停假服务、或运行时改配置用）。
  - `tests.harness.FakeOllama`：`.base_url`（属性）、`.vector(text) -> list[float]`（8 维）、`.stop()`。

- [ ] **Step 1: 写失败测试 `tests/m1_06_embed_health.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T6：嵌入健康检查尊重 enabled + 假 Ollama 双路行为。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

from app import db, embed

fake = harness.FakeOllama()
settings = harness.temp_settings(
    embed={
        "enabled": True,
        "base_url": fake.base_url,
        "model": "qwen3-embedding:0.6b",
        "timeout": 10,
    }
)
harness.client(settings)  # 建库（含 vec 扩展）

print("① 在线：探测与批量嵌入")
embed.reset_health_cache()
harness.check("available = True", embed.available(settings) is True)
status = embed.status(settings)
harness.check("status.available = True", status["available"] is True, str(status))
vectors = embed.embed_texts(settings, ["极限", "洛必达"])
harness.check("返回两条 8 维向量", vectors is not None and len(vectors) == 2 and len(vectors[0]) == 8, str(vectors))

print("② 存向量 + 检索")
conn = db.connect(settings.db_path)
stored = embed.store_vector(conn, settings, "message:1", vectors[0])
harness.check("store_vector 成功", stored is True)
hits = embed.search(conn, settings, "极限", k=5)
harness.check("向量检索命中 message:1", any(key == "message:1" for key, _ in hits), str(hits))

print("③ 关掉服务：退化且不抛异常")
fake.stop()
embed.reset_health_cache()
harness.check("available = False", embed.available(settings) is False)
harness.check("embed_texts 返回 None", embed.embed_texts(settings, ["极限"]) is None)
harness.check("search 返回空列表", embed.search(conn, settings, "极限", k=5) == [])

print("④ 配置 enabled=false 时即使服务在线也不可用")
fake2 = harness.FakeOllama()
settings2 = harness.temp_settings(
    embed={"enabled": False, "base_url": fake2.base_url, "model": "qwen3-embedding:0.6b"}
)
embed.reset_health_cache()
harness.check("enabled=false → available False", embed.available(settings2) is False)
harness.check("status.enabled = False", embed.status(settings2)["enabled"] is False)
fake2.stop()
conn.close()

raise SystemExit(harness.finish("T6 嵌入健康检查"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_06_embed_health.py`
Expected: FAIL —— `AttributeError: module 'tests.harness' has no attribute 'FakeOllama'`（以及 `embed.reset_health_cache` 不存在）

- [ ] **Step 3: 改 `app/embed.py`**

3a. `available` 开头加 enabled 前置判断（保留原有缓存与探测逻辑）：

```python
def available(settings) -> bool:
    """Ollama 装着、跑着、且模型已 pull。结果缓存 30 秒，避免每次检索都打一次。"""
    global _health_cache
    if not bool(settings.embed_section.get("enabled", True)):
        return False
    now = time.time()
    if _health_cache and now - _health_cache[0] < _HEALTH_TTL:
        return _health_cache[1]
    ok = False
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(f"{base_url(settings)}/api/tags")
            resp.raise_for_status()
            names = [str(m.get("name", "")) for m in resp.json().get("models", [])]
            target = model_name(settings).split(":")[0].lower()
            ok = any(name.split(":")[0].lower() == target for name in names)
    except Exception:
        ok = False
    _health_cache = (now, ok)
    return ok


def reset_health_cache() -> None:
    """清空健康缓存：测试里启停假服务、或运行时改了 Ollama 地址时用。"""
    global _health_cache
    _health_cache = None
```

- [ ] **Step 4: 在 `tests/harness.py` 末尾追加 `FakeOllama`（文件其余部分不动）**

模块顶部 import 区补：

```python
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
```

末尾追加：

```python
class FakeOllama:
    """假 Ollama：/api/tags 报模型在线，/api/embed 按词表给确定性向量。

    词表向量让「含同一个词的不同句」距离为 0，测试里能断言向量路真的命中。
    """

    VOCAB = ("极限", "导数", "泰勒", "洛必达", "积分", "函数", "向量", "矩阵")

    def __init__(self) -> None:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/tags":
                    self._json({"models": [{"name": "qwen3-embedding:0.6b"}]})
                else:
                    self.send_error(404)

            def do_POST(self) -> None:  # noqa: N802
                if self.path != "/api/embed":
                    self.send_error(404)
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

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def vector(self, text: str) -> list[float]:
        return [1.0 if word in (text or "") else 0.0 for word in self.VOCAB]

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
```

- [ ] **Step 5: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_06_embed_health.py`
Expected: 全 PASS，末行 `全部通过：T6 嵌入健康检查`

- [ ] **Step 6: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
git add app/embed.py tests/harness.py tests/m1_06_embed_health.py
git commit -m "M1-T6: 嵌入健康检查尊重 enabled + 假 Ollama 测试装置"
```

---

### Task 7: 全量索引 + 进度 + API + 材料页入口

**Files:**
- Create: `app/services/indexer.py`
- Modify: `app/main.py`（两个 `/api/embed/reindex` 端点；materials 页面传进度）
- Modify: `templates/materials.html`（嵌入索引入口与进度）
- Modify: `static/app.js`（`reindexEmbed`）
- Modify: `README.md`（嵌入安装与索引说明）
- Test: `tests/m1_07_reindex.py`

**Interfaces:**
- Consumes: `cards.card_embedding_text(card: dict) -> str`；`embed.available/embed_texts/store_vector`；`db.vec_available() -> bool`；`store.get_config/set_config`；`db.utcnow()`；`BackgroundTasks`；Task 1 的 `observe`（不需要）。
- Produces:
  - `indexer.REINDEX_KEY = "embed_reindex"`
  - `indexer.get_progress(conn) -> dict`（默认 `{"status": "idle"}`）
  - `indexer.set_progress(conn, payload: dict) -> None`
  - `indexer.reindex_all(conn, settings, subject_id: int | None = None, batch_size: int = 16) -> dict`，返回与写入 `app_config` 的进度结构一致：`{status: queued|running|done|error, done:int, failed:int, total:int, error?:str, started_at?, finished_at?}`
  - `indexer.index_message(conn, settings, message: dict) -> bool`（Task 8 用；本任务可以先写好）
  - `POST /api/embed/reindex?subject_id=N -> {"ok": True, "started": True}`
  - `GET /api/embed/reindex -> 进度 dict`

- [ ] **Step 1: 写失败测试 `tests/m1_07_reindex.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T7：全量索引 + 进度 + API + 材料页入口。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

fake = harness.FakeOllama()
settings = harness.temp_settings(
    embed={
        "enabled": True,
        "base_url": fake.base_url,
        "model": "qwen3-embedding:0.6b",
        "timeout": 10,
    }
)
client = harness.client(settings)

from app import db, embed, store

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
node_id = store.insert_node(conn, mid, "洛必达法则", slug="reindex-test", kind="leaf")
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "洛必达卡", "status": "active"})
store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "草稿卡", "status": "draft"})
session_id = store.create_session(conn, mid, title="索引会话")
store.add_message(conn, session_id, "user", "洛必达怎么用")
store.add_message(conn, session_id, "assistant", "")
conn.commit()
conn.close()

print("① 启动全量索引（后台跑完）")
resp = client.post("/api/embed/reindex", params={"subject_id": mid})
harness.check("POST 200", resp.status_code == 200, resp.text[:300])
state = client.get("/api/embed/reindex").json()
harness.check("状态 = done", state.get("status") == "done", str(state))
# 1 张 active 卡 + 1 个节点 + 1 条非空消息 = 3
harness.check("索引 3 条（草稿卡与空消息不计）", state.get("done") == 3, str(state))
harness.check("total = 3", state.get("total") == 3, str(state))

print("② 向量表落盘")
conn = db.connect(settings.db_path)
space = db.one(conn, "SELECT * FROM embedding_space WHERE model = ?", ("qwen3-embedding:0.6b",))
harness.check("embedding_space 有行", space is not None, str(space))
if space:
    count = db.scalar(conn, f'SELECT COUNT(*) FROM "{space["table_name"]}"', (), 0)
    harness.check("向量表 3 条", count == 3, str(count))
hits = embed.search(conn, settings, "洛必达", k=10)
keys = [key for key, _ in hits]
harness.check("检索到 card / node / message 三类", any(k.startswith("card:") for k in keys) and any(k.startswith("node:") for k in keys) and any(k.startswith("message:") for k in keys), str(keys))
conn.close()

print("③ 材料页入口")
html = client.get("/materials", params={"subject": "math"}).text
harness.check("页面上有重建按钮", "重建嵌入索引" in html)
harness.check("页面显示模型名", "qwen3-embedding:0.6b" in html)

print("④ Ollama 掉线：状态置 error，不抛异常")
fake.stop()
embed.reset_health_cache()
resp2 = client.post("/api/embed/reindex", params={"subject_id": mid})
harness.check("掉线时 POST 仍 200", resp2.status_code == 200, resp2.text[:300])
state2 = client.get("/api/embed/reindex").json()
harness.check("状态 = error", state2.get("status") == "error", str(state2))
harness.check("错误信息提到 Ollama", "Ollama" in str(state2.get("error")), str(state2.get("error")))

raise SystemExit(harness.finish("T7 嵌入索引"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_07_reindex.py`
Expected: FAIL —— `404`（端点不存在）/ `ModuleNotFoundError: app.services.indexer`

- [ ] **Step 3: 写 `app/services/indexer.py`**

```python
"""嵌入索引：卡片 / 节点 / 消息 → 向量表。可全量重建、可看进度。

为什么要有进度：首次全量索引在真实库上有上百个节点，逐个 embed 是分钟级；
不能做成一个「点了没反应」的长任务（spec §6.5 风险）。
进度存在 app_config.embed_reindex，UI 轮询 GET /api/embed/reindex。

失败语义：Ollama 掉线/模型没 pull 时**不是抛异常**，而是把状态置 error，
检索继续走关键词路（GC14 的退化路径）。
"""

from __future__ import annotations

import json
from typing import Any

from .. import db, embed, store
from ..config import Settings
from .cards import card_embedding_text

REINDEX_KEY = "embed_reindex"
MAX_MESSAGE_CHARS = 4000


def get_progress(conn) -> dict:
    raw = store.get_config(conn, REINDEX_KEY)
    if not raw:
        return {"status": "idle"}
    try:
        return json.loads(raw)
    except Exception:
        return {"status": "idle"}


def set_progress(conn, payload: dict) -> None:
    store.set_config(conn, REINDEX_KEY, json.dumps(payload, ensure_ascii=False))


def _items(conn, subject_id: int | None) -> list[tuple[str, str]]:
    """待索引的 (item_key, text)。只收 active 卡、active 节点、非空 user/assistant 消息。"""
    items: list[tuple[str, str]] = []
    clause = " AND subject_id = ?" if subject_id is not None else ""
    params = (subject_id,) if subject_id is not None else ()

    for card in store.rows(conn, "SELECT * FROM card WHERE status = 'active'" + clause, params):
        text = card_embedding_text(card).strip()
        if text:
            items.append((f"card:{card['id']}", text))

    for node in store.rows(
        conn,
        "SELECT id, title, COALESCE(summary, '') AS summary FROM node "
        "WHERE status = 'active'" + clause,
        params,
    ):
        text = f"{node['title']} {node['summary']}".strip()
        if text:
            items.append((f"node:{node['id']}", text))

    if subject_id is None:
        messages = store.rows(
            conn,
            "SELECT id, content FROM message WHERE role IN ('user', 'assistant') "
            "AND TRIM(COALESCE(content, '')) <> ''",
        )
    else:
        messages = store.rows(
            conn,
            "SELECT m.id, m.content FROM message m JOIN session s ON s.id = m.session_id "
            "WHERE m.role IN ('user', 'assistant') "
            "AND TRIM(COALESCE(m.content, '')) <> '' AND s.subject_id = ?",
            (subject_id,),
        )
    for message in messages:
        content = (message.get("content") or "").strip()[:MAX_MESSAGE_CHARS]
        if content:
            items.append((f"message:{message['id']}", content))
    return items


def index_message(conn, settings: Settings, message: dict) -> bool:
    """聊天落库后的增量索引（M1-T8 调用）。失败不影响聊天。"""
    try:
        content = (message.get("content") or "").strip()[:MAX_MESSAGE_CHARS]
        if not content:
            return False
        return embed.index_item(conn, settings, f"message:{message['id']}", content)
    except Exception:
        return False


def reindex_all(
    conn, settings: Settings, subject_id: int | None = None, batch_size: int = 16
) -> dict:
    if not embed.available(settings):
        payload = {
            "status": "error",
            "error": "Ollama 不可用：先安装并运行 Ollama，再 ollama pull 配置里的嵌入模型",
            "finished_at": db.utcnow(),
        }
        set_progress(conn, payload)
        return payload
    if not db.vec_available():
        payload = {
            "status": "error",
            "error": "sqlite-vec 扩展不可用，无法写向量表",
            "finished_at": db.utcnow(),
        }
        set_progress(conn, payload)
        return payload

    items = _items(conn, subject_id)
    total = len(items)
    started_at = db.utcnow()
    done = 0
    failed = 0
    set_progress(
        conn,
        {"status": "running", "done": 0, "failed": 0, "total": total, "started_at": started_at},
    )
    for start in range(0, total, max(1, batch_size)):
        batch = items[start : start + batch_size]
        vectors = embed.embed_texts(settings, [text for _key, text in batch])
        if vectors is None:
            payload = {
                "status": "error",
                "error": "嵌入调用失败（Ollama 掉线或模型未 pull）",
                "done": done,
                "failed": failed,
                "total": total,
                "started_at": started_at,
                "finished_at": db.utcnow(),
            }
            set_progress(conn, payload)
            return payload
        for (key, _text), vector in zip(batch, vectors):
            if embed.store_vector(conn, settings, key, vector):
                done += 1
            else:
                failed += 1
        set_progress(
            conn,
            {
                "status": "running",
                "done": done,
                "failed": failed,
                "total": total,
                "started_at": started_at,
            },
        )

    payload = {
        "status": "done",
        "done": done,
        "failed": failed,
        "total": total,
        "started_at": started_at,
        "finished_at": db.utcnow(),
    }
    set_progress(conn, payload)
    return payload
```

- [ ] **Step 4: 改 `app/main.py`**

4a. 导入区加：

```python
from .services import indexer as indexer_svc
```

4b. `materials_page` 的 `page_ctx(...)` 调用里加参数：

```python
                materials=store.list_materials(conn, int(subj["id"])),
                embed_progress=indexer_svc.get_progress(conn),
```

4c. 在 `api_upload` 之后（或任意 API 区）加两个端点：

```python
    @app.post("/api/embed/reindex")
    def api_embed_reindex(
        background: BackgroundTasks,
        subject_id: int | None = None,
        conn=Depends(get_conn),
    ):
        indexer_svc.set_progress(conn, {"status": "queued", "done": 0, "total": None})

        def _run() -> None:
            bg_conn = db.connect(settings.db_path)
            try:
                indexer_svc.reindex_all(bg_conn, settings, subject_id)
            except Exception as exc:  # noqa: BLE001 —— 后台任务不能把异常吞成静默失败
                indexer_svc.set_progress(
                    bg_conn,
                    {
                        "status": "error",
                        "error": str(exc)[:500],
                        "finished_at": db.utcnow(),
                    },
                )
            finally:
                bg_conn.close()

        background.add_task(_run)
        return {"ok": True, "started": True}

    @app.get("/api/embed/reindex")
    def api_embed_reindex_status(conn=Depends(get_conn)):
        return indexer_svc.get_progress(conn)
```

- [ ] **Step 5: 改 `templates/materials.html`**

在右栏「换成粗骨架」之前插入：

```html
    <h3>嵌入索引</h3>
    <p class="muted small" id="embed-status">
      {% if embed_status.available %}
        模型在线：{{ embed_status.model }}
        {% if embed_progress.status == 'running' %} · 正在重建 {{ embed_progress.done }}/{{ embed_progress.total }}{% endif %}
        {% if embed_progress.status == 'done' %} · 上次建完 {{ embed_progress.done }} 条{% endif %}
        {% if embed_progress.status == 'error' %} · 上次失败：{{ embed_progress.error }}{% endif %}
      {% else %}
        Ollama 未就绪。先安装 Ollama 并执行 <code>ollama pull {{ embed_status.model }}</code>，检索会自动升级为双路。
      {% endif %}
    </p>
    <button class="btn btn-small" onclick="reindexEmbed({{ subject.id }})"
            {{ 'disabled' if not embed_status.available else '' }}>重建嵌入索引</button>
    <div class="hint" id="embed-hint"></div>
```

- [ ] **Step 6: 在 `static/app.js` 加 `reindexEmbed`**

放在 `uploadMaterial` 之后：

```js
// ── 嵌入索引：点了之后轮询进度，别做成没反馈的长任务 ─────
async function reindexEmbed(subjectId) {
  const hint = document.getElementById('embed-hint');
  try {
    await postJSON('/api/embed/reindex?subject_id=' + subjectId, {});
    if (hint) hint.textContent = '已开始建索引，进度自动刷新…';
    const timer = setInterval(async () => {
      try {
        const data = await (await fetch('/api/embed/reindex')).json();
        if (hint) {
          hint.textContent = '建索引：' + data.status +
            (data.total ? ' ' + (data.done || 0) + '/' + data.total : '');
        }
        if (data.status === 'done' || data.status === 'error') {
          clearInterval(timer);
          if (data.status === 'done') setTimeout(() => window.location.reload(), 800);
        }
      } catch (err) { /* 继续等 */ }
    }, 1500);
  } catch (err) {
    alert('启动失败：' + err.message);
  }
}
```

- [ ] **Step 7: 改 `README.md`**

在「材料：文本和图片是等价的输入」之前插入（注意：下面是 README 的正文片段，命令用四空格缩进，别在计划里再套三反引号围栏）：

````markdown
## 嵌入（可选；装好后检索升级为双路）

本机装 [Ollama](https://ollama.com/) 后拉模型（命令行执行）：

    ollama pull qwen3-embedding:0.6b

`/api/health` 的 `embed.available` 变 true，检索自动从「只有关键词」升级为
「关键词 + 向量」双路 RRF（`sqlite-vec` + `fts5(trigram)`，同一个 `.db`）。
装不上也不影响使用：整条向量路自动退化，只走关键词，不报错。

装好后在「材料」页点一次「重建嵌入索引」（或 `POST /api/embed/reindex`），
进度在同一个地方轮询显示。之后新消息、新确认的卡、新建的树会自动增量索引。
````

- [ ] **Step 8: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_07_reindex.py`
Expected: 全 PASS，末行 `全部通过：T7 嵌入索引`

- [ ] **Step 9: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
git add app/services/indexer.py app/main.py templates/materials.html static/app.js README.md tests/m1_07_reindex.py
git commit -m "M1-T7: 全量嵌入索引 + 进度 + 材料页入口"
```

---

### Task 8: 消息增量索引

**Files:**
- Modify: `app/services/chat.py`（`send_turn` 与 `stream_turn` 落库后增量索引）
- Test: `tests/m1_08_message_index.py`

**Interfaces:**
- Consumes: Task 7 的 `indexer.index_message(conn, settings, message: dict) -> bool`；`store.add_message` 的返回值（dict，含 `id/content`）；`cards.confirm_card` 已有 `embed.index_item`（不改）。
- Produces: `send_turn` / `stream_turn` 落库的 user / assistant 消息在 embed 可用时进入向量表，键 `message:<id>`。

- [ ] **Step 1: 写失败测试 `tests/m1_08_message_index.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T8：聊天消息增量索引（send + stream 两条路径）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

fake = harness.FakeOllama()
settings = harness.temp_settings(
    embed={
        "enabled": True,
        "base_url": fake.base_url,
        "model": "qwen3-embedding:0.6b",
        "timeout": 10,
    }
)
client = harness.client(settings)

from app import db, embed, store

math = None
conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
session_id = store.create_session(conn, mid, title="增量索引")
conn.commit()
conn.close()

print("① send_turn：一问一答都进向量表")
resp = client.post(
    f"/api/chat/{session_id}/turn",
    json={"text": "洛必达法则怎么用？", "extract": False},
)
harness.check("POST turn 200", resp.status_code == 200, resp.text[:300])

conn = db.connect(settings.db_path)
messages = store.list_messages(conn, session_id)
harness.check("落库两条消息", len(messages) == 2, str(len(messages)))
ids = [int(m["id"]) for m in messages]
keys = [key for key, _ in embed.search(conn, settings, "洛必达", k=20)]
harness.check("user 消息已索引", f"message:{ids[0]}" in keys, str(keys))
harness.check("assistant 消息已索引", f"message:{ids[1]}" in keys, str(keys))

print("② stream_turn：流式路径也索引")
resp2 = client.post(
    f"/api/chat/{session_id}/stream",
    json={"text": "导数与极限的关系？", "image_paths": []},
)
harness.check("POST stream 200", resp2.status_code == 200, resp2.text[:300])
messages2 = store.list_messages(conn, session_id)
harness.check("会话共 4 条消息", len(messages2) == 4, str(len(messages2)))
last_two = [int(m["id"]) for m in messages2[-2:]]
keys2 = [key for key, _ in embed.search(conn, settings, "导数", k=20)]
harness.check("流式 user 已索引", f"message:{last_two[0]}" in keys2, str(keys2))
harness.check("流式 assistant 已索引", f"message:{last_two[1]}" in keys2, str(keys2))

print("③ 确认卡仍走原来的索引入口")
card_id = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "洛必达确认卡", "status": "draft"}
)
conn.commit()
confirm = client.post(f"/api/cards/{card_id}/confirm")
harness.check("confirm 200", confirm.status_code == 200, confirm.text[:300])
keys3 = [key for key, _ in embed.search(conn, settings, "洛必达", k=20)]
harness.check("确认后的卡可被向量检索", f"card:{card_id}" in keys3, str(keys3))
conn.close()
fake.stop()

raise SystemExit(harness.finish("T8 消息增量索引"))
```

- [ ] **Step 2: 跑它，确认失败**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_08_message_index.py`
Expected: FAIL —— `user 消息已索引` / `流式 user 已索引` 红（聊天路径尚未索引）

- [ ] **Step 3: 改 `app/services/chat.py`**

3a. 顶部加导入：

```python
from . import indexer
```

3b. `send_turn` 中把用户消息落库改为（保留原有参数）：

```python
    user_message = store.add_message(
        conn,
        session_id,
        "user",
        text,
        parts=parts or None,
    )
    indexer.index_message(conn, settings, user_message)
```

3c. `send_turn` 末尾在 `assistant = store.add_message(...)` 之后加：

```python
    indexer.index_message(conn, settings, assistant)
```

3d. `stream_turn` 中把用户消息落库改为：

```python
    user_message = store.add_message(conn, session_id, "user", text, parts=stored_parts or None)
    indexer.index_message(conn, settings, user_message)
```

3e. `stream_turn` 末尾在 `message = store.add_message(...)` 之后、`yield {...done...}` 之前加：

```python
    indexer.index_message(conn, settings, message)
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `cd D:/github/free_workspace/learning-starmap && .venv/Scripts/python.exe tests/m1_08_message_index.py`
Expected: 全 PASS，末行 `全部通过：T8 消息增量索引`

- [ ] **Step 5: 回归 + commit**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/smoke_slice.py
.venv/Scripts/python.exe tests/m1_01_ui_event.py && \
.venv/Scripts/python.exe tests/m1_02_page_events.py && \
.venv/Scripts/python.exe tests/m1_03_message_search.py && \
.venv/Scripts/python.exe tests/m1_04_search_e2e.py && \
.venv/Scripts/python.exe tests/m1_05_chat_jump.py && \
.venv/Scripts/python.exe tests/m1_06_embed_health.py && \
.venv/Scripts/python.exe tests/m1_07_reindex.py
git add app/services/chat.py tests/m1_08_message_index.py
git commit -m "M1-T8: 聊天消息增量索引"
```

---

## 本计划的自审记录（写完即查）

**1. Spec 覆盖对照**

| Spec 节 | 要求 | 本计划任务 |
|---|---|---|
| §6.2 M1-1 | `search_all` 扩 messages；点进 `/chat?...&msg=` 定位高亮 | T3、T4、T5 |
| §6.2 M1-2 | 嵌入启用；`/api/health` 显示 available；双路 RRF；拆掉 Ollama 退化不报错 | T6、T7、T8 |
| §6.2 M1-3 | 新表记回看事件，使三个数可查 | T1、T2 |
| §6.3 工程证据 1 | 搜真实旧词命中三类 → 跳回那一轮并高亮 | T3/T4/T5（冒烟阶段用真实库复核） |
| §6.3 工程证据 2 | available 时双路融合；停 Ollama 仍可用不抛异常 | T6（假 Ollama 启停）、T7（掉线置 error） |
| §6.3 工程证据 5 | 一条 SQL 算确认率并在页面可见 | T1（SQL）、T2（侧栏） |
| §6.4 D2 | 埋点走独立轻表，不塞 evidence | T1（表结构 + 注释） |
| §6.4 D3 / §13 O7 | 消息检索先量再定，用 LIKE + 会话/学科范围 | T3（2000 条基准）、T4（服务） |
| §6.4 D4 | 跳转锚点用 `message.id` | T5 |
| §5.4 H1 | 检索拿不到会话原文 | T3、T4 |
| §5.4 H2 | 没有事件记录 | T1、T2 |
| §5.4 H4 | 嵌入未启用 | T6、T7、T8 |
| M1-4 / M1-5 / M1-6 | 空白页 / 树粒度 / 选区图片 | **第二轮计划**（本计划明确不做） |

**2. 占位符扫描：** 全文无 TBD / TODO / 「加适当错误处理」/ 悬空函数名；每个接口都有唯一出处。

**3. 类型与签名一致性：** `observe.record/summary`、`store.like_search_messages`、`textutil.make_snippet`、`search.search_messages/search_all`、`embed.reset_health_cache`、`indexer.get_progress/set_progress/reindex_all/index_message` 在「Produces」与使用它们的任务里拼写一致；`summary` 的键在 T1 定义、T2 模板使用，逐字相同。

**4. Review Focus 落点：** 五类输入各自在 T3 / T3 / T6+T7 / T4 / T7 有断言；无遗漏。

**5. 比例：** 计划篇幅约为 spec §6 的若干倍，但每一段代码都是要被照抄的实现或断言，没有「只描述不决定」的步骤。

---

## 执行后的收尾（controller 负责，不在任务列表里）

- 阶段③：`review-package <plan> 315ef12 <HEAD>` → opus 全分支 review（含 ledger 延迟清单 triage）。
- 阶段④：真实进程 + 真实数据（复制 `data/starmap.db` 到临时数据目录，端口另选）：用真实旧词「洛必达」搜出三类命中 → 打开消息链接确认 `STARMAP_FOCUS_MSG` 与高亮变量 → `/api/health` 确认 `embed.available=false` 时检索仍可用 → 聊天页看到「确认率 13%（2/15）」。真实浏览器点击/高亮由人眼确认一次。
- 阶段⑤：finishing-a-development-branch（合并/推送前向用户确认）。
- 阶段⑥：更新 `learning-starmap-project.md` 的开工钩子：下一轮 = M1-4/5/6 + 工程证据 3/4 + M1 全量冒烟；先读本 plan 的 ledger 与 spec §6。
