# 02 AI 记忆架构：写入闸门、合并与检索

- 日期：2026-11-17
- 范围：只查「记不记、合不合、什么时候取出来」的机制与参数；不核验真伪，不重复 FSRS / 闸门 / 选型报告
- 读法：每条事实后标【信源 URL；日期；官方原文/官方文档/推断】。查不到的单列在文末，不用常识补

## 一句话结论

这批系统**没有一家把「逐条人工批准」当作写入闸门**：闸门全部前移到模型侧（抽取时判价值、NOOP、相似度阈值、token 压力），人只在事后看到一份「索引」并可按需展开；真正省认知带宽的手段不是「让用户决定」，而是**默认写入 + 可撤销 + 只呈现索引行 + 按需取详情**。

## 逐个体

### Generative Agents（斯坦福小镇）

- **它面对的问题**：agent 要像人一样记得经历过的事，并能从琐碎观察里得出高层判断。
- **机制（具体公式/阈值/操作/默认值）**：
  - **memory stream**：用自然语言记录观察；每条记忆对象带描述、创建时间、最近访问时间、重要性分数。【信源：https://ar5iv.labs.arxiv.org/html/2304.03442 ；2023-10（UIST '23，arXiv 2304.03442）；官方论文】
  - **检索打分**：`score = α_recency·recency + α_importance·importance + α_relevance·relevance`，三项先 min-max 归一到 [0,1]，**所有权重 α 都设为 1**。【同上】
  - **recency**：自「上次被检索」起，按沙盒游戏小时做指数衰减，**decay factor = 0.995**（按公式推算半衰期约 138 游戏小时 ≈ 5.8 天，此半衰期为推断）。【同上】
  - **importance**：记忆创建时让 LLM 打 1–10 整数分；提示词示例：打扫房间 = 2，约喜欢的人出去 = 8。【同上】
  - **relevance**：记忆文本 embedding 与「查询记忆」embedding 的余弦相似度。【同上】
  - **取多少**：对全部记忆打分排序，取「能塞进 LLM 上下文窗口」的 top-ranked 条数，**没有固定 k**。【同上】
  - **reflection 触发**：当「最近感知事件的重要性分数之和」**超过 150** 时触发；实测约**每天 2–3 次**。【同上】
  - **reflection 产出**：取**最近 100 条**记录 → 让 LLM 生成「3 个最显著的高层问题」→ 以问题为查询检索相关记忆 → 让 LLM 输出「5 条高层洞见」并**标注引用的记忆编号** → 作为 reflection 写回 memory stream，带指向原记忆的指针；reflection 还可以再对 reflection 反思。【同上】
  - **删除/归档**：论文未描述删除或衰减清理，memory stream 只增不减，衰减只影响排序。【同上】
- **落在哪个环节**：生成（importance 打分）、入库（reflection 回写）、呈现/处理（检索排序）、留存（无清理）。
- **代价或已知失效**：论文自陈最常见错误是「检索不到相关记忆」「编造记忆细节」「继承 LLM 的过度正式语气」；重要性由 LLM 一次打分，未校准。【同上】
- **对 starmap 的可迁移点**：
  1. **【高】把「重要性」改造成「情境触发强度」在生成时打分**，并作为后续是否打扰用户的唯一排序信号；不要用「用户确认」当质量分。
  2. **【高】用「累计分数阈值」触发合并，而不是按时间/按条数触发**：当未处理卡的重要性之和越过阈值，跑一次「3 问 → 5 洞见」的反思，产出带引用的上层卡（星座），把多张卡压成一张。
  3. **【中】检索不设固定 k，按「预算能装下多少」截断**；对 starmap 即「本次只展开到注意力预算为止」。

### MemGPT

