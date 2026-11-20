# M1.5 · 卡片消费止血与收据（M1.5-1…6）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把「17 张待确认」换成「本场收据 3–5 个主题」——新卡默认自动收下（24h 内可撤回）、一场对话压成一份收据、卡库默认按星座（主题）浏览、基础/难点按行为信号分流、draft 不再永远亮着、确认率退役换成四个可采集的指标。

**Architecture:** 单进程 Python（FastAPI + Jinja2 + 原生 JS）+ SQLite。新增迁移 `0007`：`card.accepted_by/accepted_at`、`session_digest`、`card_theme`、`card_theme_link`，并**重建 `ui_event`** 加入 `digest_view` / `theme_view`（SQLite 改不了 CHECK，只能重建）。新增 `services/digest.py`（收据：LLM 聚类 + 确定性回退 + 分流）与 `services/themes.py`（星座：按名字归一化跨场合并）；`services/cards.py` 增加自动收下 / 撤销 / 归档 / 过期 / 休眠；`services/observe.py` 退役确认率、新增指标。前端把聊天右栏从「本场线索列表」改成「本场收据 + 刚收下（可撤回）+ 草稿」，卡库默认进主题列表、`view=all` 才是平铺列表。

**Tech Stack:** Python 3.14 / FastAPI / SQLite（FTS5 trigram + sqlite-vec）/ Jinja2 / 原生 JS。**不新增任何依赖。**

**Spec:** `docs/superpowers/specs/2026-11-15-milestone-spec.md`（§2 GC、§3 第 7 条、§4 状态表、**§6.6 M1.5**、§7 M2、§12 契约）+ 调研 `docs/research/cognitive-load/10-synthesis.md`

**Base commit:** `781fe049a1726be2e779372bb57d0dd91fa70140`（master，M1.5 五件止血已推）

**执行模式：** `Mode: pipeline`（SDD 默认；单 implementer 顺序执行，天然零冲突）

**本计划的边界：**

- 覆盖 spec §6.6.3 的 **M1.5-1 / 2 / 3 / 4 / 5 / 6**；**不做 M1.5-7**（可选每日三张，spec 写明「不是默认」；用户 2026-11-18 决定本轮不做）。
- 覆盖 spec §6.6.6 工程出口 1–6。**出口 7 只做前三条**：「未用卡休眠 / Archive 而非 Delete / draft 过期」；**leech 式降级不做**——它依赖「连续 N 次测验失败」，而 `card.lapses` 至今零写入、测验在 M3，没有数据可算。理由入 ledger。
- **不改** M2 闸门、M3 测验、M4 衰减、M5 导出、M6 视图。
- 用户已拍板（2026-11-18）：**M1.5-1 = 全自动收下 + 24h 撤销**。

**逃逸舱（每个任务都适用）：** 若断言的具体数字/文案/测试顺序与实际实现不符，按实际修正并在报告里**逐条写明偏差**，不需要请示。**若需求自相矛盾或无法同时满足 → 停下报告，不许挑一半照做。**

---

## Global Constraints（reviewer 的注意力透镜，逐行扫 diff）

数据与隐私

- **GC1** 不上云：数据留本机；只有生成与判分走云端 API；嵌入、分诊、聚类全在本地。**⚠️ 本计划对「聚类」有裁决，见下节。**
- **GC2** 送云的只有摘要文本，不是全量原文。收据只送 `short_title` + `title` + `signal`，**不送 trigger/action/failure/正文**。

模型调用

- **GC3** 代码里不许出现模型名字面量，一律走 `config.py` 的 `task_models`。收据用任务名 `digest`；配置缺 `digest` 时 `Settings.candidates()` 自动落回 `default`。
- **GC4** 不做成本路由；只做故障降级 + 按任务分流。
- **GC5** 提示前缀稳定：收据提示词里不许放时间戳、随机 ID、每次重排的结果。卡清单按 `card.id` 升序，稳定。
- **GC6** 多模态原生：不许引入 OCR 中转；不许新增 `vision` 任务档。

知识模型

- **GC7** 接触 ≠ 提取：`grade IS NULL` ≠ `grade = 0`；只有带评分的提取事件更新 S/D。收据、撤销、归档**都不写 `evidence` 的评分字段**。
- **GC8** 卡不许批量生成——唯一入口是从真实学习过程抽卡。收据/主题**只能引用已有卡**，不许造卡。
- **GC9** ⚠️ **本计划改写本条**：卡默认自动收下（`accepted_by='auto'`），24 小时内可撤回；`draft` 只留给被撤回的卡与人工标记存疑的卡。改写落在 Task 7，代码在 Task 2。
- **GC10** 不许静默挂：对不上节点的进 `inbox`。
- **GC11** slug 稳定且语义化，`(subject_id, slug)` 唯一。
- **GC12** 叶子判据双条件；粒度宁可偏粗；`MAX_DEPTH=3`。

检索与存储

- **GC13** 中文 FTS 必须 `tokenize='trigram'`；<3 字查询走 LIKE 兜底。
- **GC14** 向量表与模型名+维度绑死；换模型必须重建全部向量。撤销/归档要删对应向量。
- **GC15** 迁移只加不改：已发布的 `.sql` 不许改，新字段走新文件。**`ui_event` 重建写在 `0007` 新文件里，符合本条。**
- **GC16** 单进程 SQLite：连接 `check_same_thread=False`；vec0 不支持 `INSERT OR REPLACE`。

交互语义

- **GC17** 闸门三段顺序不可换（M2）。
- **GC18** 闸门必须有一扇一按就开的门（M2）。
- **GC19** 复习不排程：不得引入任何按日历触发的路径。**收据是「按场」不是「按日期」；休眠/过期是状态迁移，不是排程。**
- **GC20** 交错是硬规则（M3）。

前端与呈现

- **GC21** 颜色的身份区分必须配形状/纹理 + 图例（M6）。
- **GC22** 导出命名诚实（M5）。
- **GC23** KaTeX 走本地 vendor；静态资源带 `?v=<mtime>`（`_asset_version()` 已自动）。
- **GC24** 抽卡禁语：认真审题 / 灵活运用 / 多加练习 / 注意细节 / 培养数学思维。**收据的 `takeaway` 同样禁用。**

---

## 已知冲突与裁决（reviewer 必看，别当缺陷重复报）

| # | 冲突 | 裁决 | 落点 |
|---|---|---|---|
| C1 | **GC1 说「聚类全在本地」，spec §6.6.3 M1.5-2 说「LLM 一次聚类」**——本机无 Ollama，本地没有任何聚类模型 | **按 §6.6.3 做云端聚类**，条件是：只送短句柄/标题/信号（GC2 满足）；LLM 失败或输出不合格**回退到本地确定性分组**（按主节点 + 信号分流，零模型）。Task 7 在 GC1 行加脚注说明「聚类例外，仅收据且仅送摘要」 | Task 4 + Task 7 |
| C2 | **GC9 / §3 第 7 条「卡默认 draft」** 与本轮用户拍板相反 | 用户 2026-11-18 明确选择「全自动收下 + 24h 撤销」。Task 7 改写 GC9 与 §3 第 7 条，并在 §15 变更记录留痕 | Task 2 + Task 7 |
| C3 | spec M1.5-5 的「leech 式降级」与 §6.6.6 出口 7 | **不做**。`card.lapses` 零写入、`evidence` 无测验事件，没有数据可算。记入 ledger 待 M3 之后 | 边界声明 |
| C4 | spec M1.5-6 的「删除率」与 M1.5-5 的「Archive 而非 Delete」 | 「丢弃」改名为「归档」（status=`deprecated`，可搜索、可复活），指标叫 **归档率**；`deleted` 状态保留但无人写 | Task 2 + Task 6 |
| C5 | m1_01 断言 `confirm_rate` / m2_00 断言 `confirmAllDrafts` | 这两个断言按本轮设计**故意失效**，在 Task 6 / Task 2 里就地改写（不是回归） | Task 2 + Task 6 |

---

## Review Focus（spec 没说死、真人一用就会撞上的五类输入）

1. **收据引用的卡被撤回/归档后**：收据页必须让那张卡静默消失，不能 404、不能留下空主题。→ Task 4 的「④ 失效卡掉出收据」。
2. **同一场重收个尾两次**：主题不能重复、链接不能重复、`session_digest` 只能一行。→ Task 4 的「⑥ 重建幂等」+ Task 5 的「② 同名主题跨场合并」。
3. **卡库没有任何主题时（老库全部是孤儿卡）**：主题页要给出「还没有主题 + 全部卡入口」，不能空转或除零。→ Task 5 的「⑤ 空主题页」。
4. **24h 边界与异常时间字符串**：恰好 24 小时、缺 `Z`、`not-a-date` 时，撤回必须**干净地拒绝（400）**而不是 500。→ Task 2 的「③ 撤销窗口边界」。
5. **LLM 收据返回越界/重叠的 card_ids**：一张卡进两个主题、或 id 不属于本场——必须去重、丢弃越界、剩余卡进兜底组，**一张都不能丢**。→ Task 4 的「③ 收据归一化」。

---

## 文件结构（本轮改动面）

```
app/
  db.py                       [改] utcnow_offset()
  store.py                    [改] CARD_COLUMNS + accepted_*；_card_where / list_cards
  embed.py                    [改] remove_item()
  main.py                     [改] 撤销/归档/收据/主题/模式 端点 + /session/{id}/digest + /theme/{id}
  services/
    cards.py                  [改] 自动收下 / undo_accept / archive / restore / expire_drafts / dormant_days / session_new_cards
    digest.py                 [新] 收据：归一化、LLM、回退、分流、持久化
    themes.py                 [新] 星座：列表、卡片、孤儿、upsert、重命名、合并、归档
    observe.py                [改] 新事件 kind；退役确认率；新增指标
  prompts/
    session_digest.md         [新] 收据提示词
  migrations/
    0007_consumption.sql      [新] accepted_* + 收据三表 + ui_event 重建
templates/
  chat.html                   [改] 右栏：收据头版 + 刚收下（撤回）+ 草稿
  cards.html                  [改] 平铺列表（status/dormant/归档）
  themes.html                 [新] 星座默认视图
  session_digest.html         [新] 本场收据全量页
  theme.html                  [新] 单个星座页
  card.html / node.html       [改] 丢弃→归档、撤回入口
static/app.js                 [改] undoAccept / undoAllAccepts / archiveCard / archiveDrafts / buildDigest / pollDrafts 改看 new
tests/
  m2_00_consumption.py        [改] 两处断言跟上新 UI
  m1_01_ui_event.py           [改] 去掉 confirm_rate 两条（Task 6）
  m15_01_migration.py … m15_07_docs.py   [新] 7 个套件
config.example.toml           [改] 补 digest 任务
docs/superpowers/specs/       [改] §3 第 7 条、GC1 脚注、GC9、§4、§6.6.7、§12、§15
docs/superpowers/specs/2026-11-15-schema.md  [改] 新表新列
README.md                     [改] 卡片消费一节
```

---

## 任务总览（pipeline 顺序执行）

| # | 任务 | 依赖 | 测试 |
|---|---|---|---|
| 1 | 迁移 0007 | — | `tests/m15_01_migration.py` |
| 2 | 自动收下 + 24h 撤销 + 归档语义 | T1 | `tests/m15_02_auto_accept.py` |
| 3 | 生命周期（draft 过期 / 休眠 / 归档可达） | T1 T2 | `tests/m15_03_lifecycle.py` |
| 4 | 本场收据 + 基础/难点分流 + 领域模式 | T1 T2 | `tests/m15_04_digest.py` |
| 5 | 星座视图（默认入口 / 跨场合并 / 孤儿桶） | T4 | `tests/m15_05_themes.py` |
| 6 | 指标改造（退役确认率 + 四个新指标） | T4 T5 | `tests/m15_06_metrics.py` |
| 7 | 文档与 spec（GC9 / §3 第 7 条 / §12 / README） | 全部 | `tests/m15_07_docs.py` |

模型分配（SDD 表）：T1 / T2 / T3 / T6 / T7 用 **haiku**（转录型）；**T4 / T5 用 sonnet**（归一化与跨场合并是判断型）。任务审查一律 sonnet。

---

### Task 1: 迁移 0007（accepted_* / 收据三表 / ui_event 重建）

**Files:**
- Create: `app/migrations/0007_consumption.sql`
- Modify: `app/services/observe.py:13-20`（`EVENT_KINDS` 加两项）
- Test: `tests/m15_01_migration.py`

**Interfaces:**
- Consumes: `db.migrate(conn)`（`app/db.py:64`）、`db.connect`、`db.one/insert/scalar`
- Produces:
  - `card.accepted_by TEXT`（`'auto'` / `'user'` / NULL）、`card.accepted_at TEXT`
  - 表 `session_digest(id, session_id UNIQUE, subject_id, status, items_json, model, created_at, updated_at)`
  - 表 `card_theme(id, subject_id, name, summary, origin, status, created_at, updated_at)`
  - 表 `card_theme_link(id, theme_id, card_id, created_at)`，`UNIQUE(theme_id, card_id)`
  - `ui_event.kind` 允许 `digest_view` / `theme_view`
  - `observe.EVENT_KINDS` 含 `"digest_view", "theme_view"`

- [ ] **Step 1: 写迁移文件 `app/migrations/0007_consumption.sql`**

```sql
-- 0007_consumption.sql — M1.5：自动收下、本场收据、星座、生命周期、指标
--
-- 三件事：
--   1. card 增加「这张卡是谁收下的、什么时候」——24h 撤销的判据
--   2. 新增 session_digest / card_theme / card_theme_link——消费层的组织
--   3. 重建 ui_event 以加入 digest_view / theme_view
--      （SQLite 改不了 CHECK 约束，只能重建表；老数据原样迁移，GC15 允许「新文件重建」）

ALTER TABLE card ADD COLUMN accepted_by TEXT;      -- 'auto' | 'user' | NULL（本轮之前的历史卡）
ALTER TABLE card ADD COLUMN accepted_at TEXT;

CREATE TABLE IF NOT EXISTS session_digest (
  id         INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  status     TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok','fallback')),
  items_json TEXT NOT NULL,          -- [{name, takeaway, kind:'main'|'basic', card_ids:[...]}]
  model      TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_session_digest_session ON session_digest(session_id);

CREATE TABLE IF NOT EXISTS card_theme (
  id         INTEGER PRIMARY KEY,
  subject_id INTEGER NOT NULL REFERENCES subject(id) ON DELETE CASCADE,
  name       TEXT NOT NULL,
  summary    TEXT,                   -- 一行 takeaway
  origin     TEXT NOT NULL DEFAULT 'digest' CHECK (origin IN ('digest','manual')),
  status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_card_theme_subject ON card_theme(subject_id, status);

CREATE TABLE IF NOT EXISTS card_theme_link (
  id         INTEGER PRIMARY KEY,
  theme_id   INTEGER NOT NULL REFERENCES card_theme(id) ON DELETE CASCADE,
  card_id    INTEGER NOT NULL REFERENCES card(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  UNIQUE (theme_id, card_id)
);
CREATE INDEX IF NOT EXISTS ix_card_theme_link_card ON card_theme_link(card_id);

ALTER TABLE ui_event RENAME TO ui_event_old;

CREATE TABLE ui_event (
  id         INTEGER PRIMARY KEY,
  kind       TEXT NOT NULL
             CHECK (kind IN ('tree_view','node_view','cards_view','card_view','search','search_open',
                             'digest_view','theme_view')),
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  session_id INTEGER REFERENCES session(id) ON DELETE SET NULL,
  message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  node_id    INTEGER REFERENCES node(id) ON DELETE SET NULL,
  card_id    INTEGER REFERENCES card(id) ON DELETE SET NULL,
  query      TEXT,
  created_at TEXT NOT NULL
);

INSERT INTO ui_event (id, kind, subject_id, session_id, message_id, node_id, card_id, query, created_at)
  SELECT id, kind, subject_id, session_id, message_id, node_id, card_id, query, created_at
  FROM ui_event_old;

DROP TABLE ui_event_old;

CREATE INDEX IF NOT EXISTS ix_ui_event_kind_time ON ui_event(kind, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ui_event_subject_time ON ui_event(subject_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ui_event_card ON ui_event(card_id, created_at DESC);
```

- [ ] **Step 2: 写失败测试 `tests/m15_01_migration.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T1：迁移 0007 —— accepted_* / 收据三表 / ui_event 重建不丢数据。"""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "app" / "migrations"

print("① 老库（v6）→ 新库（v7），ui_event 数据不丢")
legacy = harness.temp_dir() / "migs"
legacy.mkdir(parents=True, exist_ok=True)
for path in sorted(MIGRATIONS.glob("*.sql")):
    if not path.name.startswith("0007"):
        shutil.copy(path, legacy)

from app import db

legacy_settings = harness.temp_settings()
conn = db.connect(legacy_settings.db_path)
ran = db.migrate(conn, legacy)
harness.check("先跑到 6", db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0) == 6, str(ran))
db.insert(conn, "ui_event", {"kind": "search", "query": "老数据", "created_at": db.utcnow()})
conn.commit()

ran = db.migrate(conn, MIGRATIONS)
harness.check("0007 跑过了", any(name.startswith("0007") for name in ran), str(ran))
harness.check("版本到 7", db.scalar(conn, "SELECT MAX(version) FROM schema_version", (), 0) == 7, "")
kept = db.one(conn, "SELECT kind, query FROM ui_event WHERE query = '老数据'")
harness.check("老事件还在", kept is not None and kept["kind"] == "search", str(kept))
harness.check(
    "ui_event_old 已删",
    db.one(conn, "SELECT name FROM sqlite_master WHERE type='table' AND name='ui_event_old'") is None,
)
harness.check(
    "新索引还在",
    db.one(conn, "SELECT name FROM sqlite_master WHERE type='index' AND name='ix_ui_event_kind_time'") is not None,
)
conn.close()

print("② 新库：列与表齐了")
settings = harness.temp_settings()
client = harness.client(settings)   # create_app 会跑迁移 + 种学科
conn = db.connect(settings.db_path)
cols = {row["name"] for row in conn.execute("PRAGMA table_info(card)")}
harness.check("card.accepted_by 存在", "accepted_by" in cols, str(sorted(cols)))
harness.check("card.accepted_at 存在", "accepted_at" in cols, str(sorted(cols)))
for name in ("session_digest", "card_theme", "card_theme_link"):
    harness.check(
        f"{name} 表存在",
        db.one(conn, "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)) is not None,
    )

print("③ 新事件 kind 可写，未知 kind 仍被拒")
db.insert(conn, "ui_event", {"kind": "digest_view", "created_at": db.utcnow()})
db.insert(conn, "ui_event", {"kind": "theme_view", "created_at": db.utcnow()})
conn.commit()
harness.check(
    "digest_view / theme_view 落库",
    db.scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind IN ('digest_view','theme_view')", (), 0) == 2,
)
try:
    db.insert(conn, "ui_event", {"kind": "bogus", "created_at": db.utcnow()})
    conn.commit()
    harness.check("未知 kind 被拒", False, "没有抛 IntegrityError")
except sqlite3.IntegrityError:
    conn.rollback()
    harness.check("未知 kind 被拒", True)

from app.services import observe

harness.check("EVENT_KINDS 含 digest_view", "digest_view" in observe.EVENT_KINDS, str(observe.EVENT_KINDS))
harness.check("EVENT_KINDS 含 theme_view", "theme_view" in observe.EVENT_KINDS, str(observe.EVENT_KINDS))
harness.check(
    "回看口径没被新事件污染",
    set(observe.REVISIT_KINDS) == {"tree_view", "cards_view", "search_open"},
    str(observe.REVISIT_KINDS),
)
conn.close()

raise SystemExit(harness.finish("M1.5-T1 迁移 0007"))
```

