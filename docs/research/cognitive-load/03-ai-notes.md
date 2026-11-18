# 03 AI 笔记工具：AI 产物的归宿与消费界面

- 日期：2026-11-17
- 本轮只查一件事：AI 一次产出很多东西时，产品把它们放在哪、要不要用户逐条处理、有没有收件箱/摘要/批量动作、是 push 还是 pull。
- 信源口径：除特别标注外均为**官方文档/官网原文**；每条带 URL 与访问日期。页面多未标注发布日期，以访问日期为准。

## 一句话结论

查到的六款产品里，**没有一款为 AI 产出物设「全局收件箱」**：AI 结果默认停留在**临时对话流或内联建议**里，只有用户在当前使用现场显式点「存为卡片 / 接受 / 插入」才进入知识库；批量动作（多选整理、自动归类）只用于**整理已有笔记**，不用于审批 AI 产物。换言之，它们用「不落地」而不是「事后清理」来控制 AI 产物的堆积，代价是 AI 产出复用率低、依赖用户当场判断。

## 逐个体

### NotebookLM

- 它面对的问题：未查到（Google 全域在本机网络不可达，见「未查到」节）。
- 机制：**未查到**。`https://notebooklm.google/` 与 `https://support.google.com/notebooklm/?hl=en` 均连接超时，未取得任何可引用页面。
- 落在哪个环节：未查到。
- 代价或已知失效：未查到。
- 对 starmap 的可迁移点：**本轮不提出**（无信源，不用记忆补写）。

### Notion AI

- 它面对的问题：AI 能力要嵌进已有的页面/数据库体系，而不是另开一个「AI 结果区」。
- 机制：
  - 内联编辑：AI 改写后给出 **accept / discard / try again** 三选一，用户逐处决定。【官方原文·https://www.notion.com/help/notion-ai-faqs·访问 2026-11-17】
  - AI block：页面里放一个可持续存在的块，点 **Generate** 重新生成，输出直接留在该块位置。【同上】
  - Notion Agent：可代用户创建/编辑页面与数据库；帮助中心单列「Review & approve plans before Notion AI runs」，即**先审计划再执行**，不是逐条审产物。【同上】
  - 数据库 Autofill：自动填充数据库属性；文档未说明是否逐条确认。【同上】
  - AI Meeting Notes（beta）：转录并总结会议，产物进入工作区、可被搜索。【同上】
- 落在哪个环节：**生成 + 入库同点发生**（页面/块/数据库行内）；呈现即所在页面；没有独立「待处理」界面。
- 代价或已知失效：确认粒度是「单处改动」，没有「本页 AI 建议全部接受」之类的批量；Agent 的计划审批只覆盖执行前，执行后的产物仍需在页面里自行检查。
- 对 starmap 的可迁移点：
  1. **高**：确认动作放在产物所在位置（卡在右栏就在右栏决定），不要另建「待确认清单」页面。
  2. **中**：区分「计划级审批」与「产物级审批」——批量生成前先让用户批准「这次要抽哪几条/哪一类」，可替代逐张卡审批。
  3. **中**：AI block 式「可再生」产物：先给低成本草稿，用户需要时再刷新，而不是一次生成终稿逼用户裁决。

### Mem

- 它面对的问题：用户不想整理，希望 AI 自动组织并主动召回。
- 机制：
  - **Heads Up**：创建或打开笔记时，右侧栏自动浮现相关笔记（Meeting Timeline / Related Topic Bundle / Related Collections），无需打标签；官方明确「Not yet」不可自定义，称其「intentionally opinionated」。【官方原文·https://help.mem.ai/features/heads-up·访问 2026-11-17】
  - **Bulk Actions**：多选后可 **Organize**（选集合）、**Auto-organize**（Mem 自行选择甚至新建集合）、Chat、Delete。【官方原文·https://help.mem.ai/features/bulk-actions·访问 2026-11-17】
  - **Clean Up**：AI 改写以蓝字/红删除线 diff 呈现，操作为 **Accept / Refine / X（取消）**，接受前原文不变，可撤销与版本回滚。【官方原文·https://help.mem.ai/features/clean-up·访问 2026-11-17】
  - 生命周期：Trash「auto-clears after 30 days」。【官方原文·https://help.mem.ai/llms.txt·访问 2026-11-17】