- **它面对的问题**：LLM 上下文窗口固定，长对话必然溢出。
- **机制（具体公式/阈值/操作/默认值）**：
  - **main context** = system instructions（只读）+ working context（固定大小、可读写、只能通过函数调用改）+ FIFO queue（滚动消息历史）。【信源：https://ar5iv.labs.arxiv.org/html/2310.08560 ；2023-10（arXiv 2310.08560）；官方论文】
  - **external context** = recall storage（消息数据库，永久保存）+ archival storage（任意长度文本的读写库）。【同上】
  - **写入路径**：新消息先追加到 FIFO queue，同时把「收到的消息 + 生成的回复」写入 recall storage；通过函数检索到的旧消息会被追加到 queue 尾部重新进入上下文。【同上】
  - **memory pressure 预警**：当 prompt tokens 超过上下文窗口的 **70%（warning token count，示例值）**，queue manager 插入一条系统消息警告「即将驱逐」，让 LLM 有机会先把重要信息写进 working context 或 archival storage。【同上】
  - **flush 触发**：当 prompt tokens 超过 **100%（flush token count，示例值）**，驱逐**约 50%** 的消息，并用「旧递归摘要 + 被驱逐消息」生成新的**递归摘要**，放在 queue 首位；被驱逐消息仍永久留在 recall storage，可再检索。【同上】
  - **谁决定**：记忆编辑与检索**完全由 LLM 通过函数调用自主决定**；系统指令里给函数 schema，解析器校验参数，运行时报错（如 working context 已满）回灌给模型自我修正；检索调用做**分页**防溢出。【同上】
  - **未给具体检索 top-k**：检索由模型自己发查询，论文未规定固定条数。【同上】
- **落在哪个环节**：生成（模型决定调用）、入库（working/archival 写入）、呈现（重新入队）、处理（驱逐+摘要）、留存（recall 永久）。
- **代价或已知失效**：所有记忆操作都是额外 LLM 调用，成本高；依赖模型正确使用函数；70%/100%/50% 是「示例值」而非硬编码默认值。【同上】
- **对 starmap 的可迁移点**：
  1. **【高】把「待确认队列」当 FIFO，设两级水位**：到预算 70% 时只发一条「该压缩了」的系统提示并允许批量处理；到 100% 时强制「驱逐 + 递归摘要」，而不是继续堆卡。
  2. **【高】三层分离**：常驻工作区（少量核心卡）/ 召回库（按需搜索）/ 归档库（永久可查）。卡从工作区消失 ≠ 被删除。
  3. **【中】驱逐时生成「递归摘要」**：旧摘要 + 本次被驱逐的卡 → 新摘要，保证压缩不丢主线。

### Mem0（论文）与 Mem0（现行文档）

- **它面对的问题**：多会话长对话里，既要记住事实，又要避免重复和矛盾。
- **机制（论文：抽取 → 更新）**：
  - **抽取输入**：新消息对 `(m_{t-1}, m_t)` + 全对话摘要 S + 最近 m 条消息；实验取 **m = 10**；LLM 抽取候选事实集合 Ω。【信源：https://ar5iv.labs.arxiv.org/html/2504.19413 ；2025-04（arXiv 2504.19413）；官方论文】
  - **更新判定**：对每条候选事实，先用 embedding 检索 **top s = 10** 条语义相似记忆；把「候选 + 这 10 条」交给 LLM，由 LLM 通过 tool call 在四个操作中选一个：**ADD**（无语义等价记忆）、**UPDATE**（用补充信息扩充已有记忆）、**DELETE**（新信息与旧记忆矛盾）、**NOOP**（无需改动）。**不用单独分类器**，靠 LLM 推理直接选。【同上】
  - **实验配置**：GPT-4o-mini 作推理引擎；向量库用 dense embedding。【同上】
  - **graph 版 Mem0^g**：有向带标签图 G=(V,E,L)；节点=实体（人/地点/事件），边=关系三元组，标签=实体类型；新三元组到来时，对源/目标实体算 embedding，搜索**相似度高于阈值 t** 的已有节点（论文**未给 t 的具体数值**）；冲突检测由 LLM update resolver 判定，把过时关系**标记为 invalid 而不是物理删除**，以支持时间推理；检索双路：实体锚点子图 + 全查询 embedding 对三元组文本打分、超过可配置阈值后按相似度降序返回。【同上】
  - **论文数字**：LLM-as-Judge 相对 OpenAI memory **提升 26%**；graph 版整体再高约 **2%**；相比 full-context **p95 延迟低 91%**、**省 >90% token**。开放域 Zep 最高（F1 49.56 / J 76.60），Mem0^g J 75.71，Mem0 J 72.93；时间推理 Mem0^g F1 51.55 / J 58.13，Mem0 J 55.51，OpenAI <15%（论文归因于多数记忆缺时间戳）。【同上】