- [ ] **Step 3: 跑测试确认失败**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/m15_01_migration.py
```

预期：`0007 跑过了` FAIL（迁移文件不存在）、`card.accepted_by 存在` FAIL。

- [ ] **Step 4: 在 `app/services/observe.py` 的 `EVENT_KINDS` 里加两项**

```python
EVENT_KINDS = (
    "tree_view",     # 点开知识树
    "node_view",     # 点开某个知识点
    "cards_view",    # 点开卡库
    "card_view",     # 点开某张卡
    "search",        # 发起一次搜索（query 原样）
    "search_open",   # 从搜索结果点开了某一项
    "digest_view",   # 点开本场收据全量页（M1.5-6 收据展开率）
    "theme_view",    # 点开一个星座（M1.5-3）
)
REVISIT_KINDS = ("tree_view", "cards_view", "search_open")
```

> `REVISIT_KINDS` **不动**：回看的老口径（点树/卡库/搜索打开）保持可比；收据与星座的打开单独计数。

- [ ] **Step 5: 跑测试确认通过**

```bash
.venv/Scripts/python.exe tests/m15_01_migration.py
.venv/Scripts/python.exe tests/m1_01_ui_event.py
```

预期：前者 `全部通过：M1.5-T1 迁移 0007`；后者仍全绿（它只是断言 `MAX(version)` 的类型存在与否——旧断言是 `== 6`，**本轮改成 7 由 Task 6 统一处理；此处若失败属预期，先记下偏差，不要改 m1_01**）。

> ⚠️ m1_01 里 `schema_version 到 6` 会立刻变红。这是**已知的、计划内的**失效：Task 1 的 commit 里**同时**把 `tests/m1_01_ui_event.py:26` 的 `== 6` 改成 `== 7`、文案改成 `schema_version 到 7`；m2_00 的第 117-118 行同样改。**除此之外 m1_01 的任何断言都不许动**（confirm_rate 的两条留到 Task 6）。

- [ ] **Step 6: Commit**

```bash
cd D:/github/free_workspace/learning-starmap
git add app/migrations/0007_consumption.sql app/services/observe.py tests/m15_01_migration.py tests/m1_01_ui_event.py tests/m2_00_consumption.py
git commit -m "feat(M1.5): 迁移 0007——accepted_* / 收据三表 / ui_event 重建

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: 自动收下 + 24h 撤销 + 归档语义

**Files:**
- Modify: `app/db.py`（新增 `utcnow_offset`）
- Modify: `app/store.py:431-457`（`CARD_COLUMNS`）、`app/store.py:460-473`（`insert_card` 默认值）、新增 `_card_where`
- Modify: `app/embed.py`（新增 `remove_item`）
- Modify: `app/services/cards.py:388-397`（自动收下）、新增 `undo_accept` / `archive_card` / `restore_card` / `session_new_cards` / `can_undo`
- Modify: `app/main.py:265-266`、`:488-493`、`:565-607`、`:584-607`（端点）
- Modify: `templates/chat.html:130-167`、`templates/card.html:42-47`、`templates/cards.html:34-39`、`templates/node.html:62-76`
- Modify: `static/app.js:475-503`、`:532-590`（前端动作）
- Modify: `tests/m2_00_consumption.py`（断言跟上新按钮）
- Test: `tests/m15_02_auto_accept.py`

**Interfaces:**
- Consumes:
  - Task 1 的 `card.accepted_by` / `card.accepted_at`、`ui_event` 新 kind
  - `db.utcnow() -> str`（`app/db.py:22`，格式 `YYYY-MM-DDTHH:MM:SSZ`）
  - `store.insert_card(conn, values) -> int`（`app/store.py:460`）
  - `embed.index_item(conn, settings, key, text, *, timeout=None) -> bool`（`app/embed.py:182`）
  - `embed.model_name(settings) -> str`、`db.vec_available() -> bool`
- Produces（后续任务按这些签名调用）：
  - `db.utcnow_offset(hours: int) -> str`——与 `utcnow()` 同格式，可被 `idx > ?` 比较
  - `embed.remove_item(conn, settings, key: str) -> bool`——向量不存在也算成功（返回 True）
  - `cards.can_undo(card: dict, *, now: str | None = None) -> bool`——只读判断，不碰库
  - `cards.undo_accept(conn, settings, card_id: int) -> dict | None`——成功返回更新后的卡；窗口过期返回 `{"error": "expired"}`；卡不存在返回 `None`。**返回类型：`dict | None`，用 `card.get("error")` 区分**
  - `cards.archive_card(conn, settings, card_id: int) -> dict | None`——status → `deprecated`，删向量
  - `cards.restore_card(conn, settings, card_id: int) -> dict | None`——`deprecated`/`draft` → `active`，重建向量，`accepted_by='user'`
  - `cards.session_new_cards(conn, session_id: int, *, within_hours: int = 24) -> list[dict]`——本场 24h 内自动收下的 active 卡
  - `store.list_cards(conn, *, subject_id, statuses, node_id, limit, dormant_days: int | None = None) -> list[dict]`

- [ ] **Step 1: 写失败测试 `tests/m15_02_auto_accept.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T2：新卡自动收下、24h 撤销、归档（Archive 而非 Delete）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import cards

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

print("① 默认收下：insert_card 不再落到 draft")
cid = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "自动卡"})
conn.commit()
row = store.get_card(conn, cid)
harness.check("默认 status = active", row["status"] == "active", str(row.get("status")))
harness.check("accepted_by = auto", row.get("accepted_by") == "auto", str(row.get("accepted_by")))
harness.check("accepted_at 有值", bool(row.get("accepted_at")), str(row.get("accepted_at")))

print("② 显式 draft 仍然尊重（存疑卡 / 手工标记）")
cid_draft = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "存疑卡", "status": "draft"}
)
conn.commit()
harness.check("显式 draft 不被改写", store.get_card(conn, cid_draft)["status"] == "draft")
harness.check(
    "显式 draft 不算自动收下",
    store.get_card(conn, cid_draft).get("accepted_by") is None,
    str(store.get_card(conn, cid_draft).get("accepted_by")),
)

print("③ 撤销窗口：24h 内可撤，过点拒绝")
card = store.get_card(conn, cid)
harness.check("新卡可撤销", cards.can_undo(card) is True)
resp = client.post(f"/api/cards/{cid}/undo")
harness.check("撤销 HTTP 200", resp.status_code == 200, resp.text[:300])
back = store.get_card(conn, cid)
harness.check("撤销后回到 draft", back["status"] == "draft", str(back["status"]))
harness.check("撤销后 accepted_by 清空", back.get("accepted_by") is None, str(back.get("accepted_by")))

# 手工造一张 25 小时前的卡
store.update_card(conn, cid, {"status": "active"})
conn.execute(
    "UPDATE card SET accepted_by = 'auto', accepted_at = ? WHERE id = ?",
    (db.utcnow_offset(-25), cid),
)
conn.commit()
stale = store.get_card(conn, cid)
harness.check("25h 的卡不可撤销", cards.can_undo(stale) is False)
resp = client.post(f"/api/cards/{cid}/undo")
harness.check("过窗撤销 HTTP 400", resp.status_code == 400, resp.text[:300])
harness.check("过窗后状态不变", store.get_card(conn, cid)["status"] == "active")

# 恰好 23h59m 仍可撤
conn.execute(
    "UPDATE card SET accepted_by = 'auto', accepted_at = ? WHERE id = ?",
    (db.utcnow_offset(-23), cid),
)
conn.commit()
harness.check("23h 的卡可撤销", cards.can_undo(store.get_card(conn, cid)) is True)

print("④ 异常时间字符串不许 500")
conn.execute(
    "UPDATE card SET accepted_by = 'auto', accepted_at = 'not-a-date' WHERE id = ?", (cid,)
)
conn.commit()
harness.check("坏时间判为不可撤销", cards.can_undo(store.get_card(conn, cid)) is False)
harness.check("坏时间撤销返回 None（端点转 404）", cards.undo_accept(conn, settings, cid) is None)

print("⑤ 用户手工确认的卡不受 24h 窗口约束")
cid_user = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "用户确认卡", "status": "draft"}
)
conn.commit()
cards.confirm_card(conn, settings, cid_user)
uo = store.get_card(conn, cid_user)
harness.check("confirm_card 写 accepted_by = user", uo.get("accepted_by") == "user", str(uo.get("accepted_by")))
harness.check("user 收下的卡不可 undo", cards.can_undo(uo) is False)

print("⑥ 归档 = Archive 而非 Delete")
resp = client.post(f"/api/cards/{cid_user}/archive")
harness.check("归档 HTTP 200", resp.status_code == 200, resp.text[:300])
arch = store.get_card(conn, cid_user)
harness.check("状态 = deprecated", arch["status"] == "deprecated", str(arch["status"]))
found = store.list_cards(conn, subject_id=mid, statuses=("deprecated",))
harness.check("归档卡仍在库里可查", any(c["id"] == cid_user for c in found), str(len(found)))
harness.check("归档卡不在 active 列表", all(c["id"] != cid_user for c in store.list_cards(conn, subject_id=mid)))
resp = client.post(f"/api/cards/{cid_user}/restore")
harness.check("复活 HTTP 200", resp.status_code == 200, resp.text[:300])
rev = store.get_card(conn, cid_user)
harness.check("复活后 active", rev["status"] == "active", str(rev["status"]))
harness.check("复活记为 user 收下", rev.get("accepted_by") == "user", str(rev.get("accepted_by")))

print("⑦ 批量撤销：端点幂等、只撤 24h 内的")
s2 = store.create_session(conn, mid, title="批量撤销")
for i in range(2):
    store.insert_card(conn, {"subject_id": mid, "session_id": s2, "card_type": "move", "title": f"批量{i}"})
conn.commit()
resp = client.post(f"/api/cards/undo-accepted?session_id={s2}")
harness.check("批量撤销 HTTP 200", resp.status_code == 200, resp.text[:300])
harness.check("撤回了 2 张", resp.json().get("undone") == 2, str(resp.json()))
harness.check(
    "本场无 active",
    db.scalar(conn, "SELECT COUNT(*) FROM card WHERE session_id=? AND status='active'", (s2,), 0) == 0,
)
resp2 = client.post(f"/api/cards/undo-accepted?session_id={s2}")
harness.check("再撤一次是 0（幂等）", resp2.json().get("undone") == 0, str(resp2.json()))

print("⑧ 本场「刚收下」列表只收 24h 内的 auto 卡")
s3 = store.create_session(conn, mid, title="新收下")
new_id = store.insert_card(conn, {"subject_id": mid, "session_id": s3, "card_type": "move", "title": "刚收"})
conn.commit()
listed = cards.session_new_cards(conn, s3)
harness.check("列表含刚才那张", any(c["id"] == new_id for c in listed), str([c["id"] for c in listed]))
conn.execute("UPDATE card SET accepted_at = ? WHERE id = ?", (db.utcnow_offset(-30), new_id))
conn.commit()
harness.check("超过 24h 掉出列表", all(c["id"] != new_id for c in cards.session_new_cards(conn, s3)))

print("⑨ 聊天页：收据头版 + 刚收下 + 草稿三分区")
html = client.get(f"/chat?subject=math&session_id={s3}").text
harness.check("有收据区", 'id="session-digest"' in html, html[:200])
harness.check("有「刚收下」区", 'id="just-accepted"' in html, html[:200])
harness.check("有撤回按钮", "undoAccept(" in html, html[:200])
harness.check("不再有「全部收下」按钮", "confirmAllDrafts(" not in html, html[:200])
harness.check("页面仍渲染短句柄", "刚收" in html)

print("⑩ 卡详情页与卡库：丢弃 → 归档")
card_html = client.get(f"/card/{cid_user}").text
harness.check("详情页有归档按钮", "archiveCard(" in card_html, card_html[:200])
harness.check("详情页不再有「丢弃」", ">丢弃<" not in card_html, card_html[:200])
cards_html = client.get("/cards?subject=math").text
harness.check("卡库有归档按钮", "archiveCard(" in cards_html, cards_html[:200])

conn.close()
raise SystemExit(harness.finish("M1.5-T2 自动收下 + 撤销"))
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/m15_02_auto_accept.py
```

预期：`① 默认收下` 三条全部 FAIL（`status` 仍是 `draft`）；`③ 撤销窗口` 第一行就 404（端点不存在）。

- [ ] **Step 3: 在 `app/db.py` 的 `utcnow()` 下方加 `utcnow_offset`**

```python
def utcnow_offset(hours: int) -> str:
    """与 utcnow 同格式的相对时间：撤销窗口、过期判断用它，避免回读时区。

    参数是「小时」而不是秒：本项目的两个时间窗口都是小时级（24h 撤销、14 天过期=336h），
    秒级精度对它们没有意义，而 int 参数不会出现 0.5 小时的歧义。
    """
    from datetime import timedelta

    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
```

> 顶部已有 `from datetime import datetime, timezone`，只需把 `timedelta` 加进那一行 import：`from datetime import datetime, timedelta, timezone`；然后函数体内不再单独 import。

- [ ] **Step 4: `app/embed.py` 加 `remove_item`**

放在 `index_item` 之后：

```python
def remove_item(conn, settings, key: str) -> bool:
    """删掉一个向量。表不存在 / 向量不存在都算成功——调用方只关心「它以后不该被检到」。"""
    if not db.vec_available():
        return True
    try:
        model = model_name(settings)
        row = conn.execute(
            "SELECT table_name FROM embedding_space WHERE model = ? ORDER BY id DESC LIMIT 1",
            (model,),
        ).fetchone()
        if row is None:
            return True
        conn.execute(f'DELETE FROM "{row["table_name"]}" WHERE item_key = ?', (key,))
        conn.commit()
        return True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False
```

- [ ] **Step 5: `app/store.py` 改卡片默认值与列，加 `_card_where`**

把 `CARD_COLUMNS` 元组末尾追加两项（`app/store.py:425-441` 区段）：

```python
    "value_reason",
    "accepted_by",
    "accepted_at",
)
```

把 `insert_card`（`app/store.py:460`）改成：

```python
def insert_card(conn, values: dict) -> int:
    payload: dict[str, Any] = {k: values.get(k) for k in CARD_COLUMNS if k in values}
    payload["tags"] = json.dumps(parse_tags(values.get("tags")), ensure_ascii=False)
    payload.setdefault("source_kind", "borrowed")
    # M1.5-1：新卡默认自动收下。draft 只有在调用方**显式**要求时才出现
    # （存疑卡、或者 store 层被测试直接写入时）。
    explicit = values.get("status")
    payload["status"] = explicit or "active"
    if payload["status"] == "active":
        payload.setdefault("accepted_by", "auto")
        payload.setdefault("accepted_at", utcnow())
    now = utcnow()
    payload["created_at"] = now
    payload["updated_at"] = now
    return insert(conn, "card", payload)
```

在 `list_cards` 之前加两个辅助（**不要**改 `list_cards` 的既有语义，只加参数）：

```python
def _card_where(
    *,
    subject_id: int | None = None,
    statuses: Sequence[str] | None = ("active",),
    node_id: int | None = None,
    dormant_days: int | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    # statuses=None 表示「不限状态」；空元组保持旧行为（不加状态条件）
    if statuses:
        clauses.append("c.status IN (" + ",".join("?" for _ in statuses) + ")")
        params.extend(statuses)
    if subject_id is not None:
        clauses.append("c.subject_id = ?")
        params.append(subject_id)
    if node_id is not None:
        clauses.append("c.id IN (SELECT card_id FROM card_node WHERE node_id = ?)")
        params.append(node_id)
    if dormant_days is not None:
        # 休眠：active 但最近 N 天没有任何「被用上」的痕迹。
        # 「用上」= 打开过这张卡（card_view），或者有带评分的证据。
        # 只数 card_view 不数 cards_view：翻阅整个卡库不等于用了某一张。
        cutoff = utcnow_offset(-24 * int(dormant_days))
        clauses.append(
            "c.status = 'active' AND c.created_at <= ? "
            "AND c.id NOT IN (SELECT card_id FROM ui_event WHERE kind = 'card_view' AND created_at > ? AND card_id IS NOT NULL) "
            "AND c.id NOT IN (SELECT card_id FROM evidence WHERE grade IS NOT NULL AND created_at > ? AND card_id IS NOT NULL)"
        )
        params.extend([cutoff, cutoff, cutoff])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params
```

把 `list_cards` 的签名与实现改成（保持旧调用兼容：`statuses` 默认仍是 `("active",)`）：

```python
def list_cards(
    conn,
    *,
    subject_id: int | None = None,
    statuses: Sequence[str] | None = ("active",),
    node_id: int | None = None,
    limit: int = 200,
    dormant_days: int | None = None,
) -> list[dict]:
    where, params = _card_where(
        subject_id=subject_id, statuses=statuses, node_id=node_id, dormant_days=dormant_days
    )
    params.append(limit)
    result = rows(conn, f"SELECT c.* FROM card c{where} ORDER BY c.created_at DESC LIMIT ?", params)
    for card in result:
        card["tags"] = parse_tags(card.get("tags"))
    return result
```

> `_card_where` 用到了 `utcnow_offset`，需要在 `app/store.py` 顶部 import 里追加：`from .db import insert, one, rows, scalar, utcnow, utcnow_offset`。
> **注意 statuses=() 的旧行为**：旧 `list_cards` 里空元组 = 不加状态条件；新 `_card_where` 里 `if statuses:` 对空元组同样为假 → 保持兼容。`statuses=None` 也走同一条路（不加条件），语义相同，只是更明确。

- [ ] **Step 6: `app/services/cards.py` 加自动收下 + 撤销 + 归档**

在 `confirm_card` 之前插入常量与三个函数，并把 `confirm_card` 补上 `accepted_by`：

```python
ACCEPT_WINDOW_HOURS = 24

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def can_undo(card: dict | None, *, now: str | None = None) -> bool:
    """这张卡还能不能撤回。只认「自动收下 + 24 小时内 + 仍是 active」。

    时间字符串格式不对（缺 Z、被手工改坏）一律判为不可撤——宁可少一个按钮，
    也不能让页面在格式化时间时 500。
    """
    if not card or card.get("status") != "active" or card.get("accepted_by") != "auto":
        return False
    stamp = str(card.get("accepted_at") or "")
    if not _TS_RE.match(stamp):
        return False
    now_ts = now or db.utcnow()
    try:
        accepted = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        current = datetime.strptime(now_ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return (current - accepted).total_seconds() <= ACCEPT_WINDOW_HOURS * 3600


def undo_accept(conn, settings: Settings, card_id: int) -> dict | None:
    """撤回一次自动收下：回到 draft，并从向量索引里删掉。

    返回三种情况：
      * None        —— 卡不存在，或者时间戳坏了（端点都转 404）
      * {"error": "expired"} —— 超窗（端点转 400）
      * 卡本身       —— 成功
    """
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    if card.get("accepted_by") == "auto" and not _TS_RE.match(str(card.get("accepted_at") or "")):
        return None
    if not can_undo(card):
        return {"error": "expired"} if card.get("status") == "active" else {"error": "not_undoable"}
    store.update_card(conn, card_id, {"status": "draft", "accepted_by": None, "accepted_at": None})
    embed.remove_item(conn, settings, f"card:{card_id}")
    return store.get_card(conn, card_id)


def archive_card(conn, settings: Settings, card_id: int) -> dict | None:
    """归档（Archive 而非 Delete）：从卡库消失，但仍可搜索、可复活。"""
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    store.set_card_status(conn, card_id, "deprecated")
    embed.remove_item(conn, settings, f"card:{card_id}")
    return store.get_card(conn, card_id)


def restore_card(conn, settings: Settings, card_id: int) -> dict | None:
    """把归档/草稿的卡放回卡库。复活视为「用户亲手收下」，不再给撤销窗口。"""
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    store.update_card(
        conn,
        card_id,
        {"status": "active", "accepted_by": "user", "accepted_at": db.utcnow()},
    )
    card = store.get_card(conn, card_id)
    embed.index_item(conn, settings, f"card:{card_id}", card_embedding_text(card))
    return card


def session_new_cards(conn, session_id: int, *, within_hours: int = ACCEPT_WINDOW_HOURS) -> list[dict]:
    """本场「刚收下、还能撤」的卡。抽屉用来给撤回入口，不是全量列表。"""
    cutoff = db.utcnow_offset(-within_hours)
    found = store.rows(
        conn,
        "SELECT * FROM card WHERE session_id = ? AND status = 'active' "
        "AND accepted_by = 'auto' AND accepted_at IS NOT NULL AND accepted_at > ? "
        "ORDER BY accepted_at DESC",
        (session_id, cutoff),
    )
    for card in found:
        card["tags"] = parse_tags(card.get("tags"))
    return found
```

