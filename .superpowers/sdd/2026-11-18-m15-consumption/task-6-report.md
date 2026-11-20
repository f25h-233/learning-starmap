### Task 6 报告：指标改造（退役确认率 + 归档率 / 收据展开率 / 主题打开数）

**状态**：完成（TDD，测试先行 → 实现 → 加固空守卫 → 全回归绿）
**Commit**：见文末（只含 4 个允许的文件）

---

## 前置核对

- 起点 HEAD = `5a41991`（T5b）。开工后发现另一个任务把 `app/main.py` 与
  `tests/m15_02_auto_accept.py` 的改动提交成了 `57f02d0`（提交信息为
  「卡库归档按钮断言改用平铺入口 + 修正注释」）。这两文件**我全程未碰**，
  我改动前后 `git status` 只列出我自己的四个文件。
- 开工时确认 `observe.summary()` 仍返回 `confirm_rate` / `confirm_pct`，
  且已有 `theme_views`（T5b 加的）与 `digest_views`、`card.accepted_by/accepted_at`、
  `card.status='deprecated'`、`session_digest` 表（`0007_consumption.sql`）。
- 基线（改动前）四支相关测试全绿：m1_01 / m1_02 / m15_04 / m15_05_themes_http 均 EXIT=0。

## 每步与测试实际输出

### Step 1–2：写失败测试并确认失败

新建 `tests/m15_06_metrics.py`（按 brief 主体，改动见「空守卫清单」）。
`.venv/Scripts/python.exe tests/m15_06_metrics.py` →

```
① 确认率已退役
  [FAIL] confirm_rate 不再存在  ← ['cards_active', ..., 'confirm_pct', 'confirm_rate', ...]
  [FAIL] confirm_pct 不再存在   ← 同上
② 归档率 = deprecated / 曾收下的总数
  [PASS] cards_active = 1
  [PASS] cards_draft = 1
Traceback ... KeyError: 'cards_archived'
EXIT=1
```

与 brief 预期一致：确认率两条 FAIL，`archive_rate`/`cards_archived` 抛 KeyError。

### Step 3：重写 `app/services/observe.py` 的 `summary()`

- 卡片统计新增 `SUM(status='deprecated') AS archived`；
  `archive_rate = archived / (active + archived)`（**不含 draft**），分母 0 → `None`。
- 收据展开率：分子 `COUNT(DISTINCT session_id)` 于 `kind='digest_view' AND session_id IS NOT NULL`，
  分母 `COUNT(*) FROM session_digest`，两者都拼 `_subject_clause` 的 `clause`。
  按 brief 要求**直接拼 `clause`，未写 `.replace("subject_id","subject_id")` 这种冗余表达式**。
- 返回键固定为：`cards_active / cards_draft / cards_archived / cards_total / revisits /
  searches / search_opens / ten_sec_recalls / digest_views / theme_views /
  archive_rate / archive_pct / digest_open_rate / digest_pct / gate_uses`；
  **删除** `confirm_rate` / `confirm_pct`。
- `record` / `EVENT_KINDS` / `REVISIT_KINDS` / `_subject_clause` 未动，`ten_sec_recalls` 原样保留。
- GC19：无任何按日历触发的路径（只有状态计数与事件计数）。

### Step 4：`templates/chat.html` 侧栏

在「回看 … · 十秒找回 …」下方新增一行：

```html
<div class="stat observe">
  归档 {{ observation.archive_pct }} · 收据展开 {{ observation.digest_pct }}
</div>
```

`grep -rn "确认率" templates/` → 0 命中（侧栏本来就没有确认率字样，无残留）。

### Step 5：`tests/m1_01_ui_event.py`

删掉 `确认率 = 1/2` 与 `确认率显示 50%` 两条断言，补 brief 推荐的一条
`harness.check("draft 卡不计入 active", summary["cards_active"] == 1, ...)`；
`revisits / ten_sec_recalls / searches / search_opens` 四条原样保留。

### Step 6：跑测试确认通过

```
tests/m15_06_metrics.py      EXIT=0  全部通过：M1.5-T6 指标
tests/m1_01_ui_event.py      EXIT=0  全部通过：T1 ui_event / observe
tests/m1_02_page_events.py   EXIT=0  全部通过：T2 页面埋点
tests/m15_02_auto_accept.py  EXIT=0  全部通过：M1.5-T2 自动收下 + 撤销
```

### 完整回归（逐个记录退出码）

