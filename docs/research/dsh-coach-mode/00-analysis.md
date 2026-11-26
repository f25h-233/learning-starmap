# DSH-Coach-mode 分析：哪些能搬进学习星图

- 日期：2026-11-24
- 分析对象：`https://github.com/slimeball2026/DSH-Coach-mode`（MIT，v0.5.0，2026-11-13）
- 原始材料落盘：`D:\github\free_workspace\.cache\dsh-coach\raw\`（README / SPEC 档2 档3 / core 13 个 / tools 9 个 / 人设提示词）
- 目的：为学习星图 M2（闸门）选型，判断哪些机制值得搬

---

## 0. 一句话结论

**产品形态和我们不同（它是 agent preset，我们是服务端），但它的「失败数据」和「确定性优先」的工程纪律，直接回答了 M2 闸门最要命的那个设计问题：闸门该由谁来判。**

它自己的实测数据是：纯提示词方案下，应该触发硬核查的 5 个会话里只触发了 1 次；同一情形两次判定给出相反结论。这不是"提示词写得不好"，是**把判定权交给模型这件事本身不可靠**。

而我们 M2 的 spec 里，"高置信才拦""三段不可换序"目前没有规定谁来执行这个判断——如果答案是"提示词里嘱咐模型"，就会重演它踩过的坑。

---

## 1. 这是个什么项目

| 维度 | 事实 |
|---|---|
| 定位 | DeepSeek Harness（DSH）的 agent preset（插件包）。装好后新建会话多一个「教练模式」 |
| 做什么 | 让 AI 带你**自己动手**学会一个工具，而不是替你做完。一次只给一步，做完必须核查 |
| 体量 | bundle 约 8k 行 JS：`core/` 13 个文件（纯核心）+ `tools/` 9 个 + 19 个测试文件 |
| 成熟度 | 14 个版本（0.2.4 → 0.5.0，一个月内），**243 个单测**，11 个相位状态机，`stateVersion` 12 次升位 |
| 文档 | 顶层 README + bundle README（51KB）+ SPEC 档2（71KB）+ SPEC 档3（27KB）+ 14 份交接文档 + 验收报告 |
| 社区 | 23 star / 1 fork / 0 open issue。小，但文档密度远超体量 |
| 许可证 | **LICENSE 是 MIT**（`Copyright (c) 2026 slimeball2026`）。注意顶层 README 结尾仍写"尚未指定开源许可，默认保留所有权利"——**文档与仓库不一致，以 LICENSE 文件为准** |

### 可信度评估

**加分项（少见）**

- 验收标准写死为「会话 id + 事件 seq」，明文拒绝"应该可以"：*"验收不接受'应该可以'；每条都要能指到会话日志里的 seq，或单测/冒烟里的可复现断言"*（SPEC 档2 §11）
- 「已知限制」27 条，诚实到自曝架构代价（配置无 schema 校验 / 读文件不受沙箱限制 / 截图脚本绕过沙箱 / `pwsh` 不做守卫）
- `test/decoupling.test.js` 用测试强制架构约束：整包禁止 `import '@deepseek-ai/*'`、`core/` 零 Node 内置模块、零时间、零随机
- 每个版本记录都写清"哪个实机会话暴露了什么问题、怎么修的"（A14 第一轮 seq 85 暴露"依据写降 1 但被下限夹住"，改成描述结果）

**减分项**

- 单测覆盖的是纯核心，**装配路径没有覆盖**——见 §7 的 `coach_note` 断路
- 一处真实的文档漂移（README 说 9 个工具，实际折叠层只认 8 个）
- 依赖宿主插件 API，DSH 升级就可能挂（作者自己列的已知限制第 7 条）

**总评**：一个月的个人项目，工程纪律达到中上商业项目的水平；但它的"测试全绿"和"功能可用"之间存在一道缝，正好是我们要重点看的地方。

---

## 2. 它解决的两个问题（有实测数据）

顶层 README 原文：

> 提示词能覆盖的部分，实测早就不错了；但有两个窟窿改提示词补不上：
> - **硬核查不会自发触发**：模型可以一直"讲得很好"，却从没读过用户的文件、没跑过一条命令。
> - **软核查判定会漂移**：同一情形，这次判「无法判断」，下次判「通过」。

bundle README 给了具体数字：

> 5 个会话里真正核查用户机器的工具调用只有 1 次，且要等用户递上路径。

**这两条对我们意味着什么**：学习星图的闸门如果不拦在代码里，而是让模型"觉得该拦就拦"，会以同样的概率失效——而且比它更糟，因为我们的对话根本不给模型工具，模型连"核查"这个动作都没有。

---

## 3. 它凭什么"管得住"：四层机制

核心设计原则写在 README 里，一句话：

> **把能写成 `if` 的都写成 `if`**——阶段、前置条件、证据失效、失败阈值、检索预算，全部由插件持有；提示词只负责"怎么说话"。

四层落地：

### 3.1 状态机在代码里，11 个相位，每次转移都校验

`core/machine.js` 定义 11 个相位（`INIT` / `CHECK_TOOL_AVAILABILITY` / `INSTALL_TOOL` / `PLAN` / `WAIT_FEEDBACK` / `VERIFY_DONE` / `NEXT_STEP` / `DEGRADED` / `COMPLETE` / `RESEARCH` / `PAUSED`），每个动作先 `assertPhase` 再执行。**模型想跳到下一步，得先让状态机放行。**

### 3.2 判定必须落盘，正文里写的不算

`core/verify.js` 的六条硬前置条件，最狠的几条：

- `evidence` 为 `file`/`command` 且本步没有取证记录 → **直接失败**
- `evidence` 为 `none` 时**只允许判「无法判断」**
- 同一步重复核查必须引用**新证据**（新证据序号必须大于上一条结论的序号）
- 最近一次核查失败了不能判「通过」（v0.4.5 补的洞）

配套的状态块有一行专治"嘴上通过"：

```
【核查结论】已采集证据但**还没有结论**——结论必须用 coach_verify 落盘；
只在正文里写【核查结果】不算，插件不会认、也不会推进
```

这条是实测出来的：v2.3 之前模型在正文写【核查结果】却不调工具，状态机看不到、推进不了。

### 3.3 计划一旦受理不可改写（`planAcceptedAt`）

`core/plan.js` 开头：

> 计划一旦被接受（`planAcceptedAt !== null`），`coach_plan` 在后续阶段一律失败，所以"合格标准不得每轮重新发挥"是代码里的 if。

每一步在**计划受理时**就必须声明 `evidence`（文件/命令/截图/用户工质/无法核查）+ `check{kind,target}`。之后模型不能改。这条防的是"标准随对话漂移"。

### 3.4 状态从日志折叠，不新增事件类型、不用 storage

`core/reduce.js` 的 `itemsFromEvents` 只吃 `tool/call` + `tool/result` 两类既有事件，且**只吃成功的结果**（`data.error` 或 `isError` 一律跳过，否则"被前置条件拒了一次"会凭空记一次核查）。

配套 `stateVersion`：改折叠语义就升版本，旧缓存作废重算——**只是重算，不丢日志**。所以重启、恢复、fork 之后状态仍然正确。

---

## 4. 能直接搬的（成本低、收益确定）

### A1. 「零信息反馈」的确定性判据 —— 建议直接用于 M2 的 `gate_attempt` 判分

`core/skip.js` 的完整实现，约 40 行：

```js
// 去掉空白与常见标点
function normalizeReply(text) { ... }