- **机制（现行产品文档，与论文有分叉）**：
  - **写入默认 ADD-only、累加**：文档明确「新记忆加入时不覆盖、不删除已有记忆」；平台与 OSS 的能力表都写 `ADD-only; memories accumulate`。论文里的 UPDATE/DELETE/NOOP 自动判定，在当前文档中改为**由应用显式调用** `update` / `delete`。【信源：https://docs.mem0.ai/core-concepts/how-it-works.md 、https://docs.mem0.ai/core-concepts/memory-operations/add.md ；访问 2026-11-17；官方文档】
  - **抽取管线**：context lookup（查相关旧记忆避免重复）→ LLM 抽事实 → 去重 + embedding → 实体抽取（平台侧实体成为 Graph Memory 节点）。【信源：https://docs.mem0.ai/core-concepts/how-it-works.md ；访问 2026-11-17；官方文档】
  - **检索默认值**：`top_k = 10`（范围 1–1000）、`threshold = 0.1`（传 0.0 关闭）、`rerank = false`；多信号融合：semantic / keyword / entity / temporal。【信源：https://docs.mem0.ai/api-reference/memory/search-memories.md 、https://docs.mem0.ai/core-concepts/memory-operations/search.md ；访问 2026-11-17；官方文档】
  - **更新/删除**：按 `memory_id` 显式更新；批量更新单次最多 **1000** 条；标记 `immutable` 的记忆不能改，只能删后重加。【信源：https://docs.mem0.ai/core-concepts/memory-operations/update.md ；访问 2026-11-17；官方文档】
  - **过期**：可选 `expiration_date`（YYYY-MM-DD）；过期记忆默认从 `search` 和 `get_all` 隐藏，传 `show_expired` 才显示，按 ID 取仍返回。【信源：https://docs.mem0.ai/core-concepts/memory-operations/add.md ；访问 2026-11-17；官方文档】
  - **未给**：`threshold t`（graph 节点相似度）与生产环境「相似到何种程度算等价」的具体阈值。【论文/文档均未给】
- **落在哪个环节**：生成（抽取）、入库（四操作 / ADD-only）、呈现（检索）、处理（冲突标记）、留存（过期）。
- **代价或已知失效**：论文四操作需要每条候选都跑一次「检索 + LLM 判定」，成本高；现行文档退回 ADD-only 后，重复与矛盾要靠应用自己收拾（文档也警告混用 `infer=False` 会产生重复）。【信源同上；分叉为对比推断】
- **对 starmap 的可迁移点**：
  1. **【高】把 NOOP 做成显式的一等操作**：新卡先与「最相似的 10 张已有卡」比对，模型明确输出 ADD / MERGE / NOOP；NOOP 不产生待确认项，直接消失。
  2. **【高】默认 additive + 事后可撤，而不是事前逐条批准**：矛盾时「标记失效」而非删除，保留时间线；这正是「默认转正 + 事后可撤」的现成先例。
  3. **【中】`top_k=10`、`threshold=0.1`、`rerank=false` 可作为闸门检索的初始默认值**，再按卡库规模调。

### A-MEM

- **它面对的问题**：现有记忆系统的结构和操作是预定义的，不能随新经验自组织。
- **机制（具体公式/阈值/操作/默认值）**：
  - **笔记结构**：`m_i = {c_i, t_i, K_i, G_i, X_i, e_i, L_i}`：原文、时间戳、LLM 生成的关键词、标签、上下文描述、embedding、链接集合；embedding = 编码器(concat(原文, 关键词, 标签, 上下文))。【信源：https://ar5iv.labs.arxiv.org/html/2502.12110 ；2025-02（arXiv 2502.12110）；官方论文】
  - **链接生成**：新笔记对全部旧笔记算余弦相似度，取 **top-k 最近邻**，再由 LLM 判断「是否建立连接」；**不用固定相似度阈值**，embedding 只做初筛。【同上】
  - **memory evolution**：对 top-k 邻居中的每一条，LLM 根据「新笔记 + 其他邻居 + 旧笔记」决定是否**改写它的上下文、关键词、标签**；改写后的新版本**替换**旧版本。不是删除，是元数据回写。【同上】
  - **检索**：查询 embedding 与所有笔记算余弦，取 **top-k**；主实验 **k = 10**，按类别调参；附录给出的 GPT-4o-mini 配置为 single-hop 40、multi-hop 40、temporal 50、open-domain 50、adversarial 40；Qwen/Llama 多为 10–50。embedding 模型 all-MiniLM-L6-v2。【同上】
  - **成本**：每次记忆操作约 **1,200 tokens**，比 LoCoMo / MemGPT（约 16,900 tokens）省 **85–93%**；单次操作 <$0.0003；GPT-4o-mini 平均 **5.4 秒**，本地 Llama 3.2 1B **1.1 秒**。【同上】
  - **删除/衰减**：无。【同上】