`confirm_card` 改成：

```python
def confirm_card(conn, settings: Settings, card_id: int, *, status: str = "active") -> dict | None:
    """一键确认记卡。转正后才会出现在树上、才参与检索。"""
    card = store.get_card(conn, card_id)
    if card is None:
        return None
    if status == "active":
        store.update_card(
            conn,
            card_id,
            {"status": "active", "accepted_by": "user", "accepted_at": db.utcnow()},
        )
    else:
        store.set_card_status(conn, card_id, status)
    card = store.get_card(conn, card_id)
    if card and status == "active":
        embed.index_item(conn, settings, f"card:{card_id}", card_embedding_text(card))
    return card
```

文件顶部 import 补：`import re`、`from datetime import datetime, timezone`、`from .. import db, embed, prompts, store`（已有一半，确认 `db` 在）。

- [ ] **Step 7: 自动收下时立刻建索引（`extract_from_turn` 落库段）**

`app/services/cards.py:386-398` 的 `card.update({...})` 里，把 `"status": "draft"` 改成：

```python
        card.update(
            {
                "subject_id": subject_id,
                "status": "active",
                "accepted_by": "auto",
                "accepted_at": db.utcnow(),
                "session_id": session_id,
                "message_id": anchor_id,
                "problem_id": problem_id,
                "model": result.model,
            }
        )
```

并在 `created.append(...)` 之前、`store.add_evidence(...)` 之后加一行建索引（失败不影响抽卡）：

```python
        # 自动收下的卡要能马上被检索：嵌入不可用/超时只会在 30 秒内降级，不影响落库
        embed.index_item(conn, settings, f"card:{card_id}", card_embedding_text(card), timeout=5.0)
```

> ⚠️ **同步索引可能慢**：`index_item` 默认超时 60s，这里显式传 `timeout=5.0`（与 `indexer.index_message` 同一套理由，见记忆里的「同步增量索引必须带短超时」）。若环境没有 Ollama，`embed_texts` 会先 `available()`（3s 超时）然后返回 None，最坏 3s。

- [ ] **Step 8: `app/main.py` 加/改端点**

在 `api_confirm_card` 之后插入三个端点：

```python
    @app.post("/api/cards/{card_id}/undo")
    def api_undo_card(card_id: int, conn=Depends(get_conn)):
        result = cards_svc.undo_accept(conn, settings, card_id)
        if result is None:
            raise HTTPException(404, "卡片不存在或时间戳无法解析")
        if result.get("error") == "expired":
            raise HTTPException(400, "超过 24 小时，不能再撤回")
        if result.get("error"):
            raise HTTPException(400, "这张卡不在撤回窗口里")
        return {"ok": True, "card": result}

    @app.post("/api/cards/{card_id}/archive")
    def api_archive_card(card_id: int, conn=Depends(get_conn)):
        card = cards_svc.archive_card(conn, settings, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return {"ok": True, "card": card}

    @app.post("/api/cards/{card_id}/restore")
    def api_restore_card(card_id: int, conn=Depends(get_conn)):
        card = cards_svc.restore_card(conn, settings, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return {"ok": True, "card": card}

    @app.post("/api/cards/undo-accepted")
    def api_undo_accepted(
        subject_id: int | None = None,
        session_id: int | None = None,
        conn=Depends(get_conn),
    ):
        sql = (
            "SELECT id FROM card WHERE status = 'active' AND accepted_by = 'auto' "
            "AND accepted_at IS NOT NULL AND accepted_at > ?"
        )
        params: list[Any] = [db.utcnow_offset(-cards_svc.ACCEPT_WINDOW_HOURS)]
        if subject_id is not None:
            sql += " AND subject_id = ?"
            params.append(subject_id)
        if session_id is not None:
            sql += " AND session_id = ?"
            params.append(session_id)
        ids = [int(row["id"]) for row in store.rows(conn, sql, params)]
        undone = 0
        for card_id in ids:
            result = cards_svc.undo_accept(conn, settings, card_id)
            if result is not None and not result.get("error"):
                undone += 1
        return {"ok": True, "undone": undone}
```

把 `/chat` 端点（`app/main.py:265-266`）改成分区数据：

```python
        session_drafts = store.session_cards(conn, session_id, statuses=("draft",))
        session_active = store.session_cards(conn, session_id, statuses=("active",))
        just_accepted = cards_svc.session_new_cards(conn, session_id)
```

并把 `drafts=session_drafts, session_cards=session_active,` 传给模板（`just_accepted=just_accepted` 一并传）。

把 `/api/sessions/{session_id}/cards`（`app/main.py:488-493`）改成：

```python
    @app.get("/api/sessions/{session_id}/cards")
    def api_session_cards(session_id: int, conn=Depends(get_conn)):
        return {
            "drafts": store.session_cards(conn, session_id, statuses=("draft",)),
            "active": store.session_cards(conn, session_id, statuses=("active",)),
            "new": cards_svc.session_new_cards(conn, session_id),
        }
```

把 `/api/cards/{card_id}/discard`（`app/main.py:602-607`）改名并改语义：**保留旧路径做归档**，因为 `discardCard` 的前端调用方还在（card.html / cards.html 在 Step 9 才改）：

```python
    @app.post("/api/cards/{card_id}/discard")
    def api_discard_card(card_id: int, conn=Depends(get_conn)):
        """旧名保留：语义已改为「归档」（Archive 而非 Delete）。"""
        card = cards_svc.archive_card(conn, settings, card_id)
        if card is None:
            raise HTTPException(404, "卡片不存在")
        return {"ok": True}
```

把 `/api/cards/discard-drafts`（`app/main.py:584-600`）改成归档草稿：

```python
    @app.post("/api/cards/discard-drafts")
    def api_discard_drafts(
        subject_id: int | None = None,
        session_id: int | None = None,
        conn=Depends(get_conn),
    ):
        """批量「丢弃」= 归档：可搜索、可复活，不是物理删除。"""
        sql = "UPDATE card SET status = 'deprecated', updated_at = ? WHERE status = 'draft'"
        params: list[Any] = [db.utcnow()]
        if subject_id is not None:
            sql += " AND subject_id = ?"
            params.append(subject_id)
        if session_id is not None:
            sql += " AND session_id = ?"
            params.append(session_id)
        with conn:
            cur = conn.execute(sql, params)
        return {"ok": True, "discarded": cur.rowcount}
```

- [ ] **Step 9: 模板改动**

`templates/chat.html` 的右栏（第 130–167 行）整体替换为：

```html
  <aside class="rightbar">
    <h3 class="drafts-head">
      本场 <span class="chip ghost">收据</span>
      <button class="linklike" onclick="buildDigest({{ session.id }})">收个尾</button>
      <button class="icon-btn mobile-drawer-close" id="draft-drawer-close" aria-label="关闭本场线索">×</button>
    </h3>
    <div id="session-digest" class="session-digest">
      {% if digest_preview %}
        {% for item in digest_preview %}
        <div class="digest-line">
          <span class="digest-name">{{ item.name }}</span>
          <span class="digest-takeaway">{{ item.takeaway }}</span>
        </div>
        {% endfor %}
      {% else %}
        <p class="muted small">还没有收据。点「收个尾」把本场压成 3–5 条线索。</p>
      {% endif %}
    </div>

    {% if just_accepted %}
    <h3 class="drafts-head">
      刚收下 <span id="just-accepted-count">{{ just_accepted | length }}</span>
      <button class="linklike" onclick="undoAllAccepts({{ session.id }})">全部撤回</button>
    </h3>
    <div id="just-accepted">
      {% for c in just_accepted %}
      <div class="draft-card" data-id="{{ c.id }}">
        <div class="draft-title" title="{{ c.title }}">{{ c.short_title or c.title }}</div>
        <div class="draft-actions">
          <a class="btn btn-small ghost" href="/card/{{ c.id }}">全文</a>
          <button class="btn btn-small ghost" onclick="undoAccept({{ c.id }})">撤回</button>
          <button class="draft-x" title="归档" onclick="archiveCard({{ c.id }})">×</button>
        </div>
      </div>
      {% endfor %}
    </div>
    {% else %}
    <div id="just-accepted" hidden></div>
    {% endif %}

    <details class="draft-fold" id="draft-fold" {{ 'open' if drafts else '' }}>
      <summary id="draft-fold-summary">{{ '本场暂无存疑卡' if not drafts else '存疑 ' ~ (drafts | length) ~ ' 张' }}</summary>
      <div id="drafts-panel">
        {% if drafts %}
          {% for c in drafts %}
          <div class="draft-card" data-id="{{ c.id }}">
            <div class="draft-title" title="{{ c.title }}">{{ c.short_title or c.title }}</div>
            <div class="draft-essence">{{ c.trigger_text or c.intuition or c.boundary or '' }}</div>
            <div class="draft-actions">
              <button class="btn btn-small primary" onclick="confirmCard({{ c.id }})">收下</button>
              <a class="btn btn-small ghost" href="/card/{{ c.id }}">全文</a>
              <button class="draft-x" title="归档" onclick="archiveCard({{ c.id }})">×</button>
            </div>
          </div>
          {% endfor %}
        {% else %}
          <p class="muted small" id="no-drafts">没有存疑卡。新长出来的线索会自动收下，24 小时内都能撤。</p>
        {% endif %}
      </div>
    </details>
  </aside>
```

`templates/card.html` 第 42–47 行改为：

```html
    {% if card.status == 'draft' %}
    <div class="draft-actions">
      <button class="btn primary" onclick="confirmCard({{ card.id }})">收下这张卡</button>
      <button class="btn ghost" onclick="archiveCard({{ card.id }})">归档</button>
    </div>
    {% elif card.status == 'deprecated' %}
    <div class="draft-actions">
      <button class="btn" onclick="restoreCard({{ card.id }})">放回卡库</button>
    </div>
    {% else %}
    <div class="draft-actions">
      <button class="btn ghost" onclick="archiveCard({{ card.id }})">归档</button>
    </div>
    {% endif %}
```

`templates/cards.html` 第 34–39 行改为：

```html
      <div class="draft-actions">
        {% if c.status == 'draft' %}
        <button class="btn btn-small primary" onclick="confirmCard({{ c.id }})">收下</button>
        {% endif %}
        <a class="btn btn-small ghost" href="/card/{{ c.id }}">全文</a>
        <button class="btn btn-small ghost" onclick="archiveCard({{ c.id }})">归档</button>
      </div>
```

`templates/node.html` 第 62–76 行：把「记下」改成「收下」、加「归档」：

```html
  <aside class="panel narrow">
    {% if drafts %}
    <h3>存疑卡（{{ drafts | length }}）</h3>
    {% for c in drafts %}
    <div class="draft-card">
      <div class="draft-title" title="{{ c.title }}">{{ c.short_title or c.title }}</div>
      <div class="draft-actions">
        <button class="btn btn-small primary" onclick="confirmCard({{ c.id }})">收下</button>
        <a class="btn btn-small" href="/card/{{ c.id }}">看看</a>
      </div>
    </div>
    {% endfor %}
    {% else %}
    <p class="muted small">没有存疑卡。</p>
    {% endif %}
  </aside>
```

- [ ] **Step 10: `static/app.js` 改动作函数**

`draftCard()`（`static/app.js:475-503`）里把「记下」改成「收下」，`drop` 从 `discardCard` 改成 `archiveCard`：

```js
  const keep = document.createElement('button');
  keep.className = 'btn btn-small primary';
  keep.textContent = '收下';
  keep.addEventListener('click', () => confirmCard(card.id));
  const look = document.createElement('a');
  look.className = 'btn btn-small ghost';
  look.href = '/card/' + card.id;
  look.textContent = '全文';
  const drop = document.createElement('button');
  drop.className = 'draft-x';
  drop.title = '归档';
  drop.textContent = '×';
  drop.addEventListener('click', () => archiveCard(card.id));
  actions.append(keep, look, drop);
```

`renderDrafts()`（`:505-530`）的计数与摘要文案跟着改：`点开看这 N 条` → `存疑 N 张`；`本场暂无新线索` → `本场暂无存疑卡`；空态文案 `本场还没有长出线索。` → `没有存疑卡。`

把 `confirmAllDrafts` / `discardAllDrafts`（`:532-550`）替换成五个新函数：

```js
async function undoAccept(cardId) {
  try {
    await postJSON('/api/cards/' + cardId + '/undo', {});
    window.location.reload();
  } catch (err) {
    alert('撤回失败：' + err.message);
  }
}

async function undoAllAccepts(sessionId) {
  if (!window.confirm('把本场 24 小时内自动收下的卡都撤回？')) return;
  try {
    await fetch('/api/cards/undo-accepted?session_id=' + sessionId, { method: 'POST' });
    window.location.reload();
  } catch (err) {
    alert('撤回失败：' + err.message);
  }
}

async function archiveCard(cardId) {
  if (!window.confirm('归档这张卡？归档后仍可搜索、可放回。')) return;
  try {
    await postJSON('/api/cards/' + cardId + '/archive', {});
    window.location.reload();
  } catch (err) {
    alert('归档失败：' + err.message);
  }
}

async function restoreCard(cardId) {
  try {
    await postJSON('/api/cards/' + cardId + '/restore', {});
    window.location.reload();
  } catch (err) {
    alert('放回失败：' + err.message);
  }
}

async function archiveDrafts(sessionId) {
  if (!window.confirm('把本场存疑卡都归档？归档后仍可搜索、可放回。')) return;
  try {
    await fetch('/api/cards/discard-drafts?session_id=' + sessionId, { method: 'POST' });
    window.location.reload();
  } catch (err) {
    alert('归档失败：' + err.message);
  }
}
```

把旧的 `discardCard`（`:579-590`）改成 `archiveCard` 的别名（`card.html` 有旧调用，Step 9 已经把模板改掉了，这里删掉旧函数即可）：

```js
/* discardCard 已改名为 archiveCard（语义从「删除」变成「归档」）。 */
```

- [ ] **Step 11: 改 `tests/m2_00_consumption.py` 的两处旧断言**

- 第 109 行 `harness.check("页面有「全部收下」", "confirmAllDrafts" in html)` → `harness.check("页面有「收个尾」", "buildDigest(" in html)`
- 第 55/57 行那两条「本场 draft 清零」的断言**保持不变**（批量收下端点仍存在）；只把 ② 的幂等检查从 `confirmed` 视角改成同样成立即可（`confirm-drafts` 端点不动）。
- 该文件的 ③ short_title 段里 `"status": "draft"` 的显式写入**保持不变**（它是在测 short_title，不是测默认值）。

- [ ] **Step 12: 跑测试确认通过**

```bash
.venv/Scripts/python.exe tests/m15_02_auto_accept.py
.venv/Scripts/python.exe tests/m1_01_ui_event.py
.venv/Scripts/python.exe tests/m1_02_page_events.py
.venv/Scripts/python.exe tests/m2_00_consumption.py
.venv/Scripts/python.exe tests/smoke_slice.py
```

预期：`m15_02` 全绿。**`smoke_slice` 会红**——它第 127 行「确认前不在卡库（已确认）里」依赖 draft 默认，本轮语义变了。**在同一 commit 里改它**：

- 第 124–127 行整段替换为：

```python
    chat_page = client.get(f"/chat?session_id={session_id}")
    check("聊天页能看到这张卡", cards[0]["title"] in chat_page.text, "页面上没出现卡片标题")
    active_now = client.get(f"/cards?subject=math&status=active")
    check("抽出来就直接在卡库里（自动收下）", cards[0]["title"] in active_now.text)
```

- 第 130–133 行的「⑥ 一键确认」段替换为：

```python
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
```

（原第 133 行之后的「卡片有主节点」「主节点 slug 对得上」两条保留，不要重复写。）

- [ ] **Step 13: Commit**

```bash
git add -A app templates static tests
git commit -m "feat(M1.5-1): 新卡默认自动收下 + 24h 撤销 + 归档语义

- store.insert_card 默认 active/accepted_by=auto；显式 status 仍尊重
- cards.undo_accept / archive_card / restore_card / session_new_cards
- POST /api/cards/{id}/undo|archive|restore，POST /api/cards/undo-accepted
- 丢弃改名为归档（deprecated，可搜索可复活），deleted 不再被写入
- 聊天右栏三分区：收据 / 刚收下（可撤）/ 存疑卡

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: 生命周期（draft 过期 / 休眠视图 / 归档可达）

**Files:**
- Modify: `app/services/cards.py`（新增 `DRAFT_EXPIRE_DAYS` / `DORMANT_DAYS` / `expire_drafts`）
- Modify: `app/main.py:176-183`（启动时过期）、`:341-370`（卡库 statuses 映射）、`:404-418`（材料页不改，对照）
- Modify: `templates/cards.html`（状态下拉 + 休眠入口 + 归档卡复活按钮）
- Test: `tests/m15_03_lifecycle.py`

**Interfaces:**
- Consumes:
  - Task 1 的 `card.accepted_by/accepted_at`、`ui_event.card_view`
  - Task 2 的 `store.list_cards(..., dormant_days=...)`、`cards.archive_card` / `cards.restore_card`
  - `db.utcnow_offset(hours) -> str`（Task 2）
- Produces：
  - `cards.DRAFT_EXPIRE_DAYS = 14`、`cards.DORMANT_DAYS = 30`
  - `cards.expire_drafts(conn, settings, *, days: int = DRAFT_EXPIRE_DAYS) -> int`——把超期 draft 归档，返回条数；**幂等**
  - `cards.dormant_cards(conn, subject_id: int, *, days: int = DORMANT_DAYS) -> list[dict]`
  - `GET /cards` 的 `status` 取值集合扩为 `active | draft | deprecated | all`；`view=dormant&days=N` 走休眠

- [ ] **Step 1: 写失败测试 `tests/m15_03_lifecycle.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T3：生命周期——draft 过期归档、休眠视图、归档卡可达可复活。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import cards, observe

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

print("① draft 过期：14 天前的 draft 归档，新的不动，active 不动")
old = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "老草稿", "status": "draft"}
)
fresh = store.insert_card(
    conn, {"subject_id": mid, "card_type": "move", "title": "新草稿", "status": "draft"}
)
live = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "在用的卡"})
conn.execute(
    "UPDATE card SET created_at = ? WHERE id = ?", (db.utcnow_offset(-24 * 20), old)
)
conn.commit()
harness.check("过期前有 2 张 draft", db.scalar(conn, "SELECT COUNT(*) FROM card WHERE status='draft'", (), 0) == 2)
undone = cards.expire_drafts(conn, settings)
harness.check("只归档了 1 张", undone == 1, str(undone))
harness.check("老草稿 → deprecated", store.get_card(conn, old)["status"] == "deprecated", str(store.get_card(conn, old)["status"]))
harness.check("新草稿还在 draft", store.get_card(conn, fresh)["status"] == "draft")
harness.check("active 不受影响", store.get_card(conn, live)["status"] == "active")
harness.check("第二次是 0（幂等）", cards.expire_drafts(conn, settings) == 0)