- 落在哪个环节：生成（Clean Up 内联）→ 入库（接受即改原文）→ 呈现（Heads Up 侧栏主动浮现）→ 处理（批量归类）。
- 代价或已知失效：**产品将于 2027-01-15 关停，2026-12-18 起笔记只读**（官网顶部公告）。其「自动组织」能力随产品消失，不能作为长期依赖的范本。【官方原文·https://help.mem.ai/·访问 2026-11-17】
- 对 starmap 的可迁移点：
  1. **高**：用「侧栏自动浮现相关卡」替代「待确认列表」——把卡做成**当前情境的伴随信息**（pull/ambient），而不是待办队列（push）。
  2. **中**：批量动作按「一组」处理（多选 → 自动归类），一次决策覆盖 N 条，正是 S2 清库存需要的粒度。
  3. **低**：AI 改写的 Accept/Refine/Cancel 适合「单条精修」，不适合十几张卡的总量。

### Tana

- 它面对的问题：把笔记变成有类型（supertag）的结构化节点，并让 AI/agent 在节点上干活。
- 机制：
  - **AI Chat**：在任意节点下按空格，以该节点为上下文开聊；或在 AI chats 侧栏独立开聊，用 `@` 引节点。【官方原文·https://tana.inc/docs·访问 2026-11-17】
  - **AI Agents**：自定义 system prompt 的聊天代理，表现为「打在 tagged node 上的按钮」或命令菜单项。【同上】
  - **Command nodes**：把动作串成自动化，可从命令行运行、挂在 supertag 上、或自动触发。【同上】
  - 会议代理（Tana Meetings，与 Tana Outliner 分开的产品）：代理在会中先问 **Yes / Not now** 再动手，产出如 Gmail 草稿标注「Send when you're happy with it」。【官方原文·https://tana.inc/·访问 2026-11-17】
- 落在哪个环节：生成（聊天/命令节点）→ 入库（结果成为节点或外部草稿）→ 处理（命令节点自动化）。
- 代价或已知失效：AI 结果是聊天消息或节点，**没有集中收件箱**；能否批量接受未见文档。Tana「Inbox」默认行为未查到（daily notes 文档页返回错误页）。
- 对 starmap 的可迁移点：
  1. **高**：代理在执行前用一句「要不要做」确认（Yes/Not now），把审批前移到**动作发生点**，而不是事后审 N 条产物。
  2. **中**：卡可以像 supertag 一样带类型与字段，让「同类卡」自动成集合，天然分组，减少逐张阅读。
  3. **低**：命令节点式自动化适合固定流程，不适合元知识卡的语义判断。

### Reflect

- 它面对的问题：每日笔记 + 双链的极简笔记流，AI 只做可选增强。
- 机制：
  - AI 是**可选**功能，用户自带 API key，请求直连模型商。【官方原文·https://reflect.app/·访问 2026-11-17】
  - 选中文本/提问后，AI 结果提供 **Re-run / Insert / Copy / Replace** 四个动作；回答带指向源笔记的链接；支持保存自定义 prompt。【同上】
  - 可转录语音笔记、从会议记录提取要点与行动项。【同上】
- 落在哪个环节：生成与呈现都在当前笔记内；只有用户点 Insert/Replace 才改变笔记。
- 代价或已知失效：没有队列、没有摘要收件箱；AI 产出不点 Insert 就等于没发生（复用率依赖用户当场判断）。
- 对 starmap 的可迁移点：
  1. **高**：「草稿默认不改变正文，一键 Insert 才生效」——与 starmap 的 draft→确认同构，但把入口收敛到当前上下文而非独立列表。
  2. **低**：Re-run 成本低，可鼓励用户对不满意的卡「再生成」而不是勉强确认。

### Heptabase