- **落在哪个环节**：生成（关键词/标签/上下文）、入库（链接 + 回写旧卡）、呈现（top-k 检索）。
- **代价或已知失效**：每条新记忆都可能触发多次 LLM 改写，写入成本远高于纯向量库；改写旧笔记可能引入漂移，论文未量化。【推断，基于机制】
- **对 starmap 的可迁移点**：
  1. **【高】新卡入队时回写旧卡**：不只判断「是否重复」，而是让新卡更新旧卡的标签/上下文，使「星座」在使用中自动生长，而不是靠一次性聚类。
  2. **【高】卡必须有结构化字段（关键词/标签/一句上下文），embedding 用「原文+字段」拼接**；纯标题向量不足以支撑「遇到什么情况」的检索。
  3. **【中】只和 top-10 邻居比对即可**，不必全库两两比较。

### ChatGPT memory（官方 FAQ）

- **未查到**。help.openai.com 在本机网络下返回 `{"error":{"code":"unsupported_country_region_territory"...}}`（地区封锁），WebSearch 对该 URL 无结果；因此**没有拿到官方原文**，不填写「何时保存 / 用户看到什么 / 如何关闭 / 是否每日推送」的任何细节。【尝试日期：2026-11-17；失败证据：fetch_js 渲染结果 `unsupported_country_region_territory`】
- 可确认的只有：该 FAQ 的官方 URL 为 https://help.openai.com/en/articles/8590148-memory-faq ，本机不可达。
- **对 starmap 的可迁移点**：本轮无法给出；不用记忆补。

### claude-mem

- **它面对的问题**：编码 agent 每次新会话从零开始，重复读文件、重复问、重复踩坑。
- **机制（具体公式/阈值/操作/默认值）**：
  - **采集**：hooks 把每次工具调用（读/改/跑）交给本地 worker；Claude Code 侧挂 Setup、SessionStart、UserPromptSubmit、PreToolUse、PostToolUse、PostToolUseFailure、Stop、SubagentStop、SessionEnd。【信源：https://github.com/thedotmack/claude-mem ；访问 2026-11-17；官方仓库 README】
  - **压缩**：第二个 agent（observer）把工具活动写成**短 observations**；**会话结束时写一份 summary**。【同上】
  - **存储**：SQLite（`~/.claude-mem/claude-mem.db`，存 sessions / observations / summaries）+ Chroma 做语义检索，叠加在 SQLite 关键词检索之上。【同上】
  - **会话注入**：**从项目的第二次会话开始**，新会话开头拿到一份「与本项目相关的 observations 的紧凑索引」，**详情只在需要时拉取**；不在会话开始时灌全量。【同上】
  - **索引行成本**：索引行约 **50–100 tokens/条**，完整记录约 **500–1,000 tokens/条**，相差约 10 倍；示例 `search(..., limit=10)`。【同上】
  - **四层渐进披露**：Layer 1 Search（索引）→ Layer 2 Timeline（时间线上下文）→ Layer 3 Get Observations（详情）→ Layer 4 Get Tool Uses（原始证据）；文档示例：50 条 observation 的索引约 **800 tokens**，传统做法一次灌 **35,000 tokens**；展开一条 observation 约 **120 tokens**。【信源：https://docs.claude-mem.ai/progressive-disclosure ；访问 2026-11-17；官方文档】
  - **敏感过滤**：`<private>` 标签包住的内容不存储。【信源：https://github.com/thedotmack/claude-mem ；访问 2026-11-17；官方仓库 README】
  - **针状观察**：类型含 `decision`、`bugfix`、`security_alert`、`sensitive`；某些宿主（Grok Bot）把它们按日期写成 `[awareness]` 行追加到 `memory/log/YYYY-MM.md`。【同上】
  - **MEMORY.md**：现行 README 与 docs 中**未查到** MEMORY.md 机制（README 全文 0 次命中）；现行文档的索引落在 SQLite + MCP 检索，而不是 MEMORY.md 索引行。**不能把用户本地 MEMORY.md 的做法归到 claude-mem 头上**。【检索日期：2026-11-17；未查到】
  - **衰减/归档**：未查到自动衰减或归档策略；历史默认保留（summary 按会话生成）。