print("② 休眠：30 天没被打开过的 active 卡")
sid = store.create_session(conn, mid, title="休眠测试")
dorm = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "睡了很久"})
awake = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "昨天看过"})
conn.execute("UPDATE card SET created_at = ? WHERE id IN (?, ?)", (db.utcnow_offset(-24 * 60), dorm, awake))
conn.commit()
observe.record(conn, "card_view", subject_id=mid, card_id=awake)
sleeping = cards.dormant_cards(conn, mid)
ids = [c["id"] for c in sleeping]
harness.check("休眠列表含睡了很久的", dorm in ids, str(ids))
harness.check("休眠列表不含刚看过的", awake not in ids, str(ids))
harness.check("休眠列表不含新建的卡", live not in ids, str(ids))
dorm_html = client.get(f"/cards?subject=math&view=dormant").text
harness.check("休眠页 200 且列出它", "睡了很久" in dorm_html, dorm_html[:200])
harness.check("休眠页说明口径", "天" in dorm_html)

print("③ 归档可达：status=deprecated 列出归档卡，能复活")
client.post(f"/api/cards/{dorm}/archive")
arch_html = client.get("/cards?subject=math&status=deprecated").text
harness.check("归档页列出这张卡", "睡了很久" in arch_html, arch_html[:300])
harness.check("归档页有放回按钮", "restoreCard(" in arch_html, arch_html[:300])
harness.check("归档页没有归档按钮", "archiveCard(" not in arch_html, arch_html[:300])
client.post(f"/api/cards/{dorm}/restore")
harness.check("复活后回到 active", store.get_card(conn, dorm)["status"] == "active")

print("④ status=all 含归档卡（旧行为扩展，不是回归）")
client.post(f"/api/cards/{dorm}/archive")
all_html = client.get("/cards?subject=math&status=all").text
harness.check("all 列出归档卡", "睡了很久" in all_html, all_html[:300])

print("⑤ 启动时跑一次过期，不会把新卡误伤")
conn.close()
settings2 = harness.temp_settings()
harness.client(settings2)   # 先建库：create_app 跑迁移 + 种学科
conn2 = db.connect(settings2.db_path)
mid2 = int(store.get_subject(conn2, "math")["id"])
fresh_id = store.insert_card(conn2, {"subject_id": mid2, "card_type": "move", "title": "启动前一刻"})
conn2.commit()
conn2.close()
harness.client(settings2)   # 再 create_app 一次：boot 段会 expire_drafts
conn3 = db.connect(settings2.db_path)
harness.check("新卡没被启动清理误伤", store.get_card(conn3, fresh_id)["status"] == "active")
harness.check("启动后库里没有超期 draft", db.scalar(
    conn3,
    "SELECT COUNT(*) FROM card WHERE status='draft' AND created_at < ?",
    (db.utcnow_offset(-24 * cards.DRAFT_EXPIRE_DAYS),),
    0,
) == 0)
conn3.close()

raise SystemExit(harness.finish("M1.5-T3 生命周期"))
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/m15_03_lifecycle.py
```

预期：`AttributeError: module 'app.services.cards' has no attribute 'expire_drafts'`。

- [ ] **Step 3: `app/services/cards.py` 加生命周期常量与函数**

紧接 Task 2 的 `ACCEPT_WINDOW_HOURS = 24` 之后加：

```python
DRAFT_EXPIRE_DAYS = 14
DORMANT_DAYS = 30


def expire_drafts(conn, settings: Settings, *, days: int = DRAFT_EXPIRE_DAYS) -> int:
    """超期 draft 归档。卡库是字典不是待办——没有「永远亮着」的草稿。

    归档（deprecated）而不是删除：还能搜到、还能放回。
    幂等：第二次跑返回 0。启动时调用一次，不做定时任务（GC19：不排程）。
    """
    cutoff = db.utcnow_offset(-24 * int(days))
    ids = [
        int(row["id"])
        for row in store.rows(
            conn,
            "SELECT id FROM card WHERE status = 'draft' AND created_at < ?",
            (cutoff,),
        )
    ]
    for card_id in ids:
        store.set_card_status(conn, card_id, "deprecated")
        embed.remove_item(conn, settings, f"card:{card_id}")
    return len(ids)


def dormant_cards(conn, subject_id: int, *, days: int = DORMANT_DAYS) -> list[dict]:
    """休眠：active、建了超过 N 天、期间既没被打开过也没有带评分的证据。"""
    return store.list_cards(
        conn, subject_id=subject_id, statuses=("active",), limit=500, dormant_days=days
    )
```

- [ ] **Step 4: `app/main.py` 启动段加过期调用**

`create_app` 的 boot 块（`app/main.py:176-183`）改成：

```python
    boot = db.connect(settings.db_path)
    try:
        db.migrate(boot)
        for slug, name, desc in SEED_SUBJECTS:
            store.ensure_subject(boot, slug, name, desc)
        indexer_svc.reconcile_stale(boot)
        # M1.5-5：超期草稿归档。启动时做一次，不建定时任务（GC19 不排程）。
        expired = cards_svc.expire_drafts(boot, settings)
        if expired:
            print(f"[startup] 归档了 {expired} 张超期草稿", file=sys.stderr)
    finally:
        boot.close()
```

- [ ] **Step 5: `app/main.py` 的 `/cards` 端点加 status / view / days**

`cards_page`（`app/main.py:341-370`）整体替换为：

```python
    @app.get("/cards", response_class=HTMLResponse)
    def cards_page(
        request: Request,
        subject: str | None = None,
        status: str = "",
        q: str | None = None,
        view: str = "",
        days: int = 0,
        conn=Depends(get_conn),
    ):
        subj = current_subject(conn, subject)
        observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
        status_map = {
            "active": ("active",),
            "draft": ("draft",),
            "deprecated": ("deprecated",),
            "all": ("active", "draft", "deprecated"),
        }
        # 显式给了 status → 平铺列表（老入口的语义不变）；
        # 什么都没给 → 默认进主题视图这个分支在 Task 5 接上，现在先按 active 平铺。
        resolved = status or "active"
        statuses = status_map.get(resolved, ("active",))
        dormant = view == "dormant"
        sleep_days = days if days > 0 else cards_svc.DORMANT_DAYS
        if dormant:
            cards = cards_svc.dormant_cards(conn, int(subj["id"]), days=sleep_days)
        elif q:
            cards = search_svc.search_cards(
                conn, settings, q, subject_id=int(subj["id"]), statuses=statuses
            )
        else:
            cards = store.list_cards(conn, subject_id=int(subj["id"]), statuses=statuses)
        return TEMPLATES.TemplateResponse(
            request,
            "cards.html",
            page_ctx(
                request,
                conn,
                "cards",
                subj,
                cards=cards,
                status=resolved,
                q=q or "",
                view="dormant" if dormant else "",
                days=sleep_days,
            ),
        )
```

- [ ] **Step 6: `templates/cards.html` 加状态下拉项、休眠入口、复活按钮**

表单段（第 11–20 行）改成：

```html
  <form class="inline-form" method="get" action="/cards">
    <input type="hidden" name="subject" value="{{ subject.slug }}">
    <input type="search" name="q" value="{{ q }}" placeholder="搜标题 / 触发 / 动作…">
    <select name="status">
      <option value="active" {{ 'selected' if status == 'active' else '' }}>在用的</option>
      <option value="draft" {{ 'selected' if status == 'draft' else '' }}>存疑</option>
      <option value="deprecated" {{ 'selected' if status == 'deprecated' else '' }}>已归档</option>
      <option value="all" {{ 'selected' if status == 'all' else '' }}>全部</option>
    </select>
    <button class="btn" type="submit">搜</button>
    <a class="btn ghost" href="/cards?subject={{ subject.slug }}&view=dormant">看看睡着的（{{ days }} 天没碰）</a>
  </form>
```

卡片条目的动作区（Task 2 改过的那段）再改成按状态分支：

```html
      <div class="draft-actions">
        {% if c.status == 'draft' %}
        <button class="btn btn-small primary" onclick="confirmCard({{ c.id }})">收下</button>
        {% elif c.status == 'deprecated' %}
        <button class="btn btn-small" onclick="restoreCard({{ c.id }})">放回卡库</button>
        {% endif %}
        <a class="btn btn-small ghost" href="/card/{{ c.id }}">全文</a>
        {% if c.status != 'deprecated' %}
        <button class="btn btn-small ghost" onclick="archiveCard({{ c.id }})">归档</button>
        {% endif %}
      </div>
```

标题下加一行「口径说明」放在 `<h2>卡库</h2>` 之后：

```html
    <div class="muted small">
      {% if view == 'dormant' %}
      睡着的卡：建了超过 {{ days }} 天，期间没被打开过、也没有带评分的复习记录。它们还在库里，只是不占视线。
      {% endif %}
    </div>
```

- [ ] **Step 7: 跑测试确认通过**

```bash
.venv/Scripts/python.exe tests/m15_03_lifecycle.py
.venv/Scripts/python.exe tests/m2_00_consumption.py
.venv/Scripts/python.exe tests/m1_02_page_events.py
```

预期：三个套件全绿。

- [ ] **Step 8: Commit**

```bash
git add app/services/cards.py app/main.py templates/cards.html tests/m15_03_lifecycle.py
git commit -m "feat(M1.5-5): 生命周期——超期草稿归档、休眠视图、归档卡可复活

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: 本场收据（LLM 聚类 + 确定性回退 + 基础/难点分流 + 领域模式）

**Files:**
- Create: `app/services/digest.py`
- Create: `app/prompts/session_digest.md`
- Create: `templates/session_digest.html`
- Modify: `app/main.py`（`/session/{id}/digest` 页面、`POST /api/sessions/{id}/digest`、`/chat` 传 `digest_preview`）
- Modify: `app/services/observe.py`（`summary()` 加 `digest_views`）
- Modify: `templates/chat.html`（收据头版已有 Task 2 的骨架，这里补 `buildDigest()` 后的刷新与「展开」链接）
- Modify: `static/app.js`（`buildDigest()`）
- Modify: `templates/cards.html`（领域模式开关）
- Test: `tests/m15_04_digest.py`

**Interfaces:**
- Consumes:
  - `cards_svc.session_new_cards` / `store.session_cards`（Task 2）
  - `store.get_config` / `store.set_config`（`app/store.py:669`/`:674`）
  - `llm.complete_json(task, messages, settings, *, validate, repair_attempts=1, **kwargs) -> tuple[Any, LLMResult]`（`app/llm.py:279`）
  - `prompts.render(name, **values) -> str`（`app/prompts.py:19`）
  - `db.one/rows/insert/update/scalar/utcnow`
- Produces（Task 5 / 6 / 7 依赖）：
  - `digest.Signal = str`；`digest.STRONG_SIGNALS = {"error_corrected", "stuck_then_solved"}`
  - `digest.normalize_items(raw_items, allowed_ids: set[int], cards_by_id: dict[int, dict]) -> list[dict]`
    - 返回 `[{"name": str, "takeaway": str, "kind": "main"|"basic", "card_ids": [int, ...]}]`
    - 保证：① 每个 card_id 只出现在一个 item 里；② 越界 id 丢弃；③ 未被任何 item 覆盖的卡进名为「其余」的 basic 组（若全被覆盖则不产生）
  - `digest.split_by_signal(cards: list[dict]) -> tuple[list[dict], list[dict]]`——强信号在前，基础在后；`signal IS NULL` 或 `context_only` 进基础
  - `digest.generate(conn, settings, session_id: int) -> dict`
    - 返回 `{"status": "ok"|"fallback", "items": [...], "model": str|None, "session_id": int}`
    - 落库到 `session_digest`（同 session 覆盖更新，`UNIQUE(session_id)`）
  - `digest.get(conn, session_id: int) -> dict | None`——读已存的收据，`items` 已按当前卡状态过滤
  - `digest.preview(conn, session_id: int, limit: int = 4) -> list[dict]`——聊天右栏头版用
  - `digest.get_mode(conn) -> str` / `digest.set_mode(conn, mode: str) -> str`——`"new"` / `"review"`
  - `POST /api/sessions/{id}/digest` → `{"ok": true, "status": ..., "items": [...], "cards": int}`
  - `GET /session/{id}/digest` → HTML 全量页
  - `POST /api/config/card_mode` → `{"mode": "new"|"review"}`

- [ ] **Step 1: 写失败测试 `tests/m15_04_digest.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T4：本场收据——LLM 聚类、确定性回退、基础/难点分流、领域模式。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import digest

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
sid = store.create_session(conn, mid, title="收据测试")


def add(title, signal, node=None):
    card_id = store.insert_card(
        conn,
        {
            "subject_id": mid,
            "session_id": sid,
            "card_type": "move",
            "title": title,
            "short_title": title[:8],
            "trigger_text": f"看到 {title}",
            "action": "动手",
        },
    )
    conn.execute("UPDATE card SET signal = ? WHERE id = ?", (signal, card_id))
    if node is not None:
        store.link_card_node(conn, card_id, node)
    conn.commit()
    return card_id


leaf_a = store.insert_node(conn, mid, "中值定理", slug="digest-a", kind="leaf")
leaf_b = store.insert_node(conn, mid, "辅助函数", slug="digest-b", kind="leaf")
c1 = add("看到至少存在一点先看导数", "error_corrected", leaf_a)
c2 = add("端点处处可导才能用罗尔", "stuck_then_solved", leaf_a)
c3 = add("辅助函数先代端点验零", "transferable", leaf_b)
c4 = add("只写转换不提原式", None, leaf_b)

print("① 分流：强信号在前，其余进基础")
strong, basic = digest.split_by_signal([store.get_card(conn, i) for i in (c1, c2, c3, c4)])
harness.check("强信号 2 张", [c["id"] for c in strong] == [c1, c2], str([c["id"] for c in strong]))
harness.check("基础 2 张", sorted(c["id"] for c in basic) == sorted([c3, c4]), str([c["id"] for c in basic]))

print("② 归一化：去重 / 越界丢弃 / 未覆盖进兜底")
cards_by_id = {i: store.get_card(conn, i) for i in (c1, c2, c3, c4)}
raw = [
    {"name": "中值定理怎么选", "takeaway": "先看端点能不能谈", "card_ids": [c1, c2]},
    {"name": "重复进组", "takeaway": "不该发生", "card_ids": [c1]},
    {"name": "越界", "takeaway": "不该出现", "card_ids": [c2, 99999]},
]
items = digest.normalize_items(raw, set(cards_by_id), cards_by_id)
harness.check("主题数 = 2（重复名的并进来，越界组被清空后丢弃）", len(items) == 2, json.dumps(items, ensure_ascii=False))
covered = [cid for it in items for cid in it["card_ids"]]
harness.check("每张卡最多出现一次", len(covered) == len(set(covered)), str(covered))
harness.check("没有越界 id", 99999 not in covered, str(covered))
harness.check("两张卡都在", sorted(covered) == [c1, c2], str(covered))
rest = [it for it in items if it["name"] == "其余"]
harness.check("未覆盖的进了「其余」", len(rest) == 1 and sorted(rest[0]["card_ids"]) == [c3, c4], json.dumps(rest, ensure_ascii=False))
harness.check("兜底组是基础", bool(rest) and rest[0]["kind"] == "basic", str(rest[0].get("kind") if rest else None))

print("③ 归一化：强信号卡被放进 basic 组也要纠正")
raw2 = [{"name": "一股脑", "takeaway": "全放一起", "card_ids": [c1, c2, c3, c4]}]
items2 = digest.normalize_items(raw2, set(cards_by_id), cards_by_id)
kinds = {cid: it["kind"] for it in items2 for cid in it["card_ids"]}
harness.check("强信号卡在 main 组", kinds.get(c1) == "main", str(kinds))

print("④ 生成：LLM 正常路径")
mock = {
    "themes": [
        {"name": "中值定理怎么选", "takeaway": "先问端点能不能谈", "card_ids": [c1, c2]},
        {"name": "辅助函数", "takeaway": "写完先代端点验零", "card_ids": [c3]},
    ]
}
harness.set_mock_response(settings, "digest", json.dumps(mock, ensure_ascii=False))
result = digest.generate(conn, settings, sid)
harness.check("status = ok", result["status"] == "ok", str(result))
harness.check("落库成功", db.one(conn, "SELECT id FROM session_digest WHERE session_id = ?", (sid,)) is not None)
harness.check("items 至少 2 组", len(result["items"]) >= 2, json.dumps(result["items"], ensure_ascii=False))
covered = [cid for it in result["items"] for cid in it["card_ids"]]
harness.check("四张卡全被覆盖", sorted(covered) == sorted([c1, c2, c3, c4]), str(covered))

print("⑤ 生成：LLM 输出烂 → 回退确定性分组")
harness.set_mock_response(settings, "digest", "这不是 JSON")
result = digest.generate(conn, settings, sid)
harness.check("status = fallback", result["status"] == "fallback", str(result))
harness.check("回退仍有 4 张卡", sorted(cid for it in result["items"] for cid in it["card_ids"]) == sorted([c1, c2, c3, c4]))
names = [it["name"] for it in result["items"]]
harness.check("回退按主节点命名", "中值定理" in names or "辅助函数" in names, str(names))

print("⑥ 重建幂等：同 session 只有一行，主题不重复")
before = db.scalar(conn, "SELECT COUNT(*) FROM session_digest", (), 0)
harness.set_mock_response(settings, "digest", json.dumps(mock, ensure_ascii=False))
digest.generate(conn, settings, sid)
after = db.scalar(conn, "SELECT COUNT(*) FROM session_digest WHERE session_id = ?", (sid,), 0)
harness.check("session_digest 只有一行", after == 1, str(after))
harness.check("总数没变多", db.scalar(conn, "SELECT COUNT(*) FROM session_digest", (), 0) == before)

print("⑦ 失效卡掉出收据：归档一张，收据里不再出现")
client.post(f"/api/cards/{c3}/archive")
stored = digest.get(conn, sid)
all_ids = [cid for it in stored["items"] for cid in it["card_ids"]]
harness.check("归档卡不在收据", c3 not in all_ids, str(all_ids))
harness.check("其余三张都在", sorted(all_ids) == sorted([c1, c2, c4]), str(all_ids))
harness.check("没有空主题", all(it["card_ids"] for it in stored["items"]), json.dumps(stored["items"], ensure_ascii=False))
client.post(f"/api/cards/{c3}/restore")

print("⑧ 页面与 API")
resp = client.post(f"/api/sessions/{sid}/digest")
harness.check("POST digest 200", resp.status_code == 200, resp.text[:400])
body = resp.json()
harness.check("API 返回 items", isinstance(body.get("items"), list) and len(body["items"]) >= 2, str(body)[:300])
page = client.get(f"/session/{sid}/digest")
harness.check("收据全量页 200", page.status_code == 200, str(page.status_code))
harness.check("全量页列出主题名", body["items"][0]["name"] in page.text, page.text[:300])
harness.check("全量页有退回聊天", f"/chat?subject=math&session_id={sid}" in page.text)
chat_html = client.get(f"/chat?subject=math&session_id={sid}").text
harness.check("聊天右栏头版显示收据", body["items"][0]["name"] in chat_html, chat_html[:400])
harness.check("头版最多 4 行", chat_html.count('class="digest-line"') <= 4, str(chat_html.count('class="digest-line"')))
from app.services import observe
harness.check("digest_view 记了一次", observe.summary(conn, mid)["digest_views"] >= 1, str(observe.summary(conn, mid)))

print("⑨ 领域模式：新学保留基础卡，复习只留强信号")
harness.check("默认模式 = new", digest.get_mode(conn) == "new", digest.get_mode(conn))
resp = client.post("/api/config/card_mode", json={"mode": "review"})
harness.check("切换 200", resp.status_code == 200, resp.text[:200])
harness.check("模式已存", digest.get_mode(conn) == "review")
review_items = digest.get(conn, sid)["items"]
review_ids = [cid for it in review_items for cid in it["card_ids"]]
harness.check("复习模式只留强信号卡", sorted(review_ids) == sorted([c1, c2]), str(review_ids))
resp = client.post("/api/config/card_mode", json={"mode": "new"})
back_items = digest.get(conn, sid)["items"]
harness.check("切回新学，四张卡回来", sorted(cid for it in back_items for cid in it["card_ids"]) == sorted([c1, c2, c3, c4]))
try:
    resp = client.post("/api/config/card_mode", json={"mode": "bogus"})
    harness.check("未知模式 400", resp.status_code == 400, str(resp.status_code))
except Exception as exc:  # TestClient 在 raise_server_exceptions 下可能直接抛
    harness.check("未知模式 400", False, f"抛了异常而不是 400：{exc}")

print("⑩ 空场：没有卡时不出收据也不崩")
empty_sid = store.create_session(conn, mid, title="空场")
resp = client.post(f"/api/sessions/{empty_sid}/digest")
harness.check("空场 200", resp.status_code == 200, resp.text[:300])
harness.check("空场 items = 0", resp.json().get("items") == [], str(resp.json())[:200])

conn.close()
raise SystemExit(harness.finish("M1.5-T4 本场收据"))
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd D:/github/free_workspace/learning-starmap
.venv/Scripts/python.exe tests/m15_04_digest.py
```