```
tests/m1_01_ui_event.py                 EXIT=0 全部通过：T1 ui_event / observe
tests/m1_02_page_events.py              EXIT=0 全部通过：T2 页面埋点
tests/m1_03_message_search.py           EXIT=0 全部通过：T3 消息检索数据层
tests/m1_04_search_e2e.py               EXIT=0 全部通过：T4 消息检索服务
tests/m1_05_chat_jump.py                EXIT=0 全部通过：T5 聊天跳转
tests/m1_06_embed_health.py             EXIT=0 全部通过：T6 嵌入健康检查
tests/m1_07_reindex.py                  EXIT=0 全部通过：T7 嵌入索引
tests/m1_08_message_index.py            EXIT=0 全部通过：T8 消息增量索引
tests/m1_09_blank_page.py               EXIT=0 全部通过：T1 空白页防线
tests/m1_10_page_sources.py             EXIT=0 全部通过：T2 空白页拦截与页面出处
tests/m1_11_tree_granularity.py         EXIT=0 全部通过：T3 树粒度收紧
tests/m1_12_manual_child.py             EXIT=0 全部通过：T4 手动加子节点
tests/m1_13_capture_images.py           EXIT=0 全部通过：T5 选区图片
tests/m1_14_embed_robust.py             EXIT=0 全部通过：T7 索引健壮性
tests/m1_15_fixwave.py                  EXIT=0 全部通过：修复波
tests/m2_00_consumption.py              EXIT=0 全部通过：M2-0 卡片消费止血
tests/m2_01_frontend_codeblock.py       EXIT=0 全部通过：前端代码块 + 新建按钮
tests/m15_01_migration.py               EXIT=0 全部通过：M1.5-T1 迁移 0007
tests/m15_02_auto_accept.py             EXIT=0 全部通过：M1.5-T2 自动收下 + 撤销
tests/m15_03_lifecycle.py               EXIT=0 全部通过：M1.5-T3 生命周期
tests/m15_04_digest.py                  EXIT=0 全部通过：M1.5-T4 本场收据
tests/m15_05_themes.py                  EXIT=0 全部通过：M1.5-T5a 星座服务层
tests/m15_05_themes_http.py             EXIT=0 全部通过：M1.5-T5b 星座路由与 UI
tests/m15_06_metrics.py                 EXIT=0 全部通过：M1.5-T6 指标
tests/smoke_slice.py                    EXIT=0 全部通过：材料 → 树 → 聊天 → 抽卡 → 挂节点 → 看得见
```

26 / 26 全绿。`m15_02_auto_accept.py` 已被另一任务以 `57f02d0` 修好并提交，
本次回归为绿，**不需要我记录为外部失败**。

---

## 空守卫清单（requirement 7）

对 `observe.py` + `chat.html` 注入 12 个变异逐一跑测试，全部**被杀**（测试变红）。
脚本在仓库外（`C:/Users/qwe13/mutcheck_t6/mutate.py`），每次变异后从备份还原。

### 发现并修正的恒真/弱断言（3 处）

| # | 原断言（brief） | 新断言 | 原因 |
|---|---|---|---|
| 1 | `harness.check("归档率 = 1/2（不含 draft）", abs(summary["archive_rate"] - 0.5) < 1e-9, ...)` | **保留**，但补一张 draft（`cards_draft = 2`）与新增 ②b「`cards_active = 2` / `cards_archived 仍是 1` / `归档率变成 1/3` / `归档率显示 33%`」 | 原断言本身能杀「分母=active+active」等变异，但**杀不掉**「分母误取 `cards_total`(active+draft)」：brief 数据 active=1, draft=1, archived=1 时两种口径都得 0.5。实测 `1/(1+1) == 1/(1+1)` → True。加第二张 draft 后正确口径 0.5 vs 错误口径 0.3333，可区分。另 ②b 让 active ≠ archived，才杀掉「archived 用 `SUM(status='active')`」——实测该变异在 brief 原数据下**存活**。 |
| 2 | `harness.check("有「归档率」", "归档" in html, ...)`（brief 原文标题写「归档率」、断言只查 `"归档"`） | 「侧栏渲染归档率数值」：`f"归档 {summary['archive_pct']}" in html`；另加「侧栏渲染收据展开数值」：`f"收据展开 {summary['digest_pct']}" in html` | `"归档"` 在 `chat.html` 里本来就有 3 处（每张卡的 `title="归档"` × 按钮），删掉侧栏整行也不会红——实测「侧栏删行」变异在原断言下不退红（我把它连同新断言一起改的，新断言下退红）。 |
| 3 | （brief ③ 只有「没有收据时是 None」一条守卫） | 新增 ③b：「同一场点两次只算一个会话 = 1/2」「`digest_views = 2`」「别科的收据不计入 math」；新增 ⑦「只有 draft 时 archive_rate 为 None / archive_pct 为破折号」 | brief 的「没有收据时是 None」是真守卫（变异为 `else 0.0` 时红），但**缺**分子 `DISTINCT` 与分母学科过滤的守卫：不加 ③b 时「`COUNT(*)` 替代 `COUNT(DISTINCT)`」「`digest_sessions` 漏 clause」两个变异都存活。 |

### 变异审计结果（12/12 杀死）