- **落在哪个环节**：生成（observer 写 observation）、入库（SQLite）、呈现（会话头索引）、处理（会话末 summary）、留存（保留）。
- **代价或已知失效**：索引本身也占 token；「索引小 10 倍」是单条记录比例，不等于端到端省 90%（README 明确声明该比例不是实测 recall 或端到端节省，引 issue #4138）。【信源：README；官方文档自述】
- **对 starmap 的可迁移点**：
  1. **【高】会话开始只给「索引行」不给全卡**：一行包含标题 + 类型 + 情境触发词 + 「打开成本」，用户扫一眼即可决定要不要展开。
  2. **【高】写入自动化、无逐条确认**：由第二个「整理者」在会话结束时统一压缩成 summary + observations；人只在索引层做「要不要看」的一次决策。
  3. **【中】四层披露可映射为**：卡库索引 → 主题时间线 → 单卡详情 → 原始对话证据。

### Letta / MemGPT 文档（memory blocks、archival、compaction）

- **它面对的问题**：agent 的状态要跨会话持久，又要塞进有限上下文。
- **机制（具体公式/阈值/操作/默认值）**：
  - **memory blocks（core memory）**：结构化上下文段，**始终可见、无需检索**；以 XML 形式前置到 prompt；每个 block 有字符上限（示例 persona / human 各 **5,000 chars**）；由 agent 通过内置 memory tools 自主读写；可多 agent 共享，改一次处处可见。【信源：https://docs.letta.com/guides/agents/memory-blocks ；访问 2026-11-17；官方文档】
  - **archival memory**：语义可检索数据库；**不能钉进上下文，必须通过工具按需查询**；agent 不易修改/删除（开发者可通过 SDK 改）；容量无实际上限；支持 tags 过滤与分页；工具为 `archival_memory_insert` / `archival_memory_search`。【信源：https://docs.letta.com/guides/agents/archival-memory ；访问 2026-11-17；官方文档】
  - **compaction 触发**：对话历史超出上下文窗口时自动压缩；默认 `mode = sliding_window`，**summarize ~30%、keep ~70%**；若仍超预算，按 **~10% 步进**提高压缩比例直到装下；摘要上限 **50,000 字符**；摘要模型默认 claude-haiku-4-5 / gpt-5-mini / gemini-2.5-flash；四种模式：sliding_window、all、self_compact_sliding_window、self_compact_all（后两者把 system prompt + tools 也放进摘要请求以提高缓存命中）。【信源：https://docs.letta.com/v1-sdk/messages/compaction/ ；访问 2026-11-17；官方文档】
  - **持久化**：所有状态（记忆、消息、推理、工具调用）都落数据库，即使被驱逐出上下文也不丢。【信源：https://docs.letta.com/guides/agents/compaction （重定向至 Introduction to Stateful Agents）；访问 2026-11-17；官方文档】
- **落在哪个环节**：呈现（blocks 常驻）、入库（agent 自写）、处理（压缩）、留存（archival）。
- **代价或已知失效**：blocks 常驻会持续占用上下文，必须设字符上限；archival 需要 agent 主动搜，搜不到就等于没有。【推断，基于文档机制】
- **对 starmap 的可迁移点**：
  1. **【高】双层：5–10 张「常驻核心卡」+ 大库按需检索**；常驻卡有明确字数/条数上限，超了就挤进 archival。
  2. **【高】压缩参数可直接借用**：默认压 30%、不够再按 10% 步进、摘要上限 50k 字符；对卡库即「一次摘要 30% 的积压卡，不够再压」。
  3. **【中】常驻块用标签教模型/用户怎么用**（persona/human 的 description 字段），卡也一样：一张卡自己说明「什么时候该找我」。