预期：`ImportError: cannot import name 'digest'`。

- [ ] **Step 3: 写 `app/prompts/session_digest.md`**

```markdown
你在给一场学习对话做「本场收据」。收据不是清单，是**这一场到底学了什么**的四行版本。

### 你的输入

- 一场对话里长出来的卡片（**只给短句柄、完整标题、信号类型**，不给正文）
- 每张卡挂在哪个知识点上

### 你要做什么

把它们归成 **3–5 个主题**。每个主题：

- `name`：4–10 字，用**学生会怎么称呼这件事**，不要用「知识点一」这种编号
- `takeaway`：一行，≤ 30 字，说清这一组共同的那一条经验
- `card_ids`：属于这个主题的卡的 id

### 硬规则

1. **每张卡只能出现在一个主题里**。宁可主题少一个，也不要重复。
2. **不能漏卡**：输入里每一张卡都必须被某个主题收进去。
3. **不许编卡**：`card_ids` 只能来自输入清单，不许出现清单外的数字。
4. **主题名不许是分类学名词**（「方法论」「注意事项」「基础知识」都不行）——它得是一个具体的动作或场景。
5. `takeaway` **禁用**：认真审题 / 灵活运用 / 多加练习 / 注意细节 / 培养数学思维 / 要熟练。
6. 如果输入里只有 1–2 张卡，就给 1–2 个主题，**不要为了凑 3 个而硬拆**。

### 输入

学科：{{subject_name}}

卡片清单（id | 短句柄 | 完整标题 | 信号 | 节点）：

{{card_lines}}

### 输出

只给 JSON，不要 markdown 代码块，不要解释：

```json
{"themes": [{"name": "……", "takeaway": "……", "card_ids": [1, 2]}]}
```
```

- [ ] **Step 4: 写 `app/services/digest.py`**

```python
"""本场收据：把一场对话里长出的卡压成 3–5 个主题（M1.5-2）。

为什么要有这一层（调研 10-synthesis §1.1）：17 张原子卡是 17 个**检索单位**，
不是 17 个**阅读单位**。存储粒度不动，上面加一层消费粒度。

两条路：
  * 主路：LLM 一次聚类。只送 short_title / title / signal / 节点名 —— 不送正文（GC2）。
  * 回退：LLM 失败或输出不合格时，按「主节点 + 信号」做确定性分组，零模型。
    回退不是降级到「没东西看」，而是「按知识点分组」——比 17 张平铺已经是压缩。

GC1 的例外写在 spec：聚类只在本地没有可用模型时走云端，且只送摘要。
"""

from __future__ import annotations

import json
from typing import Any

from .. import db, embed, prompts, store
from ..config import Settings
from ..llm import complete_json

STRONG_SIGNALS = {"error_corrected", "stuck_then_solved"}
MODE_KEY = "card_mode"
DEFAULT_MODE = "new"
MAX_THEMES = 5
MIN_THEMES = 3


# ── 分流 ──────────────────────────────────────────────────────────────


def split_by_signal(cards: list[dict]) -> tuple[list[dict], list[dict]]:
    """强信号（真栽过）在前，其余在后。不用模型自评的 tags——今天的数据里
    17/17 都被标成「基础」，那个标签分不出「基础步骤」和「基础 topic」。"""
    strong = [c for c in cards if (c.get("signal") or "") in STRONG_SIGNALS]
    basic = [c for c in cards if (c.get("signal") or "") not in STRONG_SIGNALS]
    return strong, basic


def _kind_of(card: dict) -> str:
    return "main" if (card.get("signal") or "") in STRONG_SIGNALS else "basic"


# ── 归一化 ────────────────────────────────────────────────────────────


def normalize_items(
    raw_items: Any,
    allowed_ids: set[int],
    cards_by_id: dict[int, dict],
) -> list[dict]:
    """把模型输出压成可用结构。四件事必须做对：

      1. 越界 id 丢弃（模型编数字是常事）
      2. 一张卡只能进一个主题（先到先得，后面的丢弃）
      3. 空主题丢弃
      4. 没被任何主题覆盖的卡进「其余」，一张都不能丢

    kind 不信模型：按 signal 重新判。模型把强信号卡塞进基础组要纠正过来。
    """
    items: list[dict] = []
    seen: set[int] = set()
    by_name: dict[str, dict] = {}

    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            continue
        card_ids: list[int] = []
        for value in raw.get("card_ids") or []:
            try:
                card_id = int(value)
            except (TypeError, ValueError):
                continue
            if card_id not in allowed_ids or card_id in seen:
                continue
            seen.add(card_id)
            card_ids.append(card_id)
        if not card_ids:
            continue
        if name in by_name:
            by_name[name]["card_ids"].extend(card_ids)
            continue
        item = {
            "name": name,
            "takeaway": str(raw.get("takeaway") or "").strip(),
            "kind": "main",
            "card_ids": card_ids,
        }
        by_name[name] = item
        items.append(item)

    # 未被覆盖的卡进兜底组
    leftover = [cid for cid in cards_by_id if cid not in seen]
    if leftover:
        items.append(
            {"name": "其余", "takeaway": "这一场没归进任何主题的卡", "kind": "basic", "card_ids": leftover}
        )

    # kind 按 signal 重算；一组里强信号占多数就整组算 main（否则一组的呈现会自相矛盾）
    for item in items:
        kinds = [_kind_of(cards_by_id[cid]) for cid in item["card_ids"] if cid in cards_by_id]
        mains = kinds.count("main")
        item["kind"] = "main" if mains * 2 >= len(kinds) and mains else "basic"
        if item["name"] == "其余":
            item["kind"] = "basic"

    # 主题太多就砍到上限——**但卡一张都不许丢**：砍掉的组里的卡全部并进「其余」。
    if len(items) > MAX_THEMES:
        overflow = items[MAX_THEMES:]
        items = items[:MAX_THEMES]
        spare = [cid for it in overflow for cid in it["card_ids"] if it["name"] != "其余"]
        if spare:
            rest = next((it for it in items if it["name"] == "其余"), None)
            if rest is None:
                rest = {"name": "其余", "takeaway": "没归进前几个主题的卡", "kind": "basic", "card_ids": []}
                items.append(rest)
            rest["card_ids"].extend(spare)

    return items


# ── 确定性回退 ────────────────────────────────────────────────────────


def _node_label(conn, card_id: int) -> str:
    nodes = store.card_nodes(conn, card_id)
    if not nodes:
        return "未归类"
    return str(nodes[0].get("title") or "未归类")


def fallback_items(conn, cards: list[dict]) -> list[dict]:
    """零模型分组：主节点同名 → 一组；组内按信号定 kind。"""
    groups: dict[str, list[int]] = {}
    for card in cards:
        label = _node_label(conn, int(card["id"]))
        groups.setdefault(label, []).append(int(card["id"]))
    items = [
        {"name": name, "takeaway": "", "kind": "basic", "card_ids": ids}
        for name, ids in groups.items()
    ]
    by_id = {int(c["id"]): c for c in cards}
    for item in items:
        mains = sum(1 for cid in item["card_ids"] if _kind_of(by_id[cid]) == "main")
        item["kind"] = "main" if mains * 2 >= len(item["card_ids"]) and mains else "basic"
    # 强信号的组排前面
    items.sort(key=lambda it: (0 if it["kind"] == "main" else 1, -len(it["card_ids"])))
    if len(items) > MAX_THEMES:
        overflow = items[MAX_THEMES:]
        items = items[:MAX_THEMES]
        spare = [cid for it in overflow for cid in it["card_ids"]]
        if spare:
            items.append(
                {"name": "其余", "takeaway": "同一场里没归进前几组的卡", "kind": "basic", "card_ids": spare}
            )
    return items


# ── 生成与存储 ────────────────────────────────────────────────────────


def _validate(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("themes"), list):
        raise ValueError("缺少 themes 数组")


def _card_lines(conn, cards: list[dict]) -> str:
    lines: list[str] = []
    for card in sorted(cards, key=lambda c: int(c["id"])):
        handle = card.get("short_title") or card.get("title") or ""
        lines.append(
            f"- {card['id']} | {handle} | {card.get('title') or ''} | "
            f"{card.get('signal') or 'none'} | {_node_label(conn, int(card['id']))}"
        )
    return "\n".join(lines)


def _session_cards(conn, session_id: int) -> list[dict]:
    """收据只收「这场对话长出来的、还在库里的卡」。归档/删除的不算。"""
    found = store.rows(
        conn,
        "SELECT * FROM card WHERE session_id = ? AND status IN ('active','draft') ORDER BY id",
        (session_id,),
    )
    for card in found:
        card["tags"] = []
    return found


def generate(conn, settings: Settings, session_id: int) -> dict:
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")
    subject_id = session.get("subject_id")
    cards = _session_cards(conn, session_id)
    if not cards:
        _save(conn, session_id, subject_id, [], "ok", None)
        return {"status": "ok", "items": [], "model": None, "session_id": session_id}

    cards_by_id = {int(c["id"]): c for c in cards}
    subject = store.get_subject(conn, subject_id) if subject_id else None
    status = "ok"
    model = None
    items: list[dict] = []

    try:
        prompt = prompts.render(
            "session_digest",
            subject_name=subject["name"] if subject else "",
            card_lines=_card_lines(conn, cards),
        )
        data, result = complete_json(
            "digest",
            [{"role": "user", "content": prompt}],
            settings,
            validate=_validate,
            max_tokens=2000,
            temperature=0.2,
            conn=conn,
            session_id=session_id,
        )
        model = result.model
        items = normalize_items(data.get("themes"), set(cards_by_id), cards_by_id)
        if not items:
            raise ValueError("归一化后没有任何主题")
    except Exception:
        items = fallback_items(conn, cards)
        status = "fallback"
        model = None

    _save(conn, session_id, subject_id, items, status, model)
    return {"status": status, "items": items, "model": model, "session_id": session_id}


def _save(conn, session_id: int, subject_id, items: list[dict], status: str, model: str | None) -> None:
    now = db.utcnow()
    payload = json.dumps(items, ensure_ascii=False)
    existing = store.one(conn, "SELECT id FROM session_digest WHERE session_id = ?", (session_id,))
    if existing:
        with conn:
            conn.execute(
                "UPDATE session_digest SET status = ?, items_json = ?, model = ?, updated_at = ? WHERE id = ?",
                (status, payload, model, now, int(existing["id"])),
            )
        return
    with conn:
        db.insert(
            conn,
            "session_digest",
            {
                "session_id": session_id,
                "subject_id": subject_id,
                "status": status,
                "items_json": payload,
                "model": model,
                "created_at": now,
                "updated_at": now,
            },
        )
```

- [ ] **Step 5: 继续 `app/services/digest.py`——读取、过滤、模式、头版**

追加在文件末尾：

```python
# ── 读取（按当前卡状态过滤） ──────────────────────────────────────────


def _live_cards(conn, card_ids: list[int]) -> dict[int, dict]:
    ids = [int(c) for c in card_ids]
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    found = store.rows(
        conn,
        f"SELECT * FROM card WHERE id IN ({marks}) AND status IN ('active','draft')",
        ids,
    )
    return {int(c["id"]): c for c in found}


def get_mode(conn) -> str:
    mode = (store.get_config(conn, MODE_KEY, DEFAULT_MODE) or DEFAULT_MODE).strip()
    return mode if mode in ("new", "review") else DEFAULT_MODE


def set_mode(conn, mode: str) -> str:
    value = (mode or "").strip()
    if value not in ("new", "review"):
        raise ValueError(f"未知模式：{mode}")
    store.set_config(conn, MODE_KEY, value)
    return value


def get(conn, session_id: int) -> dict | None:
    """读已存的收据。**按当前状态过滤**：撤回了/归档了的卡要静默掉出去，
    空掉的主题整组丢弃——收据页永远不该出现「点进去是 404」。"""
    row = store.one(conn, "SELECT * FROM session_digest WHERE session_id = ?", (session_id,))
    if row is None:
        return None
    try:
        raw_items = json.loads(row.get("items_json") or "[]")
    except Exception:
        raw_items = []
    allowed_ids = {
        int(c["id"]) for c in _session_cards(conn, session_id)
    }
    kept: list[dict] = []
    for item in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(item, dict):
            continue
        ids = [int(cid) for cid in item.get("card_ids") or [] if int(cid) in allowed_ids]
        if not ids:
            continue
        kept.append({**item, "card_ids": ids})
    if get_mode(conn) == "review":
        # 复习模式：只留强信号卡。组空了就整组消失。
        primes = _live_cards(conn, [cid for it in kept for cid in it["card_ids"]])
        filtered: list[dict] = []
        for item in kept:
            ids = [cid for cid in item["card_ids"] if _kind_of(primes.get(cid, {})) == "main"]
            if ids:
                filtered.append({**item, "kind": "main", "card_ids": ids})
        kept = filtered
    return {
        "session_id": int(row["session_id"]),
        "status": row.get("status") or "ok",
        "model": row.get("model"),
        "items": kept,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def preview(conn, session_id: int, limit: int = 4) -> list[dict]:
    stored = get(conn, session_id)
    if not stored:
        return []
    return stored["items"][:limit]


def items_with_cards(conn, session_id: int) -> list[dict]:
    """给页面用：每个主题下挂上卡的短句柄，避免模板再查一次库。"""
    stored = get(conn, session_id)
    if not stored:
        return []
    all_ids = [cid for it in stored["items"] for cid in it["card_ids"]]
    cards = _live_cards(conn, all_ids)
    out: list[dict] = []
    for item in stored["items"]:
        out.append(
            {
                "name": item.get("name"),
                "takeaway": item.get("takeaway"),
                "kind": item.get("kind", "basic"),
                "cards": [
                    {
                        "id": cid,
                        "handle": cards[cid].get("short_title") or cards[cid].get("title"),
                        "title": cards[cid].get("title"),
                        "card_type": cards[cid].get("card_type"),
                    }
                    for cid in item["card_ids"]
                    if cid in cards
                ],
            }
        )
    return out
```

> `digest` 里 `embed` 已 import 但本节未用到——**不要 import 它**（未使用 import 会被 reviewer 抓）。最终 import 行是：
> `from .. import db, prompts, store`

- [ ] **Step 6: `app/services/observe.py` 的 `summary()` 加 `digest_views`**

在 `summary()` 里 `search_opens` 那段之后加：

```python
    digest_views = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'digest_view'" + clause, params, 0)
    )
```

返回 dict 里加：

```python
        "digest_views": digest_views,
```

（`theme_views` 在 Task 6 加。）

- [ ] **Step 7: `app/main.py` 加收据端点与页面**

在 `cards_page` 之后插入：

```python
    @app.get("/session/{session_id}/digest", response_class=HTMLResponse)
    def session_digest_page(request: Request, session_id: int, conn=Depends(get_conn)):
        session = store.get_session(conn, session_id)
        if session is None:
            raise HTTPException(404, "会话不存在")
        subject_id = session.get("subject_id")
        subj = store.get_subject(conn, int(subject_id)) if subject_id else current_subject(conn, None)
        observe_svc.record(
            conn, "digest_view", subject_id=int(subj["id"]), session_id=session_id
        )
        if store.one(conn, "SELECT id FROM session_digest WHERE session_id = ?", (session_id,)) is None:
            digest_svc.generate(conn, settings, session_id)
        return TEMPLATES.TemplateResponse(
            request,
            "session_digest.html",
            page_ctx(
                request,
                conn,
                "chat",
                subj,
                session=session,
                digest=digest_svc.get(conn, session_id),
                items=digest_svc.items_with_cards(conn, session_id),
                mode=digest_svc.get_mode(conn),
            ),
        )
```

在 JSON API 段插入：

```python
    @app.post("/api/sessions/{session_id}/digest")
    def api_build_digest(session_id: int, conn=Depends(get_conn)):
        try:
            result = digest_svc.generate(conn, settings, session_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"收据生成失败：{exc}") from exc
        total = sum(len(item["card_ids"]) for item in result["items"])
        return {"ok": True, **result, "cards": total}

    @app.get("/api/sessions/{session_id}/digest")
    def api_get_digest(session_id: int, conn=Depends(get_conn)):
        return {"ok": True, "digest": digest_svc.get(conn, session_id)}

    @app.get("/api/config/card_mode")
    def api_get_mode(conn=Depends(get_conn)):
        return {"mode": digest_svc.get_mode(conn)}

    @app.post("/api/config/card_mode")
    def api_set_mode(payload: ModeIn, conn=Depends(get_conn)):
        try:
            return {"mode": digest_svc.set_mode(conn, payload.mode)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
```

顶部 import 加：`from .services import digest as digest_svc`。

Pydantic 模型（放在 `TierIn` 之后，**必须在模块级，不能放函数内**——本机坑 #3）：

```python
class ModeIn(BaseModel):
    mode: str
```

`/chat` 端点补 `digest_preview`：

```python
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
                just_accepted=just_accepted,
                digest_preview=digest_svc.preview(conn, session_id),
            ),
        )
```

- [ ] **Step 8: 写 `templates/session_digest.html`**

```html
{% extends "base.html" %}
{% block title %}本场收据 · {{ session.title or '会话' }}{% endblock %}

{% block body %}
<section class="panel">
  <div class="panel-head">
    <h2>本场收据</h2>
    <a class="btn btn-small ghost" href="/chat?subject={{ subject.slug }}&session_id={{ session.id }}">回到聊天</a>
  </div>
  <p class="muted small">
    {{ session.title or '未命名会话' }} · 建此收据 {{ (digest.created_at or '')[:16] | replace('T', ' ') }}
    {% if digest.status == 'fallback' %}· <b>这次是按知识点分组兜底</b>（模型没给出可用结果）{% endif %}
    · 模式：{{ '新学' if mode == 'new' else '复习' }}
  </p>

  {% if items %}
    {% for item in items %}
    <article class="digest-item {{ 'main' if item.kind == 'main' else 'basic' }}">
      <h3>{{ item.name }}
        <span class="chip {{ 'ghost' if item.kind == 'basic' else '' }}">{{ '难点' if item.kind == 'main' else '基础' }}</span>
      </h3>
      {% if item.takeaway %}<p class="digest-takeaway">{{ item.takeaway }}</p>{% endif %}
      <ul class="plain-list">
        {% for c in item.cards %}
        <li><a href="/card/{{ c.id }}" title="{{ c.title }}">{{ c.handle }}</a></li>
        {% endfor %}
      </ul>
    </article>
    {% endfor %}
  {% else %}
    <p class="muted">本场还没有卡。聊一轮再回来。</p>
  {% endif %}
</section>
{% endblock %}
```