- 它面对的问题：线性 AI 对话难以形成知识结构，需要把要点放回空间里组织。
- 机制：
  - 白板内开 **Chat**；AI 回答带引用（可跳到 PDF 段落/视频时间戳）。【官方原文·https://wiki.heptabase.com/work-with-ai·访问 2026-11-17】
  - 满意时点 **New card** 存为卡片；或把消息**拖到白板**上再编辑、批注。【同上】
  - 悬停卡片出现 **AI action buttons**（默认或自定义动作）。【同上】
  - **Research a topic**：上传 PDF/YouTube/docx/图片后一键生成新白板并解析，AI 回答可逐条存卡。【同上】
  - **Chat with your entire Space** 默认开启：提问时自动跨整个空间检索。【同上】
- 落在哪个环节：生成（白板内聊天）→ 入库（显式 New card/拖拽）→ 呈现/处理（白板空间人工摆放）→ 留存（卡片数据库）。
- 代价或已知失效：**入库完全靠人工逐条提升**，没有批量「全部存卡」；卡片多了以后依靠白板/分区人工整理，整理成本随数量线性上升。
- 对 starmap 的可迁移点：
  1. **高**：AI 产出先待在「对话/暂存层」，只有用户认为有用才升级为卡——**默认不入库**，从根上消灭待确认堆积。
  2. **中**：「引用可回溯」让用户敢快速略过：不读全卡也知道它从哪来、何时该回来查。
  3. **低**：空间摆放是人工组织，不适合纯文本卡库。

### Readwise Reader

- 它面对的问题：阅读材料分散，标注与回顾要跨应用。
- 机制：
  - Reader 汇总文章/PDF/EPUB/视频等，所有高亮与笔记自动同步到 Readwise Highlights 库。【官方原文·https://docs.readwise.io/reader·访问 2026-11-17】
  - **Ghostreader**：AI 助手在当前文档的 Chat 侧栏内响应，可对全文或选中文本用预设/自定义 prompt，回答带引用；网页与桌面端有跨全库的 **Global Ghostreader**。【官方原文·https://docs.readwise.io/reader/guides/ghostreader/overview·访问 2026-11-17】
- 落在哪个环节：生成与呈现都在阅读时的 Chat 侧栏；只有高亮/笔记（人产生的）进入长期库，AI 回答本身不自动入库。
- 代价或已知失效：**Daily Review 的具体机制未查到**（文档路径返回登录墙/404，未取得可引用说明）；AI 摘要不进入复习流，复用依赖用户回看对话。
- 对 starmap 的可迁移点：
  1. **中**：AI 回答留在「阅读现场」的侧栏，不污染长期库；长期库只收人明确标记的内容。
  2. **低**：若要做 digest，可借鉴「每日定量回顾人产生的条目」，而非回顾 AI 生成物。

### Obsidian

- 它面对的问题：本地纯文本、长期可迁移，不绑定任何云服务。
- 机制：
  - 笔记以本地 Markdown 存储；官方提供 Graph（可视化笔记关系）、Canvas、上千社区插件与开放 API。【官方原文·https://obsidian.md/·访问 2026-11-17】
  - **原生无 AI**：官网首页未提供 AI 功能；AI 能力由社区插件补齐（具体插件形态本轮未取得可引用文档）。【同上】
- 落在哪个环节：产品本身不生成 AI 产物，因此没有入库/呈现/处理策略；一切取决于所装插件。
- 代价或已知失效：Graph 官方定位是「Visualize the relationships... Find hidden patterns」，属于**可视化**而非工作流/消费界面；其实际用途与局限未见官方量化说明（未查到）。
- 对 starmap 的可迁移点：
  1. **中**：核心库保持纯文本/可导出，AI 层可插拔——降低对单一 AI 机制的依赖（对照 Mem 关停）。
  2. **低**：graph 只能「看关系」，不能代替「决定哪些卡该现在看」。

## 横向对比