### MemoryBank（衰减参照）

- **它面对的问题**：长期陪伴型对话需要「像人一样忘记」，而不是无限堆记忆。
- **机制（具体公式/阈值/操作/默认值）**：
  - **遗忘曲线**：`R = e^(-t/S)`；R 为留存率，t 为距学习的时间，S 为记忆强度。首次提及 **S 初始化为 1**；每次被召回 **S += 1 且 t 重置为 0**，于是更晚被忘。【信源：https://ar5iv.labs.arxiv.org/html/2305.10250 ；2023-05（arXiv 2305.10250）；官方论文】
  - **分层存储**：逐轮对话原文 + 每日事件摘要 + 全局摘要 + 每日人格洞察 → 全局人格画像。【同上】
  - **检索**：双塔 dense retrieval（DPR 式），FAISS 索引，按当前上下文编码去搜最相关记忆。【同上】
  - **删除阈值**：论文**未给出**「R 低于多少就删除」的硬阈值；遗忘是留存/选择概率模型，不是删除规则。【同上】
- **落在哪个环节**：留存（衰减）、处理（摘要/画像）、呈现（检索）。
- **代价或已知失效**：Ebbinghaus 曲线描述的是人类记忆，不是「任务价值」；对学习工具可能错误地忘掉久未用但关键的元知识。【推断】
- **对 starmap 的可迁移点**：
  1. **【中】给未处理卡一个衰减/降权公式**（如 R=e^(-t/S)，被打开则 S+1），到低留存自动进「冷存档」，而不是一直躺在待确认区。
  2. **【中】分层摘要（日→全局）+ 画像**可对应「卡 → 主题 → 星座」三层。
  3. **【低】不要把遗忘曲线当删除规则**；它只适合排序与归档。

## 横向对比

| 系统 | 轴1 供给闸门（写入前） | 轴2 入库默认 | 轴3 呈现节奏 | 轴4 粒度 | 轴5 决策成本 | 轴6 生命周期 |
|---|---|---|---|---|---|---|
| Generative Agents | LLM 重要性 1–10；无人工 | 自动写入 memory stream | 每次行动按分数检索 | 原始观察 / reflection | 无用户决策 | 无删除；仅 recency 衰减影响排序 |
| MemGPT | token 水位 70% 预警、100% 强刷 | 自动进 FIFO/recall | 检索结果重新入队 | 工作区 / 召回 / 归档 | 模型自决 | 驱逐 50% + 递归摘要；recall 永久 |
| Mem0 论文 | LLM 判 ADD/UPDATE/DELETE/NOOP | 自动四操作 | 查询时 top s=10 比对、检索返回 | 事实句 / 图三元组 | 无用户决策 | DELETE 矛盾项；图版标记 invalid |
| Mem0 现行文档 | 抽取 + 去重；**ADD-only** | 自动累加 | `top_k=10`、`threshold=0.1` | 事实句 | 应用显式 update/delete | 可选 expiration_date |
| A-MEM | LLM 判是否建链；无阈值 | 自动建 note + 链接 | 查询时 top-k（k=10 起） | 结构化 note | 无用户决策 | 无删除；evolution 改写旧 note |
| claude-mem | observer 自动写 observation | 自动入库 | 会话头索引 + 按需 3/4 层 | 索引行 / observation / summary | 扫索引，决定要不要展开 | 未查到衰减；历史保留 |
| Letta | agent 自写；blocks 有字符上限 | 自动 | blocks 常驻；archival 按需 | block / passage | agent 自决 | 压缩 30%→+10% 步进；archival 永久 |
| MemoryBank | 无 | 自动 | 检索 top relevant | 对话 / 摘要 / 画像 | 无 | R=e^(-t/S) 衰减；无硬删除阈值 |
| ChatGPT memory | **未查到**（地区封锁） | **未查到** | **未查到** | **未查到** | **未查到** | **未查到** |

**界面形态：清单还是按需出现？**