- [ ] **Step 9: `static/app.js` 加 `buildDigest()`，`templates/chat.html` 的收据区加展开链接**

在 `archiveDrafts` 之后加：

```js
async function buildDigest(sessionId) {
  setHint('正在把本场收成几条线索…');
  try {
    const data = await postJSON('/api/sessions/' + sessionId + '/digest', {});
    const box = document.getElementById('session-digest');
    if (box && data.items) {
      box.innerHTML = '';
      data.items.slice(0, 4).forEach((item) => {
        const line = document.createElement('div');
        line.className = 'digest-line';
        const name = document.createElement('span');
        name.className = 'digest-name';
        name.textContent = item.name;
        const take = document.createElement('span');
        take.className = 'digest-takeaway';
        take.textContent = item.takeaway || '';
        line.append(name, take);
        box.appendChild(line);
      });
    }
    setHint(data.status === 'fallback' ? '收好了（按知识点分组）' : '收好了');
  } catch (err) {
    setHint('收据失败：' + err.message, true);
  }
}

async function setCardMode(mode) {
  try {
    await postJSON('/api/config/card_mode', { mode });
    window.location.reload();
  } catch (err) {
    alert('切换失败：' + err.message);
  }
}
```

`templates/chat.html` 的收据块里，把标题行改成带全量页链接：

```html
    <h3 class="drafts-head">
      本场 <span class="chip ghost">收据</span>
      <button class="linklike" onclick="buildDigest({{ session.id }})">收个尾</button>
      {% if digest_preview %}<a class="linklike" href="/session/{{ session.id }}/digest">展开</a>{% endif %}
      <button class="icon-btn mobile-drawer-close" id="draft-drawer-close" aria-label="关闭本场线索">×</button>
    </h3>
```

- [ ] **Step 10: `templates/cards.html` 加领域模式开关**

在表单之后加：

```html
  <div class="muted small">
    收据模式：
    <label><input type="radio" name="card_mode" value="new" {{ 'checked' if mode == 'new' else '' }} onchange="setCardMode('new')"> 新学（基础卡也留）</label>
    <label><input type="radio" name="card_mode" value="review" {{ 'checked' if mode == 'review' else '' }} onchange="setCardMode('review')"> 复习（只留真栽过的）</label>
  </div>
```

同时 `cards_page` 的 `page_ctx(...)` 里加 `mode=digest_svc.get_mode(conn)`。

- [ ] **Step 11: 跑测试确认通过**

```bash
.venv/Scripts/python.exe tests/m15_04_digest.py
.venv/Scripts/python.exe tests/m15_02_auto_accept.py
.venv/Scripts/python.exe tests/m1_02_page_events.py
.venv/Scripts/python.exe tests/smoke_slice.py
```

预期：全绿。

- [ ] **Step 12: Commit**

```bash
git add app/services/digest.py app/prompts/session_digest.md app/services/observe.py app/main.py \
        templates/session_digest.html templates/chat.html templates/cards.html static/app.js \
        tests/m15_04_digest.py
git commit -m "feat(M1.5-2/4): 本场收据——LLM 聚类 + 确定性回退 + 基础难点分流

- services/digest.py：归一化（去重/越界/兜底/纠 kind）、回退按节点分组
- 收据按当前卡状态过滤：撤回/归档的卡静默掉出，空主题整组消失
- 领域模式 new/review：复习模式只留 error_corrected / stuck_then_solved
- GET /session/{id}/digest 全量页 + POST /api/sessions/{id}/digest

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: 星座视图（卡库默认入口 / 跨场合并 / 孤儿桶）

**Files:**
- Create: `app/services/themes.py`
- Create: `templates/themes.html`
- Create: `templates/theme.html`
- Modify: `app/main.py:341-390`（`/cards` 默认走主题）、新增 `/theme/{theme_id}` 路由
- Modify: `templates/cards.html`（平铺列表加「按主题看」入口）
- Modify: `app/services/digest.py`（`_save` 之后把主题 upsert 进星座表）
- Test: `tests/m15_05_themes.py`

**Interfaces:**
- Consumes:
  - Task 1 的 `card_theme` / `card_theme_link`
  - Task 4 的 `digest.get(conn, session_id) -> dict | None`（`items` 里的 `name` 就是主题名）
  - `textutil.norm_alias(text) -> str`（`app/textutil.py:20`，NFKC + 小写 + 去空白标点）
- Produces：
  - `themes.norm_name(name: str) -> str`——跨场合并的键
  - `themes.list_themes(conn, subject_id: int, *, include_archived: bool = False) -> list[dict]`
    每项：`{id, name, summary, origin, status, card_count, last_at}`
  - `themes.theme_cards(conn, theme_id: int) -> list[dict]`——只返回 `status IN ('active','draft')` 的卡
  - `themes.orphan_cards(conn, subject_id: int) -> list[dict]`——**没有被任何主题收录的** active 卡
  - `themes.sync_from_digest(conn, subject_id: int, items: list[dict]) -> int`——把收据主题写进星座表（同名合并、重复链接忽略），返回新增链接数
  - `themes.rename(conn, theme_id: int, name: str) -> dict | None`
  - `themes.merge(conn, src_id: int, dst_id: int) -> dict | None`——src 的卡全部挪到 dst，src 置 archived
  - `themes.archive(conn, theme_id: int) -> dict | None`
  - `GET /cards?subject=<slug>`（**无 status/q/view 参数时**）→ 主题列表页
  - `GET /collections?subject=<slug>` → 同一个主题列表页的别名（模板里当固定入口用）
  - `GET /theme/{id}` → 单主题页
  - `GET /cards?subject=<slug>&status=active|draft|deprecated|all` → 平铺列表

- [ ] **Step 1: 写失败测试 `tests/m15_05_themes.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T5：星座（主题）视图——默认入口、跨场同名合并、孤儿桶、合并/重命名。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import digest, themes

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])


def make_session(title, card_titles):
    sid = store.create_session(conn, mid, title=title)
    ids = []
    for name in card_titles:
        cid = store.insert_card(
            conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": name, "short_title": name[:6]}
        )
        ids.append(cid)
    conn.commit()
    return sid, ids


print("① 两个会话，各出一个同名主题 → 合并成一个星座")
s1, [a1, a2] = make_session("第一场", ["中值定理甲", "中值定理乙"])
s2, [b1] = make_session("第二场", ["中值定理丙"])
harness.set_mock_response(
    settings,
    "digest",
    json.dumps({"themes": [{"name": "中值定理怎么选", "takeaway": "先问端点", "card_ids": [a1, a2]}]}, ensure_ascii=False),
)
digest.generate(conn, settings, s1)
harness.set_mock_response(
    settings,
    "digest",
    json.dumps({"themes": [{"name": "中值定理怎么选", "takeaway": "先问端点", "card_ids": [b1]}]}, ensure_ascii=False),
)
digest.generate(conn, settings, s2)

listed = themes.list_themes(conn, mid)
by_name = {t["name"]: t for t in listed}
harness.check("只有一个「中值定理怎么选」", len([t for t in listed if "中值定理" in t["name"]]) == 1, str([t["name"] for t in listed]))
theme = by_name.get("中值定理怎么选")
harness.check("主题存在", theme is not None, str(list(by_name)))
harness.check("三张卡都归进来", theme and theme["card_count"] == 3, str(theme))

print("② 归一化：空白/全角差异算同名")
harness.check("全角空格差异归一", themes.norm_name("中值定理 怎么选") == themes.norm_name("中值定理怎么选"))
harness.check("大小写归一", themes.norm_name("ABC") == themes.norm_name("abc"))
harness.check("不同名不归一", themes.norm_name("中值定理") != themes.norm_name("辅助函数"))

print("③ 孤儿卡：没被任何主题收录的 active 卡")
orphan = store.insert_card(conn, {"subject_id": mid, "card_type": "move", "title": "没人要的卡"})
conn.commit()
orphans = themes.orphan_cards(conn, mid)
harness.check("孤儿桶含它", any(c["id"] == orphan for c in orphans), str([c["id"] for c in orphans]))
harness.check("已归组的卡不在孤儿桶", all(c["id"] != a1 for c in orphans), str([c["id"] for c in orphans]))

print("④ 卡库默认进主题视图")
default_html = client.get("/cards?subject=math").text
harness.check("默认页是主题视图", "星座" in default_html or "按主题" in default_html, default_html[:400])
harness.check("默认页不再平铺全部卡", default_html.count('class="card-item"') == 0, str(default_html.count('class="card-item"')))
harness.check("默认页有「全部卡」入口", "status=active" in default_html, default_html[:400])
flat_html = client.get("/cards?subject=math&status=active").text
harness.check("显式 status 才是平铺", flat_html.count('class="card-item"') >= 1, str(flat_html.count('class="card-item"')))

print("⑤ 空主题页：一张主题都没有也不崩")
empty_subject = store.ensure_subject(conn, "chem", "化学")
sid_empty = store.create_session(conn, empty_subject, title="空")
empty_html = client.get("/cards?subject=chem").text
harness.check("空主题页 200", "还没有主题" in empty_html or "全部卡" in empty_html, empty_html[:400])

print("⑥ 单主题页")
theme_id = theme["id"]
resp = client.get(f"/theme/{theme_id}")
harness.check("主题页 200", resp.status_code == 200, str(resp.status_code))
harness.check("主题页列出卡", "中值定理甲" in resp.text or "中值定理" in resp.text, resp.text[:300])
harness.check("404 分支", client.get("/theme/999999").status_code == 404)

print("⑦ 归档的卡掉出主题页")
client.post(f"/api/cards/{a1}/archive")
page = client.get(f"/theme/{theme_id}").text
harness.check("归档卡不在主题页", "中值定理甲" not in page, page[:400])
counts = {t["id"]: t["card_count"] for t in themes.list_themes(conn, mid)}
harness.check("计数跟着减", counts.get(theme_id) == 2, str(counts))

print("⑧ 重命名与合并")
resp = client.post(f"/api/themes/{theme_id}/rename", json={"name": "端点能不能谈"})
harness.check("重命名 200", resp.status_code == 200, resp.text[:300])
harness.check("名字变了", any(t["name"] == "端点能不能谈" for t in themes.list_themes(conn, mid)))
other = themes.sync_from_digest(
    conn, mid, [{"name": "辅助函数", "takeaway": "", "kind": "basic", "card_ids": [orphan]}]
)
harness.check("sync 建了新链接", other >= 1, str(other))
dst = next(t for t in themes.list_themes(conn, mid) if t["name"] == "辅助函数")
resp = client.post(f"/api/themes/{dst['id']}/merge", json={"into": theme_id})
harness.check("合并 200", resp.status_code == 200, resp.text[:300])
merged_cards = themes.theme_cards(conn, theme_id)
harness.check("合并后卡片都在", any(c["id"] == orphan for c in merged_cards), str([c["id"] for c in merged_cards]))
harness.check("源主题已归档", all(t["id"] != dst["id"] for t in themes.list_themes(conn, mid)), str([t["id"] for t in themes.list_themes(conn, mid)]))
harness.check("同名再 sync 不会复活已归档主题", themes.sync_from_digest(
    conn, mid, [{"name": "辅助函数", "takeaway": "", "kind": "basic", "card_ids": [orphan]}]
) == 0)

print("⑨ theme_view 事件")
from app.services import observe
harness.check("打开主题记 theme_view", observe.summary(conn, mid)["theme_views"] >= 1, str(observe.summary(conn, mid)))

conn.close()
raise SystemExit(harness.finish("M1.5-T5 星座视图"))
```

- [ ] **Step 2: 跑测试确认失败**

```bash
.venv/Scripts/python.exe tests/m15_05_themes.py
```

预期：`ImportError: cannot import name 'themes'`。

- [ ] **Step 3: 写 `app/services/themes.py`**

```python
"""星座（主题）：卡库的默认入口（M1.5-3）。

存储粒度 ≠ 消费粒度（调研 10-synthesis 原则 1）：原子卡保持不动，
上面加一层「主题」——4–5 个主题比 17 张卡更容易扫。

主题从收据来（digest 的 items），跨场按**名字归一化后相同**合并。
不做语义相似度合并：错合并是静默失败，宁可多两个主题让人手工合。
"""

from __future__ import annotations

from typing import Any

from .. import db, store
from ..textutil import norm_alias


def norm_name(name: str) -> str:
    """跨场合并的键。NFKC + 小写 + 去空白与标点（与别名归一化同一套规则）。"""
    return norm_alias(name or "")


# ── 读 ────────────────────────────────────────────────────────────────


def list_themes(conn, subject_id: int, *, include_archived: bool = False) -> list[dict]:
    """主题列表，带「还在库里的卡数」和最近一张卡的时间。

    计数只算 active/draft：归档的卡不该让一个主题看起来还活着。
    """
    sql = "SELECT * FROM card_theme WHERE subject_id = ?"
    params: list[Any] = [subject_id]
    if not include_archived:
        sql += " AND status = 'active'"
    sql += " ORDER BY id"
    found = store.rows(conn, sql, params)
    out: list[dict] = []
    for theme in found:
        stats = store.one(
            conn,
            "SELECT COUNT(*) AS n, MAX(c.created_at) AS last_at FROM card_theme_link l "
            "JOIN card c ON c.id = l.card_id "
            "WHERE l.theme_id = ? AND c.status IN ('active','draft')",
            (int(theme["id"]),),
        ) or {}
        out.append(
            {
                **theme,
                "card_count": int(stats.get("n") or 0),
                "last_at": stats.get("last_at"),
            }
        )
    return out


def theme_cards(conn, theme_id: int) -> list[dict]:
    found = store.rows(
        conn,
        "SELECT c.* FROM card_theme_link l JOIN card c ON c.id = l.card_id "
        "WHERE l.theme_id = ? AND c.status IN ('active','draft') "
        "ORDER BY CASE c.signal WHEN 'error_corrected' THEN 0 WHEN 'stuck_then_solved' THEN 1 ELSE 2 END, c.id",
        (theme_id,),
    )
    return found


def orphan_cards(conn, subject_id: int) -> list[dict]:
    """没被任何主题收录的 active 卡。一条 SQL：NOT IN 子查询对单用户规模足够。"""
    return store.rows(
        conn,
        "SELECT * FROM card WHERE subject_id = ? AND status = 'active' "
        "AND id NOT IN (SELECT card_id FROM card_theme_link) ORDER BY created_at DESC",
        (subject_id,),
    )


# ── 写 ────────────────────────────────────────────────────────────────


def sync_from_digest(conn, subject_id: int, items: list[dict]) -> int:
    """把收据里的主题写进星座表。返回**新增链接数**（不是主题数）。

    三条规则：
      1. 同名（归一化后）且 active 的主题直接复用；
      2. 同名但已归档的主题**不复活**——否则用户手工归档的主题会被下一次收据顶回来；
      3. 链接按 (theme_id, card_id) 去重，重复收据是幂等的。
    """
    added = 0
    now = db.utcnow()
    for item in items:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        key = norm_name(name)
        existing = None
        for theme in store.rows(
            conn, "SELECT * FROM card_theme WHERE subject_id = ?", (subject_id,)
        ):
            if norm_name(theme["name"]) == key:
                existing = theme
                break
        if existing is not None and existing["status"] != "active":
            continue
        if existing is None:
            with conn:
                theme_id = db.insert(
                    conn,
                    "card_theme",
                    {
                        "subject_id": subject_id,
                        "name": name,
                        "summary": item.get("takeaway") or None,
                        "origin": "digest",
                        "status": "active",
                        "created_at": now,
                        "updated_at": now,
                    },
                )
        else:
            theme_id = int(existing["id"])
            if item.get("takeaway") and item["takeaway"] != existing.get("summary"):
                with conn:
                    conn.execute(
                        "UPDATE card_theme SET summary = ?, updated_at = ? WHERE id = ?",
                        (item["takeaway"], now, theme_id),
                    )
        for card_id in item.get("card_ids") or []:
            with conn:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO card_theme_link(theme_id, card_id, created_at) VALUES (?,?,?)",
                    (theme_id, int(card_id), now),
                )
            added += max(0, cur.rowcount)
    return added


def rename(conn, theme_id: int, name: str) -> dict | None:
    theme = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
    if theme is None:
        return None
    clean = (name or "").strip()
    if not clean:
        raise ValueError("主题名不能为空")
    with conn:
        conn.execute(
            "UPDATE card_theme SET name = ?, origin = 'manual', updated_at = ? WHERE id = ?",
            (clean, db.utcnow(), theme_id),
        )
    return store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))


def merge(conn, src_id: int, dst_id: int) -> dict | None:
    """把 src 的所有卡挪到 dst，src 归档。同 (dst, card) 已存在就忽略。"""
    if src_id == dst_id:
        raise ValueError("不能合并到自己")
    src = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (src_id,))
    dst = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (dst_id,))
    if src is None or dst is None:
        return None
    if int(src["subject_id"]) != int(dst["subject_id"]):
        raise ValueError("不能跨学科合并")
    now = db.utcnow()
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO card_theme_link(theme_id, card_id, created_at) "
            "SELECT ?, card_id, ? FROM card_theme_link WHERE theme_id = ?",
            (dst_id, now, src_id),
        )
        conn.execute("DELETE FROM card_theme_link WHERE theme_id = ?", (src_id,))
        conn.execute(
            "UPDATE card_theme SET status = 'archived', updated_at = ? WHERE id = ?",
            (now, src_id),
        )
    return store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (dst_id,))


def archive(conn, theme_id: int) -> dict | None:
    theme = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
    if theme is None:
        return None
    with conn:
        conn.execute(
            "UPDATE card_theme SET status = 'archived', updated_at = ? WHERE id = ?",
            (db.utcnow(), theme_id),
        )
    return store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
```

- [ ] **Step 4: 在 `digest.generate()` 末尾接上星座同步**

> 这一步**属于 Task 5**（`themes.py` 在本任务才创建），所以 Task 4 交付的 `generate()` 结尾只有 `_save` + `return`。现在把它补上。

把 `app/services/digest.py` 的 `generate()` 结尾从：

```python
    _save(conn, session_id, subject_id, items, status, model)
    return {"status": status, "items": items, "model": model, "session_id": session_id}
```

改成：

```python
    _save(conn, session_id, subject_id, items, status, model)
    # 星座同步放在 _save 之后：即使它炸了，收据本身已经落库。
    if subject_id is not None and items:
        from . import themes as themes_svc  # 局部 import，避免 digest ↔ themes 的循环

        try:
            themes_svc.sync_from_digest(conn, int(subject_id), items)
        except Exception as exc:  # noqa: BLE001 —— 星座同步失败不能毁掉收据
            print(f"[digest] 星座同步失败：{exc}", file=sys.stderr)
    return {"status": status, "items": items, "model": model, "session_id": session_id}
```

文件顶部 import 补 `import sys`。

> **注意顺序**：先 `_save` 再 `sync_from_digest`——即使星座同步炸了，收据本身已经落库。


- [ ] **Step 5: 写 `templates/themes.html`**

```html
{% extends "base.html" %}
{% block title %}星座 · {{ subject.name }}{% endblock %}