const NO_INFO_EXACT = new Set([
  '不行','不行啊','还是不行','仍然不行','还是不行啊','不对','还是不对','不好','还是不好',
  '没好','还是没好','没反应','没变化','没变','没用','没有','没成功','不成功','失败',
  '还是失败','不行不行','不会','不会做','看不懂','不知道','不清楚','找不到','没找到','还是不会',
])
const NO_INFO_PREFIX = ['不行','不对','不好','还是不行','还是不对','还是没好','没反应','没成功','不会']

export function isNoInfoFeedback(text) {
  const normalized = normalizeReply(text)
  if (normalized === '') return true
  if (normalized.length > 12) return false          // 长回复一律不算
  if (NO_INFO_EXACT.has(normalized)) return true
  return NO_INFO_PREFIX.some((p) => normalized.startsWith(p) && normalized.length <= 8)
}
```

三条口径值得记：

1. **长回复一律不算**——「里面通常有可核对的现象」
2. **带附件不算零信息**（v0.4.5 修的）：只发一张截图不写字，以前会被判成零信息，三次就触发强制出口。用户按格式只回一张图反而被记失败
3. **一轮只计一次**：用 `pendingNoInfoAt` 这个"待认领"标记——用户先回「还是不行」（计一次），模型随后又判一次不通过，第二次只"认领"不重复加

**为什么这条对我们特别值**：M2-7 要求「先试一步」的结果写 `evidence(grade=0/1, grade_kind='binary')`。这个 grade 从哪来？如果靠模型判断"学生试出来了没有"，就是又一次把判定交给模型。用这套确定性判据，**被拦之后用户回「还是不会」→ grade=0，回了一段推导 → grade=1，零 LLM 调用**。

### A2. 「失败计数两个来源」的口径

F2 的历史教训值得原样抄（SPEC 档2 §F2）：

> v2.1 只数 `coach_verify` 判失败，模型不调它就永远不触发阈值（A5 实测出来的）。

**推广成一条硬规则：任何"计数/阈值"如果依赖模型主动调用某个东西，那个阈值在真实使用中会静默永不触发。** 必须有第二条不依赖模型的输入源。

对我们的直接含义：`gate_log` 的 `gate_uses` 指标不能只靠模型上报，必须由服务端在拦截那一刻自己写。

### A3. 强制出口 + 阈值文案

失败到 3 次，状态块主动给出三个出口，并且**禁止无限追问**：

```
【强制出口】本步已在失败阈值上（3/3）。必须给用户一个明确的出口，三选一：
跳过这一步继续 / 暂停并保存进度 / 换个目标。
不允许无限期重复追问同一件事，也不允许用「我不再回应」这类方式停摆。
```

映射到闸门：拦了 → 试一步 → 没试出来 → 递卡；递卡还不行 → **必须放行**并记 log。这正是 spec §7.5 说的 A2 风险（被拦烦了就开始给问题打掩护）。

### A4. 「依据必须描述结果，不描述意图」

`core/support.js` 里的一段，是实机暴露后改的：

```js
function changeBy(delta, note) {
  const next = clampLevel(level + delta)
  const applied = next - level
  level = next
  if (applied === 0) {
    const bound = delta < 0 ? MIN_SUPPORT_LEVEL : MAX_SUPPORT_LEVEL
    notes.push(`${note}，已${delta < 0 ? '在下限' : '在上限'} ${bound}，不再${delta < 0 ? '降' : '升'}`)
    return
  }
  notes.push(`${note}，${delta < 0 ? '降' : '升'} 1`)
}
```

理由写在注释里：*"A14 第一轮实机（session-38ae3b7b，seq 85）暴露过：熟练用户初始已经是 1，整板块一次过时'降 1'被下限夹住，依据却仍写'降 1'，看起来像算错。依据必须描述结果，不是描述意图。"*

**通用原则**：任何"算出来再渲染给人看"的状态，解释文案说的是**发生了什么**，不是**本来想干什么**。直接适用于 `gate_log` 的「为什么拦/为什么没拦」。

---

## 5. 要改造才能搬的（成本中等，收益需要验证）

### B1. 每轮状态块注入 + 优先级裁剪表

DSH 用 `ctx.systemPrompt.context()` 注入一段每轮重新装配、不累积的上下文。配套一个**固定顺序的裁剪表**（`core/render.js` 的 `BUDGET_STUBS`）：

```
【检索缓存】→【回退记录】/【跳过提醒】→【核查证据】→【环境核查】/【可跑命令】/【位置关系】
```

两轮裁剪：先换短提示，再整行删。**关键行永不裁**：当前步骤/【请执行】/【合格标准】/【所需证据】/【核查结论】/错误提示。作者明说：*"如果【请执行】+【合格标准】本身就超过预算，块会超预算——这是刻意的优先级。宁可贵，不可丢当前步骤和合格标准。"*

**改造要点（对我们）**：

- 我们的 `chat_system.md` 是**刻意逐字不变**的（为了缓存命中，`chat.py` 注释写明"不塞时间戳、不重排、不注入随机 ID——缓存命中与未命中的价差在 50 倍以上"）。**不能把状态块塞进 system 消息**，那会让每轮前缀都变。
- 建议放在 **user 消息正文的最前面**，作为一段独立文本。缺点是要多算 token；优点是缓存不破。
- **预算要小得多**。它的默认是 4000 字符/轮；我们按每轮都注入算，300–600 字符量级才合理（用户对成本敏感）。

### B2. 脚手架递减（支撑等级 1–3）

按表现算一个等级，只影响"讲多细"，**不放松任何核查**：

| 等级 | 名称 | 【请执行】 |
|---|---|---|
| 3 | 手把手 | 具体菜单、按钮、快捷键，按顺序点 |
| 2 | 给要点 | 目标 + 关键操作；具体位置用户自己找 |
| 1 | 放手 | 只给目标、约束和【合格标准】 |

结算规则全在代码里，模型不可写：初始按自报水平映射；一个板块 ≥2 步且零失败无跳过无回退 → 降一级；有跳过/回退/失败≥2 次 → 升一级。**按"已经处理完的板块前缀"结算，与当前停在哪一步无关**——这样回退重做不会被一笔抹掉（"回退是重做，不是失忆"）。

对我们的映射：我们没有"板块/步骤"，但**知识树节点**天然是层级。等级可以由「该 node 下 active 卡数 + 最近 gate_attempt 通过率」算。

**但要小心**：这条一旦上，"他会的题就少拦一点"的心智很容易滑成"闸门被绕过"。它自己的纪律是 **等级只改讲多细，核查标准一个字都不变**。我建议 M2 不做，M3/M4 有数据了再考虑——现在没有 gate_attempt 历史，算出来的是噪声。

### B3. `coach_note` 的「事实区 / 解释区」分离

`core/note.js` 的头部注释：

> 事实区（进度表、跳过、回退、检索）只从 `CoachState` 算，模型在入参里**没有任何**字段能改写它；解释区（复盘、概念、踩坑、下一步）才来自模型。

配套 `normalizeNoteInput` 的入参里**没有任何路径字段**——路径由插件算，模型无法指定目录或文件名。

**我们的 `digest.py` 已经是同构的**（`normalize_items` 不信模型给的 `kind`，按 `signal` 重新判；越界 id 丢弃；一张卡只能进一个主题；没被覆盖的卡进「其余」，一张都不能丢）。这条**不需要搬，是验证我们已经做对了**。

值得补的一点：它的事实区**带枚举、不可写、超上限报错而不静默截断**（"宁可报错，不可截断事实"）。

---

## 6. 不该抄的（以及为什么）

### C1. 9 个 coach_* 工具 / 工具调用循环 —— **不抄，代价不成比例**

它的全部核心机制（`coach_check` 取证 → `coach_verify` 判定 → `coach_advance` 推进）都建立在宿主提供 **function calling** 之上。`tool/result.data.meta` 是状态的唯一来源。

**我们的 `app/llm.py` 完全没有 tools 支持**（grep `tools|function_call|tool_choice` 零命中）。要抄就得先给 LLM 层加 function calling，再给整个 chat 加 agent loop —— M2 会变成 M2 + 一次大重构。

**而且没必要**：我们是服务端，持有编排权。它需要工具是因为模型是编排者；我们的闸门可以在**调模型之前**用 Python 判定，比工具调用更强、更便宜、更确定。

### C2. `stateVersion` 全量重折 —— **不抄，会越来越贵**

它每次升版本就从头折叠整个会话日志。代价可接受是因为单会话的教练工具调用量级很小（几十条）。

我们的 `message` 表会长期增长，全量重折的代价随时间上升。要借这个思路，必须加**增量折叠 + 水位线**（记住"已经折到哪条 message id"）。

### C3. 配置没有 schema 校验 —— **它是踩了坑，别学**

它自己的已知限制第 3 条：

> **配置没有 schema 校验。** 字段只能手改 YAML，写错会**静默回落默认值**（例如把 `failureThreshold` 写成 `"三"`，实际生效的是 `3`）。Plugin Manager 里也没有表单。

这是"不许 import 宿主包"的直接代价。我们的 `app_config` 是 key-value，同样没有校验——**如果要存闸门阈值，必须自己校验并在页面上可见**，不能静默回落。

### C4. 截图软核查 —— **不需要，我们有更好的通道**

它的截图机制极重：Windows-only、GDI + Win32 窗口枚举、`PrintWindow(PW_RENDERFULLCONTENT)` 优先、9 点遮挡检测、`occluded` 时宁可失败也不回退屏幕像素（v0.4.4 修的真 bug：v0.4.3 会把遮挡物截下来当证据）、默认关闭、每张图进会话后**每轮请求都重发**。

这些工程量全是为了"在别人的机器上截一个窗口"。我们已经有多模态输入（`multimodal-not-ocr`：图直接进模型，不做 OCR 中间层），而且用户在手机上拍照上传是**主动行为**，证据质量更高。这条跳过。

### C5. 「不代做」做成守卫 —— **不适用**

它物理拒绝 `write`/`edit`/`apply_patch`（工具名匹配）。我们本来就不给模型写文件的能力，只输出文本。

但有个变体值得记：**「不替学生做题」无法确定性判定**——这跟它自己承认的边界一样：`pwsh`/`bash` 不守卫，因为"命令副作用难以可靠判定"。**能写成 if 的才写 if；写不成 if 的别假装写了。**

---

## 7. 一个反面教材：`coach_note` 的折叠断路（v0.5.0 的真实 bug）

这条比上面所有正面经验都值钱，因为它正好戳中我们自己的老伤。

### 事实

1. `core/machine.js:92` 的 `COACH_TOOLS` 只有 **8 个**，注释还写着 *"教练工具名（折叠时只认这八个）"*：

```js
export const COACH_TOOLS = [
  'coach_plan','coach_check','coach_verify','coach_advance',
  'coach_skip','coach_research','coach_back','coach_pause',
]   // ← 没有 coach_note
```

2. 0.5.0 新增的第 9 个工具 `coach_note`，在 `core/reduce.js:196` 有完整的落库分支 `applyNote`。
3. 但 `reduce.js:87` 和 `reduce.js:235` 两道过滤都是 `if (!COACH_TOOLS.includes(name)) continue` → **`coach_note` 的调用永远进不了折叠**。
4. `core/note-state.js:86` 的保存门 `assertNoteSaveable` 读的是 `state.notes` 里的预览记录。
5. 所以真实会话里：`preview` → 用户说"好" → `save` 时状态里根本没有那条预览 → 抛 `COACH_NOTE_PREVIEW_REQUIRED`。

**结论：`coach_note` 的 `save` 在真实产品路径上不可能成功。**

### 为什么 243 个单测全绿

因为测试直接驱动纯核心：

```js
// test/note-tool.test.js
state = applyNote(state, { mode: 'preview', title: TITLE }, 20, config)
state = applyNote(state, { mode: 'save', title: TITLE, path: 'a.md', bytes: 10 }, 22, {})
```

绕过了 `foldItems`。而 `_ref/smoke-coach.mjs`（43KB 装配冒烟）**对 `coach_note` 零覆盖**——grep 只有测试夹具文件 `notes.txt`。

### 对我们的直接教训

这跟我们 memory 里 `sdd-pipeline-real-numbers-2026-11` 记的「任务审查抓的 10 条里 7 条是空守卫」是同一个病根：

> **单测测的是"函数对不对"，不是"装配通不通"。**

M2 闸门落地时必须有一条测试**从 HTTP 入口打到数据库**（`POST /api/chat` → gate_log 落行 → 下一轮读到状态），不能只测 `gate.decide()` 这个纯函数。

---

## 8. 对 M2 闸门的三条具体建议

### 建议 1：闸门判定放在 LLM 之前，不放在提示词里

`app/services/chat.py` 的 `send_turn` / `stream_turn` 都是"拼 messages → 调模型"。闸门插在这一步之前：

```
用户消息落库
  → gate.decide(conn, session, text)   ← 纯 Python：FTS5 + node 匹配 + 阈值
  → decision = block / pass
  → 拦：注入「先试一步」指令，不注入卡内容
  → 放：正常拼 messages
  → 调模型