| 产品 | AI 产出物 | 落在哪个界面 | 要逐条处理吗 | inbox / digest / 批量动作 | push / pull |
|---|---|---|---|---|---|
| NotebookLM | 未查到 | 未查到 | 未查到 | 未查到 | 未查到 |
| Notion AI | 改写建议、AI block 输出、Agent 建的页面/数据库、会议纪要 | 页面内联 / 块 / 数据库行 | 单处 accept/discard/retry；Agent 先审计划 | 无 AI 收件箱；无批量接受 | 内联 push（仅当前编辑处） |
| Mem | 改写 diff、自动归类的集合、相关笔记浮现 | 笔记内 diff / 右侧 Heads Up 栏 | Clean Up 单条 Accept；归类可批量 | 有批量多选 + Auto-organize；无 AI 待办箱 | Heads Up 为环境式 push；其余 pull |
| Tana | 聊天回答、agent 动作、命令节点结果 | 节点下聊天 / tagged node 按钮 / 命令菜单 | 未见批量；会议代理先问 Yes/Not now | 无集中收件箱（Inbox 默认行为未查到） | 动作点 push + 聊天 pull |
| Reflect | 改写、要点提取、问答 | 当前笔记内 | 单条 Insert/Replace | 无 | pull |
| Heptabase | 带引用回答、可存为卡片 | 白板内 Chat | 逐条 New card/拖拽，无批量 | 无收件箱；有「New card」单条提升 | pull（空间内） |
| Readwise Reader | 摘要/释义/问答 | 文档右侧 Chat | 不入库，无需处理 | 无 AI inbox；Daily Review 未查到 | pull |
| Obsidian | 无原生 AI（插件决定） | 插件决定 | 插件决定 | 插件决定 | 插件决定 |

## 未查到 / 不确定

1. **NotebookLM 全部机制未查到**：`notebooklm.google`、`support.google.com/notebooklm` 均连接超时；尝试的第三方文章页面返回 404/被拦截。未取得 sources→notes/guides、audio overview、mind map 的任何可引用说明，不用记忆补写。
2. **Tana 的 Inbox 默认行为未查到**：`tana.inc/learn/features/daily-notes` 返回 Next.js 错误页；仅确认 AI Chat/Agents/command nodes 的存在。
3. **Readwise Daily Review 未查到**：`docs.readwise.io/readwise/guides/daily-review`、`docs.readwise.io/highlights/guides/daily-review` 未取得正文，`readwise.io/dailyreview` 为登录页。
4. **Obsidian AI 插件的具体形态与 graph 局限未查到**：插件目录页为客户端渲染，未取得可引用条目；graph 仅有官方一句定位。
5. **「AI 草稿自动过期」在查到的产品中均未见明确文档**；唯一明确的自动清理是 Mem 的 Trash 30 天，针对已删除笔记，不是 AI 待确认产物。
6. **Notion 数据库 Autofill 是否逐条确认**：官方 FAQ 未说明。
7. 未核验各产品实际 UI 行为，仅依据官方文档/官网文案；文档可能滞后于产品。

## 来源（URL 列表）

- https://www.notion.com/help/notion-ai-faqs （官方，访问 2026-11-17）
- https://mem.ai/ （官方，访问 2026-11-17）
- https://help.mem.ai/ （官方，访问 2026-11-17；含 2027-01-15 关停公告）
- https://help.mem.ai/llms.txt （官方文档索引，访问 2026-11-17）
- https://help.mem.ai/features/heads-up （官方，访问 2026-11-17）
- https://help.mem.ai/features/bulk-actions （官方，访问 2026-11-17）
- https://help.mem.ai/features/clean-up （官方，访问 2026-11-17）
- https://tana.inc/ （官方，访问 2026-11-17）
- https://tana.inc/docs （官方，访问 2026-11-17）
- https://reflect.app/ （官方，访问 2026-11-17）
- https://heptabase.com/ （官方，访问 2026-11-17）
- https://wiki.heptabase.com/work-with-ai （官方 wiki，访问 2026-11-17）
- https://docs.readwise.io/reader （官方，访问 2026-11-17）
- https://docs.readwise.io/reader/guides/ghostreader/overview （官方，访问 2026-11-17）
- https://obsidian.md/ （官方，访问 2026-11-17）
- 失败/无内容：https://notebooklm.google/、https://support.google.com/notebooklm/?hl=en、https://en.wikipedia.org/wiki/NotebookLM、https://zapier.com/blog/notebooklm/（404）、https://tana.inc/learn/features/daily-notes（错误页）、https://docs.readwise.io/readwise/guides/daily-review、https://readwise.io/dailyreview（登录页）