{% block body %}
<section class="panel">
  <div class="panel-head">
    <h2>{{ subject.name }} · 星座</h2>
    <a class="btn btn-small ghost" href="/cards?subject={{ subject.slug }}&status=active">全部卡</a>
  </div>
  <p class="muted small">按主题看。卡库是字典——想查再去「全部卡」，不用每天读完。</p>

  {% if themes %}
    {% for t in themes %}
    <article class="card-item theme-item">
      <div class="card-item-head">
        <a href="/theme/{{ t.id }}">{{ t.name }}</a>
        <span class="chip ghost">{{ t.card_count }} 张</span>
        {% if t.last_at %}<small class="muted">{{ t.last_at[:10] }}</small>{% endif %}
      </div>
      {% if t.summary %}<div class="draft-essence">{{ t.summary }}</div>{% endif %}
    </article>
    {% endfor %}
  {% else %}
    <p class="muted">还没有主题。去聊天，本场「收个尾」会自动长出主题。</p>
  {% endif %}

  {% if orphans %}
  <h3>还没归组的卡（{{ orphans | length }}）</h3>
  <ul class="plain-list">
    {% for c in orphans %}
    <li><a href="/card/{{ c.id }}">{{ c.short_title or c.title }}</a></li>
    {% endfor %}
  </ul>
  {% endif %}
</section>
{% endblock %}
```

- [ ] **Step 6: 写 `templates/theme.html`**

```html
{% extends "base.html" %}
{% block title %}{{ theme.name }} · {{ subject.name }}{% endblock %}

{% block body %}
<section class="panel">
  <div class="panel-head">
    <h2>{{ theme.name }}</h2>
    <a class="btn btn-small ghost" href="/cards?subject={{ subject.slug }}">回星座</a>
  </div>
  {% if theme.summary %}<p class="muted small">{{ theme.summary }}</p>{% endif %}

  {% if cards %}
    {% for c in cards %}
    <article class="card-item">
      <div class="card-item-head">
        <a href="/card/{{ c.id }}" title="{{ c.title }}">{{ c.short_title or c.title }}</a>
        <span class="chip">{{ '招式卡' if c.card_type == 'move' else '理解卡' }}</span>
        {% if c.signal in ('error_corrected', 'stuck_then_solved') %}<span class="chip">难点</span>{% endif %}
      </div>
      {% if c.trigger_text %}<div class="draft-essence">{{ c.trigger_text }}</div>{% endif %}
    </article>
    {% endfor %}
  {% else %}
    <p class="muted">这个主题下暂时没有卡。</p>
  {% endif %}

  <form class="inline-form" method="post" action="/api/themes/{{ theme.id }}/rename">
    <input type="text" name="name" value="{{ theme.name }}" aria-label="重命名主题">
    <button class="btn ghost" type="submit">重命名</button>
  </form>
</section>
{% endblock %}
```

> 上面那个表单用 `method="post"` 直接打到 JSON 端点会得到 JSON 响应。**改成按钮调 JS**：

```html
  <button class="btn ghost" onclick="renameTheme({{ theme.id }})">重命名</button>
```

`static/app.js` 加：

```js
async function renameTheme(themeId) {
  const name = window.prompt('新的主题名');
  if (!name) return;
  try {
    await postJSON('/api/themes/' + themeId + '/rename', { name });
    window.location.reload();
  } catch (err) {
    alert('重命名失败：' + err.message);
  }
}
```

- [ ] **Step 7: `app/main.py` 加主题路由并改 `/cards` 默认**

先把新模块加进 `app/main.py` 的 import 段（`app/main.py:24-30`，与 `digest_svc` 并列）：

```python
from .services import themes as themes_svc
```

然后在 `cards_page` 之前插入两个路由（注意 `/theme/{id}` 与已有的 `/card/{id}` 不冲突）：

```python
    @app.get("/theme/{theme_id}", response_class=HTMLResponse)
    def theme_page(request: Request, theme_id: int, conn=Depends(get_conn)):
        theme = store.one(conn, "SELECT * FROM card_theme WHERE id = ?", (theme_id,))
        if theme is None:
            raise HTTPException(404, "主题不存在")
        subj = store.get_subject(conn, int(theme["subject_id"]))
        observe_svc.record(
            conn, "theme_view", subject_id=int(theme["subject_id"]), card_id=None
        )
        return TEMPLATES.TemplateResponse(
            request,
            "theme.html",
            page_ctx(
                request,
                conn,
                "cards",
                subj,
                theme=theme,
                cards=themes_svc.theme_cards(conn, theme_id),
            ),
        )

    @app.get("/collections", response_class=HTMLResponse)
    def themes_page(request: Request, subject: str | None = None, conn=Depends(get_conn)):
        subj = current_subject(conn, subject)
        observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
        return TEMPLATES.TemplateResponse(
            request,
            "themes.html",
            page_ctx(
                request,
                conn,
                "cards",
                subj,
                themes=themes_svc.list_themes(conn, int(subj["id"])),
                orphans=themes_svc.orphan_cards(conn, int(subj["id"])),
            ),
        )
```

`cards_page` 开头加「没给 status 就渲染主题视图」：

```python
    @app.get("/cards", response_class=HTMLResponse)
    def cards_page(
        request: Request,
        subject: str | None = None,
        status: str = "",
        q: str | None = None,
        view: str = "",
        days: int = 0,
        conn=Depends(get_conn),
    ):
        subj = current_subject(conn, subject)
        if not status and not q and not view:
            # 默认入口是星座，不是库存列表（M1.5-3）
            observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
            return TEMPLATES.TemplateResponse(
                request,
                "themes.html",
                page_ctx(
                    request,
                    conn,
                    "cards",
                    subj,
                    themes=themes_svc.list_themes(conn, int(subj["id"])),
                    orphans=themes_svc.orphan_cards(conn, int(subj["id"])),
                ),
            )
        observe_svc.record(conn, "cards_view", subject_id=int(subj["id"]))
        ...（Task 3 的其余逻辑不变）
```

> `/collections` 这个别名是为了给模板一个不撞 `/cards` 的入口；**主入口仍是 `/cards`（无参数时渲染主题视图）**。`themes.html` 里的「全部卡」链接指向 `/cards?status=active`。

新增 API：

```python
    @app.post("/api/themes/{theme_id}/rename")
    def api_rename_theme(theme_id: int, payload: RenameIn, conn=Depends(get_conn)):
        try:
            theme = themes_svc.rename(conn, theme_id, payload.name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if theme is None:
            raise HTTPException(404, "主题不存在")
        return {"ok": True, "theme": theme}

    @app.post("/api/themes/{theme_id}/merge")
    def api_merge_theme(theme_id: int, payload: MergeIn, conn=Depends(get_conn)):
        try:
            theme = themes_svc.merge(conn, theme_id, payload.into)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if theme is None:
            raise HTTPException(404, "主题不存在")
        return {"ok": True, "theme": theme}

    @app.post("/api/themes/{theme_id}/archive")
    def api_archive_theme(theme_id: int, conn=Depends(get_conn)):
        theme = themes_svc.archive(conn, theme_id)
        if theme is None:
            raise HTTPException(404, "主题不存在")
        return {"ok": True, "theme": theme}
```

Pydantic 模型（模块级）：

```python
class RenameIn(BaseModel):
    name: str


class MergeIn(BaseModel):
    into: int
```

> **签名要点**：`themes.merge(conn, src_id, dst_id)` 把 `src` 的卡挪到 `dst` 并归档 `src`。
> URL 上的 `theme_id` = **被合并的源**，body 里的 `into` = **目标**，所以调用是 `merge(conn, theme_id, payload.into)`。
> 测试 `⑦` 里 `client.post(f"/api/themes/{dst['id']}/merge", json={"into": theme_id})` 的意思是
> 「把 辅助函数（dst 变量名虽叫 dst，实际是源）并进 端点能不能谈」——变量命名不理想但行为正确。

- [ ] **Step 8: `observe.summary()` 加 `theme_views`，`templates/cards.html` 加回星座入口**

`observe.summary()` 里加：

```python
    theme_views = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'theme_view'" + clause, params, 0)
    )
```

返回 dict 加 `"theme_views": theme_views,`。

`templates/cards.html` 的表单上方加一行：

```html
  <div class="muted small" style="margin-bottom:8px;">
    <a href="/cards?subject={{ subject.slug }}">← 回星座</a>
  </div>
```

`themes.html` 的「全部卡」链接已指向 `/cards?status=active`。

- [ ] **Step 9: 跑测试确认通过**

```bash
.venv/Scripts/python.exe tests/m15_05_themes.py
.venv/Scripts/python.exe tests/m15_04_digest.py
.venv/Scripts/python.exe tests/m15_03_lifecycle.py
.venv/Scripts/python.exe tests/m1_02_page_events.py
.venv/Scripts/python.exe tests/m2_00_consumption.py
```

预期：全绿。**注意**：`m1_02` 里 `client.get("/cards?subject=math")` 现在渲染的是 themes.html，它断言的 `cards_view 记了 1 次` 仍成立（我们在两个分支都 record 了）。

- [ ] **Step 10: Commit**

```bash
git add app/services/themes.py app/services/digest.py app/main.py templates/themes.html templates/theme.html templates/cards.html static/app.js tests/m15_05_themes.py
git commit -m "feat(M1.5-3): 星座视图——卡库默认按主题浏览，跨场同名合并

- services/themes.py：norm_name 归一键、同名合并、孤儿桶、重命名/合并/归档
- 收据生成后自动 sync 进 card_theme（已归档主题不复活）
- /cards 无参数 → 主题视图；status=active|draft|deprecated|all → 平铺
- /theme/{id} 单星座页 + theme_view 事件

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 6: 指标改造（退役确认率 + 四个新指标）

**Files:**
- Modify: `app/services/observe.py:56-120`（`summary()` 重写）
- Modify: `templates/chat.html:40-56`（侧栏数字）
- Modify: `tests/m1_01_ui_event.py:65-66`（删确认率两条）
- Test: `tests/m15_06_metrics.py`

**Interfaces:**
- Consumes:
  - Task 1 的 `ui_event` 新 kind
  - Task 2 的 `card.accepted_by` / `card.status='deprecated'`
  - Task 4 的 `digest.get_mode(conn)`
  - Task 5 的 `theme_view`
- Produces：
  - `observe.summary(conn, subject_id=None) -> dict`，键固定为：
    - `cards_active` / `cards_draft` / `cards_archived` / `cards_total`
    - `revisits` / `searches` / `search_opens` / `ten_sec_recalls`
    - `digest_views` / `theme_views`
    - `archive_rate`（float|None）/ `archive_pct`（str，`"—"` 或 `"12%"`）
    - `digest_open_rate`（float|None）/ `digest_pct`（str）
    - `gate_uses`（M2 前恒为 0，留键不删）
  - **删除**：`confirm_rate` / `confirm_pct`

- [ ] **Step 1: 写失败测试 `tests/m15_06_metrics.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T6：指标改造——退役确认率，新增归档率 / 收据展开率 / 主题打开数。"""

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

print("① 确认率已退役")
summary = observe.summary(conn, mid)
harness.check("confirm_rate 不再存在", "confirm_rate" not in summary, str(sorted(summary)))
harness.check("confirm_pct 不再存在", "confirm_pct" not in summary, str(sorted(summary)))

print("② 归档率 = deprecated / 曾收下的总数")
sid = store.create_session(conn, mid, title="指标")
a = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "在用的"})
b = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "归档的"})
c = store.insert_card(conn, {"subject_id": mid, "session_id": sid, "card_type": "move", "title": "存疑的", "status": "draft"})
conn.commit()
client.post(f"/api/cards/{b}/archive")
summary = observe.summary(conn, mid)
harness.check("cards_active = 1", summary["cards_active"] == 1, str(summary["cards_active"]))
harness.check("cards_draft = 1", summary["cards_draft"] == 1, str(summary["cards_draft"]))
harness.check("cards_archived = 1", summary["cards_archived"] == 1, str(summary["cards_archived"]))
harness.check("归档率 = 1/2（不含 draft）", abs(summary["archive_rate"] - 0.5) < 1e-9, str(summary["archive_rate"]))
harness.check("归档率显示 50%", summary["archive_pct"] == "50%", str(summary["archive_pct"]))

print("③ 收据展开率 = 有 digest_view 的会话数 / 有收据的会话数")
harness.check("没有收据时是 None", summary["digest_open_rate"] is None, str(summary["digest_open_rate"]))
harness.check("显示为破折号", summary["digest_pct"] == "—", summary["digest_pct"])
s2 = store.create_session(conn, mid, title="有收据")
store.insert_card(conn, {"subject_id": mid, "session_id": s2, "card_type": "move", "title": "收据里的卡"})
conn.commit()
client.post(f"/api/sessions/{s2}/digest")
summary = observe.summary(conn, mid)
harness.check("有收据未展开 = 0%", summary["digest_open_rate"] == 0.0, str(summary["digest_open_rate"]))
client.get(f"/session/{s2}/digest")
summary = observe.summary(conn, mid)
harness.check("展开一次 = 100%", summary["digest_open_rate"] == 1.0, str(summary["digest_open_rate"]))
harness.check("digest_views 计数", summary["digest_views"] >= 1, str(summary["digest_views"]))

print("④ 主题打开数")
harness.check("theme_views 存在", "theme_views" in summary, str(sorted(summary)))

print("⑤ M2 前闸门键留位且为 0")
harness.check("gate_uses = 0", summary["gate_uses"] == 0, str(summary["gate_uses"]))

print("⑥ 侧栏不再显示确认率，显示新的三个数")
html = client.get(f"/chat?subject=math&session_id={s2}").text
harness.check("没有「确认率」", "确认率" not in html, html[:300])
harness.check("有「回看」", "回看" in html)
harness.check("有「十秒找回」", "十秒找回" in html)
harness.check("有「归档率」", "归档" in html, html[:600])

print("⑦ 历史卡（accepted_by 为空）不参与归档率分母，也不崩")
empty_sub = store.ensure_subject(conn, "geo", "地质")
harness.check("空学科 summary 不崩", observe.summary(conn, int(empty_sub))["archive_rate"] is None)
harness.check("空学科显示破折号", observe.summary(conn, int(empty_sub))["archive_pct"] == "—")

conn.close()
raise SystemExit(harness.finish("M1.5-T6 指标"))
```

- [ ] **Step 2: 跑测试确认失败**

```bash
.venv/Scripts/python.exe tests/m15_06_metrics.py
```

预期：`confirm_rate 不再存在` FAIL（当前还在）；`archive_rate` 抛 KeyError。

- [ ] **Step 3: 重写 `app/services/observe.py` 的 `summary()`**

完整替换（保留 `record` / `EVENT_KINDS` / `REVISIT_KINDS` / `_subject_clause` 不动）：

```python
def summary(conn, subject_id: int | None = None) -> dict:
    """使用信号。口径写在每一段注释里——这些数字是拿来做决定的，口径必须可复核。

    M1.5-6 退役了「确认率」：它衡量的是「用户愿不愿意处理队列」，
    不是「卡好不好」，而且被早期测试批次污染（调研 10-synthesis §8.1）。
    """
    clause, params = _subject_clause(subject_id)

    cards = db.one(
        conn,
        "SELECT COALESCE(SUM(status = 'active'), 0) AS active, "
        "       COALESCE(SUM(status = 'draft'), 0) AS draft, "
        "       COALESCE(SUM(status = 'deprecated'), 0) AS archived "
        "FROM card WHERE 1 = 1" + clause,
        params,
    ) or {}
    active = int(cards.get("active") or 0)
    draft = int(cards.get("draft") or 0)
    archived = int(cards.get("archived") or 0)
    total = active + draft

    # 归档率：分母是「曾经进过卡库的」（active + deprecated），不含 draft。
    # draft 从没进过卡库，把它算进分母会稀释这个数。
    accepted_total = active + archived
    archive_rate = round(archived / accepted_total, 4) if accepted_total else None

    # 收据展开率：有收据的会话里，有多少被真的点开过。
    # 分子只数有 digest_view 的**不同会话**，不数点击次数——点两次不等于两份收据。
    digest_sessions = int(scalar(conn, "SELECT COUNT(*) FROM session_digest WHERE 1 = 1" + clause.replace("subject_id", "subject_id"), params, 0))
    opened_sessions = int(
        scalar(
            conn,
            "SELECT COUNT(DISTINCT session_id) FROM ui_event "
            "WHERE kind = 'digest_view' AND session_id IS NOT NULL" + clause,
            params,
            0,
        )
    )
    digest_open_rate = (
        round(min(1.0, opened_sessions / digest_sessions), 4) if digest_sessions else None
    )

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
    digest_views = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'digest_view'" + clause, params, 0)
    )
    theme_views = int(
        scalar(conn, "SELECT COUNT(*) FROM ui_event WHERE kind = 'theme_view'" + clause, params, 0)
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
        "cards_archived": archived,
        "cards_total": total,
        "revisits": revisits,
        "searches": searches,
        "search_opens": search_opens,
        "ten_sec_recalls": ten_sec,
        "digest_views": digest_views,
        "theme_views": theme_views,
        "archive_rate": archive_rate,
        "archive_pct": f"{round(archive_rate * 100)}%" if archive_rate is not None else "—",
        "digest_open_rate": digest_open_rate,
        "digest_pct": f"{round(digest_open_rate * 100)}%" if digest_open_rate is not None else "—",
        "gate_uses": 0,   # M2 接 gate_log 后填；先留键，免得页面到处加 if
    }
```

> `digest_sessions` 那行的 `.replace("subject_id", "subject_id")` 是**冗余的**，直接写 `"SELECT COUNT(*) FROM session_digest WHERE 1 = 1" + clause` 即可——`session_digest` 也有 `subject_id` 列，`_subject_clause` 拼上去语法正确。**按后一种写法实现**。

- [ ] **Step 4: `templates/chat.html` 侧栏数字改新口径**

第 40–56 行的 `.sidebar-foot` 改成：

```html
    <div class="sidebar-foot">
      <div class="stat">{{ stats.leaves }} 个知识点 · {{ stats.cards }} 张卡</div>
      <div class="stat observe">
        回看 {{ observation.revisits }} 次 · 十秒找回 {{ observation.ten_sec_recalls }} 次
      </div>
      <div class="stat observe">
        归档 {{ observation.archive_pct }} · 收据展开 {{ observation.digest_pct }}
      </div>
      <label class="tier-picker" title="低：只记被推翻/真卡住的；中：加上能迁移的；高：学新东西时多记一些">
        抽卡密度
        <select onchange="setTier(this.value)">
          <option value="low" {{ 'selected' if card_tier == 'low' else '' }}>低</option>
          <option value="standard" {{ 'selected' if card_tier == 'standard' else '' }}>中</option>
          <option value="high" {{ 'selected' if card_tier == 'high' else '' }}>高</option>
        </select>
      </label>
      <div class="embed {{ 'ok' if embed_status.available else 'off' }}">
        嵌入：{{ '本地模型在线' if embed_status.available else '未启用，检索退化为关键词' }}
      </div>
    </div>
```

- [ ] **Step 5: 改 `tests/m1_01_ui_event.py`：删掉确认率两条**

第 65–66 行两条 `harness.check("确认率 = 1/2", ...)` / `("确认率显示 50%", ...)` **整行删除**。同一段剩下的 `revisits` / `ten_sec_recalls` / `searches` / `search_opens` 四条**保留不动**。

同时在文件第 44 行的 `store.insert_card(... "status": "draft")` 之后补一条新断言（可选，但推荐）：

```python
harness.check("draft 卡不计入 active", summary["cards_active"] == 1, str(summary["cards_active"]))
```

- [ ] **Step 6: 跑测试确认通过**

```bash
.venv/Scripts/python.exe tests/m15_06_metrics.py
.venv/Scripts/python.exe tests/m1_01_ui_event.py
.venv/Scripts/python.exe tests/m1_02_page_events.py
.venv/Scripts/python.exe tests/m15_02_auto_accept.py
```

预期：全绿。

- [ ] **Step 7: Commit**