```

理由：它的实测数字（应该核查的 5 次只发生 1 次）说明提示词级触发不可靠；而我们是服务端，本来就不需要模型决定拦不拦。

**顺带好处**：`gate_log` 的 `decision` / `score` / 阈值由代码写，模型无法美化——正好满足 spec M2-6 出口「能回答为什么拦/为什么没拦」。

### 建议 2：三段顺序用 append-only 行推导，不加状态表

M2-3 要求「先试一步 → 再递卡 → 最后给跳转」不可换序。这三段跨轮次，需要一个"当前在第几段"的记忆。

**不需要新表**。`gate_log` + `evidence` 已经够：

| 当前推导状态 | 判据 |
|---|---|
| 等待学生尝试 | 最近一条 `gate_log.decision='block'` 之后，没有 `evidence(kind='gate_attempt')` |
| 已尝试，待递卡 | 有 `gate_attempt` 且 `grade=0`，且其后无递卡记录 |
| 已递卡 | 有 `gate_attempt` 之后的递卡记录 |
| 已放行 | 有 `gate_open` 或 `grade=1` |

这跟它「状态全部从会话日志折叠、不新增事件类型」是同一个思路，而且我们的表已经建好了（`0001_init.sql` 里 `evidence.kind` 的 CHECK 已经允许 `gate_attempt` / `gate_open`）。

### 建议 3：「先试一步」的文本要在拦截那一刻定死，不能每轮重生成

它的对应纪律是 `planAcceptedAt`：

> 计划一旦被接受（`planAcceptedAt !== null`），`coach_plan` 在后续阶段一律失败，所以"合格标准不得每轮重新发挥"是代码里的 if。

闸门的「先试一步」同理。两个实现选项：

- **便宜版（建议 v1）**：`trigger_text` + 模板拼出来，零 LLM 调用。卡片的 `trigger_text` 本来就要求"写眼睛看到的东西"，直接可用作提示。
- **贵一点**：抽卡时顺带生成一个 `probe` 字段冻进卡里，拦截时直接取。好处是措辞更好，代价是一次迁移 + 抽卡提示词改动。

**不要**在每次拦截时调一次 LLM 生成 —— 那是每次拦截都花钱，而且每轮措辞会漂移。

---

## 9. 一句话各自的定位

| | DSH-Coach-mode | 学习星图 |
|---|---|---|
| 编排者 | 宿主，模型调工具 | 服务端，Python 编排 |
| 状态的真相源 | 会话日志（折叠重算） | SQLite（本来就是真相） |
| 它的价值 | **用一个月、14 个版本、243 个测试换来的「提示词哪里不够用」的实测数据** | 用这套数据把闸门一次做对 |

---

## 附：本地取证路径

| 文件 | 位置 |
|---|---|
| 仓库 README | `.cache/dsh-coach/raw/README.md` |
| bundle 行为/配置/27 条限制 | `.cache/dsh-coach/raw/bundle/README.md` |
| 状态机 | `.cache/dsh-coach/raw/core/machine.js` |
| 六条硬前置（核查核心） | `.cache/dsh-coach/raw/core/verify.js` |
| 计划受理锁 | `.cache/dsh-coach/raw/core/plan.js` |
| 支撑等级结算 | `.cache/dsh-coach/raw/core/support.js` |
| 零信息判据 | `.cache/dsh-coach/raw/core/skip.js` |
| 状态块渲染 + 预算裁剪表 | `.cache/dsh-coach/raw/core/render.js` |
| 折叠（含 coach_note 断路处） | `.cache/dsh-coach/raw/core/reduce.js` |
| 人设提示词原文 | `.cache/dsh-coach/raw/prompt/02-coach-prompt.md` |
| 档2 SPEC（Q1–Q7 拍板 + 版本路线） | `.cache/dsh-coach/raw/SPEC-档2-教练模式.md` |
| 档3 SPEC（coach_note 契约 + A17 验收） | `.cache/dsh-coach/raw/SPEC-档3-学习记录.md` |