| 系统 | 用户看到的形态 |
|---|---|
| ChatGPT memory | 未查到（官方 FAQ 不可达） |
| claude-mem | **按需出现**：会话头只给索引行，详情靠搜索/时间线/详情三步拉取；另有 viewer 可看全量 |
| Letta | **常驻块 + 按需库**：memory blocks 始终在上下文里；archival 必须查询才出现 |
| Mem0 | **清单**：平台有 dashboard 可逐条 inspect；检索结果按 top_k 返回 |
| Generative Agents / MemGPT / A-MEM / MemoryBank | 无面向用户的记忆界面（内部记忆） |

**写入闸门总结**：8 个有机制的系统中，**0 个**要求用户逐条批准；闸门是「模型打分 / 模型选操作 / 相似度阈值 / token 水位」四类。人的位置在**事后**：看索引、展开、撤销、删除。

## 未查到 / 不确定

1. **ChatGPT memory FAQ 全部内容**：help.openai.com 对本机返回 `unsupported_country_region_territory`，WebSearch 无结果；「何时保存、用户看到什么、如何管理/关闭、是否每日推送」**均未查到官方原文**，不做推测。
2. **Mem0 graph 的节点相似度阈值 t**：论文只说「above a defined threshold t」，**未给数值**。
3. **claude-mem 的 MEMORY.md 索引行**：现行 README/docs 未出现 MEMORY.md（0 命中）；只查到 SQLite + MCP 索引 + 会话头注入。用户本地 MEMORY.md 可能是另一套机制，**不能算作 claude-mem 的证据**。
4. **A-MEM 链接生成所用的 top-k 是否与检索 k 相同**：论文写「top-k nearest」，未单独给链接阶段的 k 值；附录只给检索 k。
5. **MemGPT 具体函数名与默认页大小**：正文只给函数 schema 概念与分页机制，未列全部函数名/每页条数。
6. **Generative Agents 是否有记忆清理**：论文未提删除/归档；只能确认「未描述」，不能确认「实现里没有」。
7. **Mem0 论文四操作在现行产品中是否仍自动执行**：官方文档明确写 ADD-only、显式 update/delete；二者分叉的**生效版本与时间**未查到。

## 来源（URL 列表）

- Generative Agents 论文：https://ar5iv.labs.arxiv.org/html/2304.03442 （arXiv 2304.03442，UIST '23；2023-10）
- MemGPT 论文：https://ar5iv.labs.arxiv.org/html/2310.08560 （arXiv 2310.08560；2023-10）
- Mem0 论文：https://ar5iv.labs.arxiv.org/html/2504.19413 （arXiv 2504.19413；2025-04）
- A-MEM 论文：https://ar5iv.labs.arxiv.org/html/2502.12110 （arXiv 2502.12110；2025-02）
- MemoryBank 论文：https://ar5iv.labs.arxiv.org/html/2305.10250 （arXiv 2305.10250；2023-05）
- Mem0 官方文档 · How it works：https://docs.mem0.ai/core-concepts/how-it-works.md （访问 2026-11-17）
- Mem0 官方文档 · Add：https://docs.mem0.ai/core-concepts/memory-operations/add.md （访问 2026-11-17）
- Mem0 官方文档 · Search：https://docs.mem0.ai/core-concepts/memory-operations/search.md （访问 2026-11-17）
- Mem0 官方文档 · Update：https://docs.mem0.ai/core-concepts/memory-operations/update.md （访问 2026-11-17）
- Mem0 官方文档 · Search API 默认值：https://docs.mem0.ai/api-reference/memory/search-memories.md （访问 2026-11-17）
- claude-mem 仓库 README：https://github.com/thedotmack/claude-mem （访问 2026-11-17）
- claude-mem 官方文档 · Progressive disclosure：https://docs.claude-mem.ai/progressive-disclosure （访问 2026-11-17）
- Letta 官方文档 · Memory blocks：https://docs.letta.com/guides/agents/memory-blocks （访问 2026-11-17）
- Letta 官方文档 · Archival memory：https://docs.letta.com/guides/agents/archival-memory （访问 2026-11-17）
- Letta 官方文档 · Compaction：https://docs.letta.com/v1-sdk/messages/compaction/ （访问 2026-11-17）
- ChatGPT memory FAQ（**不可达**）：https://help.openai.com/en/articles/8590148-memory-faq （尝试 2026-11-17，返回 unsupported_country_region_territory）