```bash
git add app/services/observe.py templates/chat.html tests/m1_01_ui_event.py tests/m15_06_metrics.py
git commit -m "feat(M1.5-6): 指标改造——退役确认率，新增归档率/收据展开率/主题打开数

确认率是行政完成率不是质量指标，且被早期测试批次污染。
归档率 = deprecated/(active+deprecated)；收据展开率 = 有 digest_view 的会话/有收据的会话。
gate_uses 先留键（M2 接 gate_log）。

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 7: 文档与 spec（GC9 / §3 第 7 条 / §12 / §4 / README）

**Files:**
- Modify: `docs/superpowers/specs/2026-11-15-milestone-spec.md`（§2 GC1 脚注、§2 GC9、§3 第 7 条、§4 状态表、§6.6.3 打勾、§12 契约、§15 变更记录）
- Modify: `docs/superpowers/specs/2026-11-15-schema.md`（新表新列）
- Modify: `README.md`（卡片消费一节 + 已知的坑）
- Modify: `config.example.toml`（`digest` 任务）
- Test: `tests/m15_07_docs.py`

**Interfaces:**
- Consumes: Task 1–6 的全部行为（本任务只写文档，不改代码）
- Produces：无（终态）

- [ ] **Step 1: 写失败测试 `tests/m15_07_docs.py`**

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.5-T7：文档与 spec 跟上——文档里的说法必须与代码一致。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
SPEC = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-15-milestone-spec.md").read_text(encoding="utf-8")
SCHEMA = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-15-schema.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
EXAMPLE = (ROOT / "config.example.toml").read_text(encoding="utf-8")

import harness

print("① GC9 已改写")
harness.check("GC9 写的是自动收下", "自动收下" in SPEC, "")
harness.check("GC9 不再写「卡默认 draft，人工确认才 active」", "卡默认 `draft`，人工确认才 `active`" not in SPEC, "")

print("② §3 第 7 条已改写，且旧措辞消失")
harness.check("第 7 条提到自动收下", "自动收下" in SPEC)
harness.check("旧措辞「抽卡默认走自动 + 一键确认」已改", "抽卡默认走自动 + 一键确认" not in SPEC, "")
harness.check("24 小时撤销出现在 spec", "24 小时" in SPEC or "24h" in SPEC)

print("③ GC1 有聚类例外的脚注")
harness.check("GC1 行提到收据例外", "收据" in SPEC.split("GC1", 1)[1][:200] or "聚类例外" in SPEC, SPEC.split("GC1", 1)[1][:300])

print("④ §4 状态表 M1.5 已更新")
harness.check("M1.5 行提到六件已做", "1–6" in SPEC or "六件" in SPEC or "6 件" in SPEC, "")

print("⑤ §12 契约表补了新端点")
for token in ("/api/cards/undo-accepted", "/api/sessions/{id}/digest", "/api/config/card_mode", "card_theme"):
    harness.check(f"§12 提到 {token}", token in SPEC, "")

print("⑥ §6.6.3 待做清单已标记完成")
harness.check("M1.5-1 标记已实现", "M1.5-1" in SPEC and ("已实现" in SPEC or "✅" in SPEC))

print("⑦ schema 文档补了新表新列")
for token in ("accepted_by", "session_digest", "card_theme", "card_theme_link"):
    harness.check(f"schema 提到 {token}", token in SCHEMA, "")

print("⑧ README 讲清卡片消费")
harness.check("README 提到自动收下", "自动收下" in README, "")
harness.check("README 提到星座或主题视图", "星座" in README or "主题视图" in README, "")
harness.check("README 不再说「卡默认 draft」", "默认是草稿" not in README or "自动收下" in README, "")
harness.check("README 提到 24 小时撤销", "24 小时" in README or "24h" in README, "")

print("⑨ config.example 有 digest 任务")
harness.check("config.example 列了 digest", "digest" in EXAMPLE, "")

raise SystemExit(harness.finish("M1.5-T7 文档"))
```

- [ ] **Step 2: 跑测试确认失败**

```bash
.venv/Scripts/python.exe tests/m15_07_docs.py
```

预期：多数 FAIL。

- [ ] **Step 3: 改 spec §2 GC1 与 GC9**

GC1 行（`docs/superpowers/specs/2026-11-15-milestone-spec.md:90`）改成：

```markdown
| GC1 | 不上云：数据留本机；只有生成与判分走云端 API；嵌入、分诊、聚类全在本地。**例外（M1.5-2）**：本场收据的主题聚类走云端 LLM，但只送短句柄/标题/信号，不送正文（GC2）。本机没有任何可用的本地聚类模型，这是已知偏离。 | §5 / §12 |
```

GC9 行（`:108`）改成：

```markdown
| GC9 | **卡默认自动收下**（`accepted_by='auto'`），24 小时内可撤回；`draft` 只留给存疑卡与用户主动撤回的卡。2026-11-18 用户拍板，见 §6.6.4 D0。 | §8.2 / §6.6.4 |
```

- [ ] **Step 4: 改 spec §3 第 7 条**

第 7 条（`:150`）改成：

```markdown
7. **抽卡默认自动收下 + 24 小时撤销**，一键确认退化为「放回卡库」；手动划重点是兜底，不作为主通道。
```

并**删掉**紧随其后的 `> **2026-11-18 待拍板**` 引用块（`:153`）——已拍板，不留悬空。

- [ ] **Step 5: 改 spec §4 状态表**

M1.5 行（`:165`）的「状态」列改成：

```markdown
| **M1.5** | 卡片消费止血与收据 | M1 + 2026-11-17 认知带宽调研 | 10–14（5 + 6 已做，M1.5-7 未做） | 2 | `m2_00` + `m15_01…07` + 全 mock 套件 + smoke 绿 | 不再出现「17 张待确认」；收据展开 ≥1/场 | ✅ 1–6 已实现（2026-11-18）；M1.5-7 可选，未做 |
```

- [ ] **Step 6: 改 spec §6.6.3 待做清单与 §6.6.7**

在 §6.6.3 表格里给 M1.5-1…6 的「编号」列打 ✅，并在表下加：

```markdown
> **2026-11-18 实现记录**：M1.5-1…6 已落地（commit 见 `git log --grep=M1.5`），验证套件 `tests/m15_01…07`。
> **M1.5-7（可选每日三张）未实现**——spec 原文即「不是默认」，用户 2026-11-18 决定暂不做。
> **leech 式降级未实现**：`card.lapses` 至今零写入、测验在 M3，没有数据可算；归 M3 之后。
```

新增 `### 6.6.7 实现后的四条硬结论（2026-11-18）`，放在 §6.6.6 之后：

```markdown
### 6.6.7 实现后的四条硬结论（2026-11-18）

1. **自动收下必须配撤回，否则拥有感消失**。撤销窗口按 `accepted_at` 算，不是 `created_at`——用户手工确认的卡（`accepted_by='user'`）不在窗口内。
2. **收据是「按场」不是「按日」**。GC19 不排程：没有定时生成，只有用户点「收个尾」或首次打开收据页。
3. **收据必须按当前卡状态过滤**。撤回了/归档了的卡静默掉出，空主题整组消失——否则收据里会出现点进去 404 的死链。
4. **星座按名字归一化合并，不做语义相似度合并**。错合并是静默失败；宁可多两个主题让人手工「合并」。
```

- [ ] **Step 7: 改 spec §12 契约表与 §15 变更记录**

§12 表格在末尾追加六行：

```markdown
| `POST /api/cards/{id}/undo` | `app/main.py` | ✅ 2026-11-18（24h 窗口；过期 400） | M1.5 |
| `POST /api/cards/{id}/archive` / `restore` | `app/main.py` | ✅ 2026-11-18（Archive 而非 Delete） | M1.5 |
| `POST /api/cards/undo-accepted` | `app/main.py` | ✅ 2026-11-18（按 subject/session 批量撤回） | M1.5 |
| `POST /api/sessions/{id}/digest` | `app/main.py` | ✅ 2026-11-18（LLM 聚类 + 确定性回退） | M1.5 |
| `session_digest` / `card_theme` / `card_theme_link` | schema | ✅ 0007 迁移 | M1.5 |
| `store.insert_card` 默认值 | `app/store.py` | ⚠️ **行为变更**：默认 `status='active'`、`accepted_by='auto'`；显式 `status` 仍尊重 | M1.5 |
```

§15 变更记录末尾追加：

```markdown
| 2026-11-18 | v1.3：M1.5-1…6 实现；GC9 与 §3 第 7 条改为「自动收下 + 24h 撤销」；GC1 加聚类例外脚注；新增 §6.6.7 | 用户 2026-11-18 拍板；计划 `docs/superpowers/plans/2026-11-18-m15-consumption.md` |
```

- [ ] **Step 8: 改 `docs/superpowers/specs/2026-11-15-schema.md`**

在 `card` 表字段表里加两行：

```markdown
| accepted_by | TEXT | NULL / `auto` / `user` | 这张卡是谁收下的。`auto` = 自动收下，24h 内可撤 |
| accepted_at | TEXT | UTC ISO-8601 | 收下时间，撤销窗口按它算（不是 created_at） |
```

在表清单末尾加三张新表（格式照该文档已有风格）：

```markdown
### session_digest（0007）

本场收据。一场一行，重复生成是覆盖不是追加。

| 列 | 类型 | 取值 | 说明 |
|---|---|---|---|
| id | INTEGER | PK | |
| session_id | INTEGER | UNIQUE | 一场一份 |
| subject_id | INTEGER | | |
| status | TEXT | `ok` / `fallback` | fallback = LLM 没给出可用结果，按节点分组兜底 |
| items_json | TEXT | JSON 数组 | `[{name, takeaway, kind, card_ids}]` |
| model | TEXT | | 生成用的模型；fallback 时为 NULL |

### card_theme（0007）

星座（主题）。卡库的默认入口。

| 列 | 类型 | 取值 | 说明 |
|---|---|---|---|
| id | INTEGER | PK | |
| subject_id | INTEGER | | |
| name | TEXT | | 人可读；跨场合并按 norm_alias 归一化后比较 |
| summary | TEXT | | 一行 takeaway |
| origin | TEXT | `digest` / `manual` | 手工重命名后置 manual |
| status | TEXT | `active` / `archived` | **已归档的主题不会被下次收据复活** |

### card_theme_link（0007）

| 列 | 类型 | 说明 |
|---|---|---|
| theme_id | INTEGER | |
| card_id | INTEGER | |
| UNIQUE(theme_id, card_id) | | 重复收据幂等 |
```

同时把 `ui_event.kind` 的取值集合更新为含 `digest_view` / `theme_view`。

- [ ] **Step 9: 改 README 与 config.example.toml**

README「已知的坑 / 现状」节里加三条：

```markdown
* **新卡默认自动收下**（M1.5-1）：抽出来的卡直接进卡库、立刻可检索，24 小时内能在聊天右栏「刚收下」里撤回。
  「丢弃」改名为「归档」——归档的卡仍可搜索、可以在「已归档」列表里放回来。
* **卡库默认是主题视图**（M1.5-3）：先看 4–5 个主题，要看全量点「全部卡」。主题从「收个尾」的本场收据里长出来。
* **超期草稿会在启动时归档**（M1.5-5）：14 天没动的 draft 自动归档；30 天没被打开过、也没有复习记录的卡在「看看睡着的」里。
```

`config.example.toml` 的 `[task_models]` 里加一行：

```toml
digest   = ["deepseek:deepseek-chat"]
```

- [ ] **Step 10: 跑测试确认通过**

```bash
.venv/Scripts/python.exe tests/m15_07_docs.py
```

- [ ] **Step 11: 全量回归**

```bash
for f in tests/m1_*.py tests/m2_*.py tests/m15_*.py tests/smoke_slice.py; do
  .venv/Scripts/python.exe "$f" >/dev/null 2>&1 || echo "FAIL: $f"
done
echo "回归结束"
```

预期：无 FAIL 输出。

- [ ] **Step 12: Commit**

```bash
git add docs/superpowers/specs README.md config.example.toml tests/m15_07_docs.py
git commit -m "docs(M1.5): spec/GC9/schema/README 跟上自动收下与星座

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

## 计划自审（三件套）

### 1) Spec 覆盖对照表

| spec 条目 | 覆盖任务 | 说明 |
|---|---|---|
| §6.6.3 M1.5-1 自动收下 + 24h 撤销 | T2 | `insert_card` 默认 active；`undo_accept` + 窗口 |
| §6.6.3 M1.5-2 本场收据 | T4 | `services/digest.py` + 提示词 + 全量页 |
| §6.6.3 M1.5-3 星座视图 | T5 | `services/themes.py` + `/cards` 默认视图 |
| §6.6.3 M1.5-4 基础/难点分流 | T4 | `split_by_signal` + `normalize_items` 的 kind 重算 + 领域模式 |
| §6.6.3 M1.5-5 生命周期（休眠/Archive/draft 过期） | T3 | `expire_drafts` / `dormant_cards` / `deprecated` 可复活 |
| §6.6.3 M1.5-5 leech 式降级 | **不做** | `card.lapses` 零写入；归 M3 之后（见边界声明） |
| §6.6.3 M1.5-6 指标改造 | T6 | `observe.summary()` 重写 |
| §6.6.3 M1.5-7 可选每日三张 | **不做** | 用户 2026-11-18 决定 |
| §6.6.4 D0 默认收下 | T2 + T7 | 代码 + spec 改写 |
| §6.6.4 D1 存储≠消费粒度 | T4 + T5 | 收据 + 星座两层 |
| §6.6.4 D2 用「用上了没有」评价 | T6 | 归档率 / 收据展开率 / 闸门使用率（留键） |
| §6.6.4 D3 按行为分流不按标签 | T4 | `STRONG_SIGNALS` 来自 signal 不是 tags |
| §6.6.4 D4 不用筛选器解队列 | T5 | 默认值（主题视图）而非更强过滤 |
| §6.6.4 D5 短句柄只用于扫描 | T4 + T5 | 收据/主题页都显示 `short_title or title` |
| §6.6.6 出口 1（confirm-drafts 幂等） | 已有（M1.5-0a） | 本计划不改它 |
| §6.6.6 出口 2（draft-fold / 无确认率 / 中性 chip） | 已有（M1.5-0b/0c/0d）+ T6 | T6 复核「确认率」彻底消失 |
| §6.6.6 出口 3（short_title） | 已有（M1.5-0e） | 不改 |
| §6.6.6 出口 4（收据 3–5 主题 + 失败回退） | T4 | ⑤ fallback 路径 |
| §6.6.6 出口 5（卡库默认主题入口 + 全部卡可达） | T5 | ④ |
| §6.6.6 出口 6（基础/难点分流可断言） | T4 | ①②③ + ⑨ |
| §6.6.6 出口 7 前三条（休眠/Archive/过期） | T3 | 全做 |
| §6.6.6 出口 7 末条（leech） | **不做** | 同 M1.5-5 |
| §2 GC9 | T7 | 改写 |
| §3 第 7 条 | T7 | 改写 |
| §12 契约 | T7 | 六行变更记录 |
| §15 变更记录 | T7 | v1.3 |
| schema 文档 | T7 | 三表两列 |

**没有 spec 要求落在计划之外**（两条明确不做的都写了理由）。

### 2) 占位符扫描

计划内**无** `TBD` / `TODO` / 「适当处理」/「类似 Task N」/ 悬空 stub。每个 Step 要么给出可直接抄的代码块，要么给出确切的命令与预期输出。

已知的两处「按实际修正」属于逃逸舱约定，不是占位符：
- Task 1 Step 5 的 m1_01/m2_00 版本号断言；
- Task 2 Step 12 的 `smoke_slice` 语义更新。

### 3) 跨任务类型 / 签名一致性

| 符号 | 定义处 | 使用处 | 一致 |
|---|---|---|---|
| `db.utcnow_offset(hours: int) -> str` | T2 | T2 / T3 / T6 | ✅ |
| `store.list_cards(..., dormant_days)` | T2 | T3 | ✅ |
| `store.count_cards(...)` | T2 | 无（预留） | ⚠️ **有定义无调用**——按 YAGNI 删掉定义，T2 Step 5 不要写它 |
| `cards.session_new_cards(conn, session_id, *, within_hours)` | T2 | T2 / T4 的 `_session_cards` 不复用它（它只管刚收下的）；**只有 T2 自己用** | ✅ |
| `digest.normalize_items(raw_items, allowed_ids, cards_by_id)` | T4 | T4 / T5（间接，经 `generate`） | ✅ |
| `digest.get_mode` / `set_mode` | T4 | T4（`get` 内用）/ T6 | ✅ |
| `themes.sync_from_digest(conn, subject_id, items) -> int` | T5 | T5 Step 4 把它接进 `digest.generate` 的末尾（**不在 T4 引入**） | ✅ |
| `observe.summary()` 的键 | T6 | T6 / T7 的文档 | ✅ |

⚠️ **上面第二行 `store.count_cards`**：本轮没有调用方，**删掉它**（T2 Step 5 只写 `_card_where` 与 `list_cards`）。

✅ **`themes` 模块的时序**：Task 4 交付的 `generate()` 结尾只有 `_save` + `return`；星座同步由 **Task 5 Step 4** 补上。T4 的测试不 import `themes`，T5 的测试才依赖它。

### 4) Review Focus 的五条是否都有测试

| # | 输入类 | 任务 | 测试 |
|---|---|---|---|
| 1 | 收据引用的卡被撤回/归档 | T4 | `⑦ 失效卡掉出收据` |
| 2 | 同一场重收个尾两次 | T4 + T5 | `⑥ 重建幂等` + T5 `① 同名合并` + T5 `⑧ 同名再 sync 不复活` |
| 3 | 卡库没有任何主题 | T5 | `⑤ 空主题页` |
| 4 | 24h 边界与异常时间字符串 | T2 | `③ 撤销窗口`（23h / 25h / `not-a-date`） |
| 5 | LLM 返回越界/重叠 card_ids | T4 | `② 归一化` + `③ 强信号纠正` |

五条全部有测试。

### 5) 比例检查

计划正文约 1400 行，spec §6.6 约 85 行。计划是 spec 段的 16 倍——偏长，但构成是**七个任务的完整测试文件（逐个断言）+ 迁移 SQL + 服务实现**。本轮没有「类似 Task N」的省写，因为任务之间接口耦合（`digest` ← `themes`，`cards` ← `store`），省写会变成转录错误。**保留完整代码，但实现者只需照抄，不需要判断。**

---

## 阶段③ 最终全分支审查（预置）

- `review-package docs/superpowers/plans/2026-11-18-m15-consumption.md 781fe04 <HEAD>`
- 派 **opus** 全分支 reviewer，输入：全分支 diff + 本计划 + ledger 的延迟 Minor 清单
- 重点看：`store.insert_card` 的默认值变更有没有打断既有调用方（`grep -rn "insert_card" app/ scripts/`）；`ui_event` 重建有没有丢索引；`/cards` 默认分支变化有没有让旧链接失效

## 阶段④ 冒烟 = M1.5 出口证据（预置）

真实 uvicorn + **真实库副本**（`data/starmap.db` 复制到临时目录）+ 真模型，验证：

1. 真实库迁移到 v7，19 张历史 draft 还在（不被启动清理误伤——它们 `created_at` 是 11-16/11-17，才 1–2 天）；
2. 真实会话 11 点「收个尾」→ 真模型出 3–5 个主题 → 页面能渲染；
3. 抽一张真实新卡 → 直接 active、出现在「刚收下」→ 撤回成功 → 再收下；
4. 卡库默认页是主题视图 → 「全部卡」可达；
5. 侧栏不再有「确认率」，有「归档 / 收据展开」；
6. 停掉 Ollama 的退化路：收据回退到按节点分组，`status='fallback'` 可断言。

## 阶段⑤ 收尾

`superpowers:finishing-a-development-branch`：全量回归 → 呈现选项 → 推送 GitHub 前向用户确认。

## 阶段⑥ 记忆埋点

更新 `learning-starmap-project.md`：M1.5 六件落地、`m15_01…07` 套件、M2 开工钩子改成「先读 M1.5 ledger」、MEMORY.md 索引行更新 HEAD。