| 变异 | 结果 | 代表红断言 |
|---|---|---|
| 归档率分母误用 active+draft | 杀掉 | `归档率 = 1/2 ← 0.3333`、`只有 draft 时 archive_rate 为 None ← 0.0` |
| 归档率分母 0 时返回 0.0 | 杀掉 | `空学科 summary 不崩`、`空学科显示破折号` |
| 展开率分子 `COUNT(*)` | 杀掉 | `同一场点两次只算一个会话 = 1/2 ← 1.0` |
| 展开率分母 0 时返回 0.0 | 杀掉 | `没有收据时是 None ← 0.0`、`显示为破折号 ← 0%` |
| `digest_sessions` 漏学科过滤 | 杀掉 | `别科的收据不计入 math` 等 |
| `digest_views` 改成 COUNT(DISTINCT) | 杀掉 | `digest_views = 2 ← 1` |
| summary 塞回 `confirm_rate` | 杀掉 | `confirm_rate 不再存在` |
| `gate_uses` 键缺失 | 杀掉 | `gate_uses = 0` |
| `theme_views` 键缺失 | 杀掉 | `theme_views 存在` |
| 侧栏删掉归档/收据展开行 | 杀掉 | 两条「侧栏渲染…数值」 |
| 侧栏归档数值硬编码 | 杀掉 | `侧栏渲染归档率数值` |
| `cards_archived` 统计 active | 杀掉 | `cards_archived 仍是 1 ← 2`、`归档率变成 1/3 ← 0.5` |

`theme_views` 一条：变异把键改名而非删除，仍被「主题打开数」断言杀；单纯的
「键存在」断言本身是弱断言，但键是本任务的对外契约（brief Interfaces 明列），
所以保留形态未改。

---

## 偏差清单（相对 brief 原文）

1. **`tests/m15_06_metrics.py` 新增 ②b / ③b 两段与 ⑦ 两条额外断言**（详见上表）。
   全部为加固，单一目的：把 brief 里三条恒真/弱断言换成真守卫。其余断言逐字照抄。
2. **`cards_draft` 由 1 改为 2、`cards_total` 由未断言改为 `== 3`**：为上表的归档率守卫。
   brief 原 `cards_draft = 1` 的期望值因此不适用，这是同一场景内的数字推进，不是新场景。
3. **侧栏「有「归档率」」断言重写**（见上表 #2）。`"回看"` / `"十秒找回"` / `确认率 not in` 保留原样。
4. **`digest_sessions` 写法**：按 brief 的 `>` 注直接写
   `"SELECT COUNT(*) FROM session_digest WHERE 1 = 1" + clause`，未使用冗余 `.replace(...)`。
   这是 brief 明确要求的写法，不是偏差，仅记录已遵守。
5. **`tests/m1_01_ui_event.py`**：按 brief Step 5 只删两行确认率断言 + 补一条
   `draft 卡不计入 active`，未动其余。
6. 无 GC19 引入：`summary()` 全为状态计数与事件计数，无时间窗/日历触发。

## Concerns

1. `digest_open_rate` 的分子没有再次用 `session_digest` 做交集过滤——只用
   `kind='digest_view'` 的会话数。理论上一个会话若「先打开收据页后删掉收据」会算出
   分子分母错配（`min(1.0, ...)` 兜住了 >1，但可能出现 1/1 假高）。当前代码路径
   （`session_digest` 无 DELETE、收据页只在收据存在时才打开）无此场景，
   **但 M2 若加收据删除功能需要回头改这里**。brief 给的代码就是这样，我按 brief 实现，
   未额外加交集（不在需求内）。
2. 归档率在「有 archived 但没有 active」的场景下会得 100%，语义是「全归档了」，
   看起来合理；但若 M3 引入「deprecated 自动过期」后出现大量 dormant 卡，
   归档率会被系统性抬高。未在 M1.5 处理，留给 M3 判。
3. `gate_uses` 硬编码 0 是 brief 明确要求的占位（M2 接 gate_log）。若 M2 之前有人
   基于它做判断，会得到「永远 0」，属于预期行为。
4. 另一任务的 commit `57f02d0` 在我开工后被推入历史，导致我的起点实际是
   `57f02d0` 而非 controller 说的 `5a41991`。我**没有** rebase、没有 amend、
   没有触碰那两个文件；我的 commit 落在 `57f02d0` 之上。

---

## Commit

```
feat(M1.5-6): 指标改造——退役确认率，新增归档率/收据展开率/主题打开数

确认率是行政完成率不是质量指标，且被早期测试批次污染。
归档率 = deprecated/(active+deprecated)；收据展开率 = 有 digest_view 的会话/有收据的会话。
gate_uses 先留键（M2 接 gate_log）。

Co-Authored-By: Claude Code <noreply@anthropic.com>
```

提交文件（仅这 4 个，未 `git add -A`）：
`app/services/observe.py`、`templates/chat.html`、`tests/m1_01_ui_event.py`、`tests/m15_06_metrics.py`
</content>
