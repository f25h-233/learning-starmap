# 01 SRS 正统：队列、配额与每日工作量

- 日期：2026-11-17
- 范围：Anki / SuperMemo / Readwise Daily Review / Michael Nielsen 个人实践 / RemNote / Mochi
- 只做机制调研，不核验产品真伪；不重复 `docs/research/report.md` 已覆盖的 FSRS 算法细节
- 抓取方式：本机 `fetch.py`（纯 HTTP）；SuperMemo 官方 help 站被 Cloudflare 拦截，已标注

## 一句话结论

正统 SRS 的共同解法不是「让卡变少」，而是把**卡库**和**今日队列**分成两层：卡库可以无限增长、按到期日/优先级持久存在；今日队列每天重新生成、有硬上限（Anki 默认 20 张新卡 + 200 张复习；Readwise Themed Review 默认 5 条，1–15 可调）。没进今日队列的卡不算「今天必须清空」的欠债；积压时先停新卡（Anki 复习上限默认压住新卡），反复失败的卡由 leech / 归档机制自动退出。对 starmap，真正的杠杆是「每日呈现配额 + 积压时停抽卡 + 卡级自动退役」，而不是继续压生成数量。

## 逐个体

### Anki

- **它面对的问题**：卡库会长期增长；若不限量，到期复习会指数式堆积。手册原话：有用户头几天兴奋地学了几百张新卡，随后被复习量压垮。【官方手册｜2026-10-09｜https://docs.ankiweb.net/manual/deck-options.html】

- **机制（参数/默认值/流程/界面动作）**

  默认值取自源码常量 `DEFAULT_DECK_CONFIG_INNER` 与 `impl Default for DeckConfig`（手册本身未写「默认 20/200」）。【源码 main 分支｜2026-11-17 抓取，未固定 commit｜https://api.github.com/repos/ankitects/anki/contents/rslib/src/deckconfig/mod.rs?ref=main】

  | 参数 | 默认值 | 范围 / 说明 | 信源 |
  |---|---|---|---|
  | New cards/day | **20** | 0–9999；可按 Preset / This deck / Today only 三种作用域设置 | 源码；官方手册 2026-10-09 |
  | Maximum reviews/day | **200** | 0–9999；达到后当天不再显示复习卡，即使还有到期 | 源码；官方手册 2026-10-09 |
  | Learning steps | **1m 10m** | 源码 `learn_steps: vec![1.0, 10.0]`；FSRS 建议全部 <1d | 源码；官方手册 2026-10-09 |
  | Relearning steps | **10m** | 源码 `relearn_steps: vec![10.0]` | 源码 |
  | Graduating interval（Good 毕业后） | **1 天** | 源码 `graduating_interval_good: 1` | 源码 |
  | Easy interval | **4 天** | 源码 `graduating_interval_easy: 4` | 源码 |
  | Leech 阈值 | **8 次 lapse** | 可调；之后每「半个阈值」再警告一次（阈值 8 → 12、16…） | 官方手册 2026-10-09 |
  | Leech 动作 | 源码默认 `TagOnly`；手册文字说「tag + suspend」 | 两者冲突，见「未查到/不确定」 | 源码；官方手册 2026-10-09 |
  | FSRS：desired retention | **90%** | 全局开关，不能只对某些 preset 开；>90% 工作量快速上升，>97% 可能压垮 | 官方手册 2026-10-09 |

  队列规则（同源：官方手册 deck-options / studying，2026-10-09）：

  - 每天打开程序时，新卡计数从上限重新开始；昨天没学不会「补发」更多。
  - **复习上限默认也约束新卡**：达到复习上限后不再显示新卡；`New cards ignore review limit` 是显式开关（默认关）。手册建议：有积压时停止引入新卡，否则积压更糟。
  - 子牌组：默认父牌组的限制**不**作用于选中的子牌组；打开 `Limits Start From Top` 才继承父级上限。
  - 跨天的学习卡（interday learning）**计入复习上限**。
  - 学习卡时间敏感：到期即插队，优先于复习卡和新卡；没别的内容时最多提前 20 分钟显示。
  - 到期积压时，默认按「等待最久」优先（FIFO by overdue），保证没有卡被无限搁置。
  - 上限只「隐藏」，不删除；被隐藏的到期卡继续累积，次日仍在。
  - 达到复习上限时，结束画面（congratulations screen）会提示「可以考虑提高上限」——把「是否加量」交回用户显式决定。

  界面动作：

  - Deck Options → Daily Limits：改 New cards/day、Maximum reviews/day（三种作用域）。
  - Custom Study → `Increase today's new card limit` / `Increase today's review card limit`：**临时**提高当日上限，不新建 filtered deck。
  - Filtered Deck（Filtered Decks & Cramming）：用搜索串从卡库「借」一个子集，设 `limit`（如 limit 20、order = most lapses → 只取最难的前 20 张）；可加第二过滤器；学完自动归还 home deck；`Empty` 全部归还、`Rebuild` 重新取；`Reschedule cards based on my answers` 可关（关掉=纯预览，不改调度）。【官方手册｜2026-09-10｜https://docs.ankiweb.net/manual/filtered-decks.html】
  - 学习界面：一次一张；先出问题 → Show Answer → Again/Hard/Good/Easy；More 菜单可 Bury（藏到明天）/ Suspend（手动停用）/ Reset / Set Due Date。默认会自动 bury 同 note 的兄弟卡（同一天不重复出同源卡）。【官方手册｜2026-10-09｜https://docs.ankiweb.net/manual/studying.html】

- **落在哪个环节**：主战场是**呈现**（每日双配额）与**留存**（leech）；入库几乎不设闸（新卡直接进库，只受每日引入量限制）。

- **代价或已知失效**

  - 20 新/天 ≈ 200 复习/天（手册明说）；新卡的成本是延迟兑现的，用户容易在头几天超量。
  - 上限只是隐藏，积压会「看不见地」长大；结束画面的提示可能诱导用户直接调高上限，造成更大峰值。
  - leech 只是少数卡（默认 8 次失败）才触发，触发前的失败卡持续吃时间。
  - Filtered deck 的 `Review ahead` 反复使用会打乱调度（手册明确说不适合日常反复用）。
  - FSRS 提高 desired retention 会让复习量非线性上升。

- **对 starmap 的可迁移点**

  1. **高：双配额 + 联动刹车**。入库配额（每轮/每天最多抽 N 张）与呈现配额（每天最多看 M 张待确认）分开；当待确认积压超过阈值时，自动暂停抽新卡（对应 Anki「复习上限默认压住新卡」）。
  2. **高：卡库与今日队列分离**。未进入今日队列的卡不显示为「待办/红点」，今日只呈现上限内的 M 张；剩下的按价值/到期自然浮出，而不是让用户面对「还剩 17 张」。
  3. **中：leech 式自动退役**。同一张卡被连续跳过/忽略 N 次 → 自动归档或降级为「不再主动呈现」，无需用户每次做「记下/丢弃」。
  4. **中：filtered deck 作为「主题/星座」入口**。按主题/标签临时取一小批（如 10 张），看完归还，不改变卡库状态。
  5. **低：兄弟卡 bury**。同一轮对话产出的同源卡，当天只呈现一张，减少重复感。

### SuperMemo

- **它面对的问题**：incremental reading 的输入永远大于处理能力，「overload（过载）」是常态而不是异常。官方定义：overload = outstanding learning material 超过学生处理能力的部分；在 incremental reading 中它是自然的，表达「旺盛的学习欲」。【官方 wiki 词条｜抓取 2026-11-17｜https://supermemo.guru/wiki/Overload】

- **机制（参数/默认值/流程/界面动作）**

  - **知识漏斗**：导入网页/文章 → 阅读 → 选中片段按 `Alt+X` 做成 extract（摘录）→ 选中关键词按 `Alt+Z` 做成 cloze（填空）→ 进入复习。原文：「information from the web is converted into a personalized selection of material, distilled into key highlights (extracts), transformed into…」【官方 wiki｜抓取 2026-11-17｜https://supermemo.guru/wiki/Incremental_reading】
  - **Priority queue（优先级队列）**：官方定义是「an ordered sequence of pieces of knowledge sorted by their priority」；作用是让你从最重要的材料开始学/复习。界面动作：`Alt+P` 降低当前材料优先级；低优先级文章可以「send to later dates」。【官方 wiki 词条｜抓取 2026-11-17｜https://supermemo.guru/wiki/Priority_queue；https://supermemo.guru/wiki/Incremental_reading_step_by_step】
  - **auto-sort + auto-postpone（自动排序 + 自动顺延）**：官方「minimum definition」把 `repetition auto-sort and auto-postpone` 列为增量阅读的必需项；低优先级材料会被系统自动推到未来。同页还列了 `overload tools (e.g. Mercy, Postpone, or similar)`。【官方 wiki｜抓取 2026-11-17｜https://supermemo.guru/wiki/Minimum_definition_of_incremental_reading】
  - **分层（extract→cloze hierarchy）**：minimum definition 要求「extract and cloze hierarchy in the knowledge tree（semantic review 必需）」——文章、摘录、填空构成树，不是平铺的一堆卡。
  - **文章调度与 item 调度分开**：minimum definition 把 `A-Factor-based article review algorithm` 列为 SuperMemo 的额外能力（文章有自己的复习节奏，cloze 走另一套）。
  - **每日工作量怎么控**：官方「Myth: SuperMemo will overwhelm you with work」的论证是：在**每日学习时间固定**的前提下，新知识获取速度不会随时间明显下降；因为新条目数量可以巨大，用 priority queue 让低优先级材料被「neglect（忽略）」；大量 outstanding repetitions 是用户弃坑的主要借口，但不是必然结果。【官方 wiki｜抓取 2026-11-17｜https://supermemo.guru/wiki/Myth:_SuperMemo_will_overwhelm_you_with_work】
  - **具体操作示例**：Split article（Ctrl+Enter → 输入 `Sp`）把一篇文章拆成 340 个 hint；「process one per day, you will be done in a year」；想快就降低优先级或把低优先级文章推到以后。【官方 wiki｜抓取 2026-11-17｜https://supermemo.guru/wiki/Incremental_reading_step_by_step】

- **Outstanding queue 是什么？** 官方 wiki 的 `Outstanding_queue` 页面**不存在**（返回「There is currently no text in this page」）。只能从 Overload 词条的措辞推断：outstanding = 已到期但尚未处理的材料；outstanding queue = 这些材料按优先级排成的队列。**这是推断，不是官方定义**。【官方 wiki｜抓取 2026-11-17｜https://supermemo.guru/wiki/Outstanding_queue】

- **怎么防止积压爆炸**：不是靠「每天 20 张」的硬配额，而是靠三层——① 优先级排序，永远先做最重要的；② auto-postpone 把低优先级自动推到未来；③ Mercy/Postpone 等过载工具手工批量顺延。设计上接受「低优先级材料可能永远不处理」。【官方 wiki｜抓取 2026-11-17｜https://supermemo.guru/wiki/Minimum_definition_of_incremental_reading；https://supermemo.guru/wiki/Priority_queue】

- **落在哪个环节**：**生成**（摘录/cloze 的分层生产）+ **呈现**（优先级队列）+ **处理**（Learn/Next/Postpone）；留存交给 SM 算法。

- **代价或已知失效**

  - 低优先级材料可能永远不被处理——这是设计选择，不是 bug；但对「怕漏」的用户是心理负担。
  - 操作成本高：摘录、cloze、优先级都要手工；官方自己说「The manual is huge and intimidating」。
  - 采用率低：官方导语承认诞生 20 年后 adoption 仍然 poor。
  - 具体默认参数（优先级数值范围、每日时间上限、auto-postpone 的触发规则）未取得，见「未查到」。

- **对 starmap 的可迁移点**

  1. **高：优先级 + 默认顺延**。不必让用户对每张卡做「记下/丢弃」二元决策；默认按价值排序，低优先级自动沉底/顺延，「不处理」是合法归宿。
  2. **中：时间预算而非条数预算**。每天固定「看卡 5 分钟」，时间到即停；比固定条数更贴近真实注意力。
  3. **中：分层**。母卡保留情境与出处，只有最原子的一层进入主动呈现队列；上层作为「字典/上下文」按需展开。
  4. **低：批量顺延按钮（Mercy/Postpone）**。一键把当前批次全部推到「以后」，不逐张点。

### Readwise Daily Review

- **它面对的问题**：用户有几千条 highlight，不会重读书；需要每天用很小的成本让旧高亮重新出现。

- **机制（参数/默认值/流程/界面动作）**

  | 机制 | 具体规则 | 信源 |
  |---|---|---|
  | 每日形态 | 邮件 / App / Web dashboard；Review Mode 默认**一次一条** | 官方 docs｜抓取 2026-11-17｜https://docs.readwise.io/highlights/docs/faqs/reviewing-highlights |
  | 单条动作 | **Discard / Keep / Master / Feedback**；←/→ 算「跳过」且不算已处理；Enter = Done | 同上 |
  | 抽样权重 | 按文档内 highlight 数量加权：全库 500 条、某书 100 条 → 该书每天被抽中的概率 20%；某书 5 条 → 1% | 同上 |
  | 重复抑制 | 每条 highlight 被展示一次后，再次出现的概率显著下降 | 同上 |
  | Mastery 复习 | 半衰期：初始 **7 天** → 后来 **14 天** → someday **28 天**；当 recall probability ≤ **50%** 才成为候选；候选按概率最低优先；出现在 Daily Review 的**后半段** | 同上 |
  | Bonus Highlight | 默认在 review 末尾额外加 1 张（推荐书或使用技巧）；可关；关掉推荐也仍可能出 tips | 同上 |
  | 质量过滤 | `Highlight Quality Filter` **默认开**，拦截句子碎片等低质 highlight；对中文/日文等短句可能误伤 | 同上 |
  | Themed Review 条数 | `Highlights Per Review` 滑块**默认 5**，范围 **1–15** | 官方 docs｜抓取 2026-11-17｜https://docs.readwise.io/highlights/guides/themed-reviews |
  | Themed Review 频率 | 默认 **Daily**；可设工作日/周末/每周几/每月；邮件可单独开关 | 同上 |
  | 邮件频率 | 可设 `Never`，Review 仍在 App/Web 里 | reviewing-highlights 同上 |

  > Daily Review 本身的**固定条数**官方文档没有写明（只知 Mastery 占「后半段」、Bonus 是额外 1 张）。Themed Review 的 5 条是官方明确数字，不能直接等同于 Daily Review。见「未查到」。

- **落在哪个环节**：**呈现**（每日一小份）+ **处理**（Keep/Discard）+ **留存**（Mastery 半衰期）；入库前有质量过滤（供给闸门）。

- **代价或已知失效**

  - 算法是黑箱：官方自述「admittedly a bit of a black box compared to… Anki or SuperMemo」。
  - 默认动作是被动识别（Keep/Discard），不是主动回忆；只有 Mastery 的 Q&A 才接近测验。
  - 官方承认同一条 highlight 可能在「全部看过一遍」之前重复出现。
  - 质量过滤器对 CJK/短句会误判，导致 Daily Review 为空。

- **对 starmap 的可迁移点**

  1. **高：每日固定小份 + 一次一张 + 两键决策 + 跳过不算处理**。S2 库存清理可以做成「今天只给你 3 张，只有『收下/丢弃』两个键，跳过不等于处理」。
  2. **高：卡库可浏览但不推送**。库是字典，不是收件箱；不主动把全部待确认卡端到用户面前。
  3. **中：加权抽样 + 展示衰减**。按来源/主题权重抽样；展示过的卡短期降权，避免同一张反复出现。
  4. **中：入库前质量过滤默认开**。低质卡在进入待确认队列前就被拦掉，而不是让用户逐张判断（starmap 已有价值信号，可前移为硬闸门）。
  5. **低：可关的 Bonus**。额外一张是「可选增量」，默认不构成负担。

### Michael Nielsen（个人实践，不是产品）

- **它面对的问题**：把 SRS 用于「理解」而不是背记；同时把每日复习量控制住。

- **机制（实践规则）**

  - 规模与时间：2.5 年做了 1 万多张卡；保持复习时每天 **15–20 分钟**；如果经常超过 20 分钟，通常意味着「加卡太快」或「积压了」。【个人博客｜2018｜https://augmentingcognition.com/ltm.html】
  - **输入配额**：他明确说 prefer to set a **small quota**，这样事后只需要录入「a few questions」而不是几十条。【同上】
  - 每篇论文抽 **5–20 个问题**；少于 5 个问题会让这篇论文成为「孤岛」，不如一个都不做。【同上】
  - 单张卡的终生学习时间约 **5–10 分钟**（在 Anki 调度下）。【个人博客｜2019-01｜https://cognitivemedium.com/srs-mathematics】
  - 会整副删除：曾尝试背《双城记》，几周后判断「可能但值得」，于是把卡全删了。【ltm 同上】
  - 卡片随理解更新：随理解提升 discard / replace 卡片；有些「exhaust（废气）」卡是通往好卡的必经阶段。【srs-mathematics 同上】
  - 反对 Ankify everything：无脑把看到的一切做成卡是坏习惯；书尤其会拖慢阅读。【ltm 同上】

- **落在哪个环节**：**生成**（配额、每篇 5–20 问）+ **处理**（重写/丢弃）+ **留存**（长期）。

- **代价或已知失效**

  - 纯个人实践，没有系统强制；靠自律维持配额。
  - 需要持续重写卡片；坏卡会留在库里。
  - 「Ankify everything」是常见失败模式，他自己也偶尔犯。

- **对 starmap 的可迁移点**

  1. **高：生成配额 + 「少于 N 张就不生成」**。每轮对话最多 1–3 张已有；再加一条「如果凑不出 N 张有价值的卡，就一张都不出」，避免凑数卡/孤儿卡。
  2. **中：卡是理解的可改写载体**。允许用户/系统随理解更新重写或丢弃旧卡，不把初版当永久资产。
  3. **中：每日总时间预算（15–20 分钟）作为总闸**，而不只是条数。
  4. **低：按材料类型定配额**（论文 5–20、对话 1–3）。

### RemNote

- **它面对的问题**：笔记、闪卡、导入内容、AI 生成卡混在一起，容易一次性涌入复习队列。

- **机制（官方 help 文章标题与摘要；未逐篇打开全文）**

  - **每日目标 = 练习张数**：「目标与连击」文章摘要：通过设置「你想要练习的闪卡数量」作为学习目标，激励自己并确保进度。【官方 help｜抓取 2026-11-17｜https://help.remnote.com/zh-CN/articles/7950933-目标与连击】
  - **新卡独立队列**：「管理新卡片」摘要：**导入的和 AI 生成的新卡片会在它们自己的队列中等待，因此你可以决定何时开始学习它们**。【官方 help｜抓取 2026-11-17｜https://help.remnote.com/zh-CN/articles/16213222-管理新卡片】
  - **优先级 / 禁用**：「设置优先级和禁用闪卡」摘要：为了更好地利用有限学习时间，告诉 RemNote 哪些资料当前最重要。【官方 help｜抓取 2026-11-17｜https://help.remnote.com/zh-CN/articles/7950982-设置优先级和禁用闪卡】
  - **制作多少张**：「我应该制作多少张闪卡」摘要：从小规模开始、关注复杂性而非数量、理解自己的限制条件。【官方 help｜抓取 2026-11-17｜https://help.remnote.com/zh-CN/articles/9745718-我应该制作多少张闪卡】
  - **主页**：「记忆卡片主页」：当天练习、整周进度、正在学习的所有文档集中在一处。【官方 help｜抓取 2026-11-17｜https://help.remnote.com/zh-CN/articles/7925835-记忆卡片主页】

- **落在哪个环节**：**入库**（新卡独立队列、手动开始）+ **呈现**（每日目标张数）。

- **代价或已知失效**：具体默认值（每日目标默认多少、新卡队列上限、优先级档位）未打开全文，未查到；只能确认机制存在。

- **对 starmap 的可迁移点**

  1. **高：AI 生成物先进入独立「新卡队列」，用户主动「开始学习」才进入今日呈现**。这直接对应 starmap 的 draft 卡：draft 不应自动变成今日待确认清单。
  2. **中：每日目标按「练习张数」设定，而不是「清空库存」**。
  3. **中：priority / disable 比 delete 轻**。不想看的卡可降优先级或临时禁用，不必删除。

### Mochi

- **它面对的问题**：新卡无节制进入会导致复习队列爆炸。

- **机制（官方 docs）** 【官方 docs｜抓取 2026-11-17｜https://mochi.cards/docs/reviewing】

  - 卡状态：**New / Learned / Archived**。
  - **两阶段**：Learn phase（逐张新卡，直到你判断「可以了」才加入 SRS）→ Review phase（自动调度）。原文：two-step process ensures you truly learn a card before long-term scheduling begins。
  - **Re-review 队列**：复习时忘一次 → 进入 re-review 再给一次机会；re-review 再忘 → 重置间隔、重新学习；re-review 记住 → 保持短间隔继续。
  - **新卡硬上限**：可在 Review Settings 里设 hard limit；官方建议「平均每天最多 **10 张新卡**」，再多复习队列会迅速变得不可管理。
  - **Archive（归档）**：把卡移出 SRS，但保留 learned 状态与复习历史，可随时撤销。
  - 其他：Cramming（短期突击）；建议把复习拆成小段、新卡与复习分开时段。

- **落在哪个环节**：**入库**（Learn phase）+ **呈现**（new card hard limit）+ **留存**（Archive / re-review）。

- **代价或已知失效**：10 张/天是建议值；**默认上限数值未查到**。两阶段会增加「新卡待学」的摩擦。

- **对 starmap 的可迁移点**

  1. **高：draft = Learn phase，确认后才进入调度/复用**。与 starmap 的 draft→确认模型天然同构；差别是 Mochi 不要求一次处理完所有新卡。
  2. **高/中：Archive 而非 Delete**。丢弃的卡保留历史、可撤销，降低「丢弃」的心理成本。
  3. **中：忘一次进 re-review，不立刻重置**。对应「这张卡这次没看懂」→ 放回短期队列，而不是直接判死。
  4. **低：新卡与复习分开时段**。

## 横向对比

### 表 1：队列与配额机制

| 系统 | 卡库形态 | 今日队列如何生成 | 默认每日上限 | 未入队 / 未处理会怎样 | 单卡动作 | 防积压机制 |
|---|---|---|---|---|---|---|
| **Anki** | 持久卡库，按 due date 排序 | 到期复习 + 新卡，受两个上限约束 | **20 新 / 200 复习** | 继续到期累积；不显示但不会消失 | Again/Hard/Good/Easy；Bury/Suspend | 复习上限默认压新卡；leech 自动 suspend；filtered deck 临时视图 |
| **SuperMemo** | 单一知识树（文章→摘录→cloze） | 优先级队列，自动排序 + 自动顺延 | 未查到（按每日时间，非条数） | 自动推迟到以后；低优先级可永不处理 | 评分/Next/Postpone/Mercy | 优先级 + auto-postpone + overload 工具 |
| **Readwise** | Highlight 库 | 加权抽样 + Mastery 后半段 | Daily Review 条数未查到；Themed 默认 **5（1–15）** | 下次再抽；展示概率递减 | Keep/Discard/Master/跳过 | 质量过滤；概率衰减；频率调节 |
| **RemNote** | 笔记 + 卡库 | 到期卡 + 每日目标（练习张数） | 未查到 | 新卡在独立队列等待，用户手动开始 | 练习/设优先级/禁用 | 手动开始新卡；每日目标限量 |
| **Mochi** | 卡库（New/Learned/Archived） | 到期复习 + 新卡 Learn | 新卡硬上限（建议 ≤**10**/天；默认值未查到） | New 停在 Learn；Archived 退出 SRS | Remembered/Forgot；Archive | 两阶段；re-review；archive |
| **Nielsen（实践）** | 个人 Anki 库 | 小配额输入 + Anki 调度 | 自述 **15–20 分钟/天** | 不生成；整 deck 删除 | 重写/删除 | 输入配额；整 deck 删除 |

### 表 2：七个判断轴映射

| 产品 | 轴1 供给 | 轴2 入库默认 | 轴3 节奏 | 轴4 粒度 | 轴5 决策 | 轴6 生命周期 | 轴7 闭环 |
|---|---|---|---|---|---|---|---|
| Anki | 新卡/天配额 | 卡直接入库 | 每日到期 + 上限 | 一次一张 | 4 键 | leech suspend / delete / bury | 主动回忆 |
| SuperMemo | 不设硬限，优先级截断 | 摘录即入库 | 连续优先级队列 | 一次一个元素 | 评分 / Next | 自动顺延 / Mercy | cloze 回忆 |
| Readwise | 高亮导入 + 质量过滤 | highlight 自动入库 | 每日邮件/应用 | 一次一条 + 后半段 Mastery | Keep/Discard | 概率衰减 / 软删除 | Mastery Q&A |
| RemNote | 导入/AI 新卡独立队列 | 需手动开始 | 每日目标 | 一张 | 练习/优先级/禁用 | 禁用/优先级 | 闪卡 |
| Mochi | 新卡硬限 | Learn 阶段 | 每日新卡 + 到期 | 一张 | Remembered/Forgot | Archive | SRS |
| Nielsen | 每篇 5–20 问、小配额 | 手动建卡 | 每日 15–20 分钟 | 一张 | 重写/删除 | 删除 | 理解 |

### 对 starmap 的直接回答

- **卡库与今日队列的关系**：所有正统系统都把「今日队列」当作卡库的一个**有上限的投影**，而不是把整个卡库倒给用户。Anki 用 due date + 双配额；SuperMemo 用优先级 + 自动顺延；Readwise 用加权抽样 + 每日小份；RemNote 把新卡放进独立队列；Mochi 先 Learn 再排程。
- **待确认卡必须人工批准吗？** 正统 SRS 里，**卡一旦入库就默认生效**，没有「逐张批准」这一步；人工判断发生在更早的「要不要做这张卡」和更晚的「这张卡要不要删/改」。这与 starmap 当前「逐张确认」相反。
- **一次最多给几张？** 有明确数字的只有 Readwise Themed Review 默认 5（1–15）与 Mochi 建议 ≤10 新卡/天；Anki 的 20/200 是日总量，不是单次呈现量。**一次呈现一张**是所有学习界面的共同选择。

## 未查到 / 不确定

1. **SuperMemo「outstanding queue」的官方定义**：`https://supermemo.guru/wiki/Outstanding_queue` 返回「此页无内容」；`help.supermemo.org` 被 Cloudflare 拦截（403 / JS 挑战，fetch.py 与 fetch_js.py 均未通过）。本文中「outstanding = 到期未处理的材料、按优先级排队」是从 Overload 词条推断，**不是官方原文**。
2. **SuperMemo 的具体默认参数**：优先级数值范围、每日时间上限、auto-postpone 的触发规则、A-Factor 文章间隔的默认值，均未取得。
3. **Readwise Daily Review 的每日固定条数**：官方 docs 没有给出；只有 Themed Review 明确「默认 5、范围 1–15」。Mastery 占「后半段」几条也未查到。
4. **RemNote 的默认值**：每日目标默认张数、新卡队列上限、优先级档位，只读了官方 help 的集合页与文章摘要，未打开全文。
5. **Mochi 的 new cards/day 默认数值**：文档只说可在 Review Settings 设硬上限、建议最多 10/天；默认值未查到。
6. **Anki leech 默认动作冲突**：官方手册说达到阈值后「tags the note as a leech and suspends the card」，而源码 `DEFAULT_DECK_CONFIG_INNER` 的默认是 `LeechAction::TagOnly`。可能是版本差异或手册描述常见配置，未进一步核实。
7. **Anki 默认 20/200 的出处**：手册正文没有写「默认」，本文默认值取自源码常量；未固定到具体 release tag。
8. **FSRS4Anki wiki**：只取到首页导航，没有取得额外参数；FSRS 机制细节 `report.md` 已覆盖，本轮未重复。
9. **抓取失败清单**：`help.supermemo.org`（403/Cloudflare）、`www.super-memory.com` 三个旧 help URL（404）、`docs.readwise.io/readwise/docs/faqs/daily-review`（404）、`readwise.io/dailyreview`（登录墙，无内容）。
10. 本轮只做机制调研，**未实测**各产品当前版本的实际行为；所有数字均来自官方文档/官方源码/官方 wiki。

## 来源（URL 列表）

**Anki（官方手册 / 官方 FAQ / 官方源码）**

- https://docs.ankiweb.net/manual/deck-options.html ｜2026-10-09｜官方手册
- https://docs.ankiweb.net/manual/leeches.html ｜2026-10-09｜官方手册
- https://docs.ankiweb.net/manual/filtered-decks.html ｜2026-09-10｜官方手册
- https://docs.ankiweb.net/manual/studying.html ｜2026-10-09｜官方手册
- https://docs.ankiweb.net/manual/getting-started.html ｜抓取 2026-11-17｜官方手册（背景）
- https://docs.ankiweb.net/faqs/the-2021-scheduler.md ｜抓取 2026-11-17｜官方 FAQ
- https://api.github.com/repos/ankitects/anki/contents/rslib/src/deckconfig/mod.rs?ref=main ｜抓取 2026-11-17｜官方源码（main 分支，未固定 commit）

**SuperMemo（官方 wiki / 官方手册；help 站被 Cloudflare 拦截）**

- https://supermemo.guru/wiki/Incremental_reading ｜抓取 2026-11-17｜官方 wiki
- https://supermemo.guru/wiki/Incremental_reading_step_by_step ｜抓取 2026-11-17｜官方 wiki
- https://supermemo.guru/wiki/Priority_queue ｜抓取 2026-11-17｜官方 wiki 词条
- https://supermemo.guru/wiki/Outstanding_queue ｜抓取 2026-11-17｜页面不存在
- https://supermemo.guru/wiki/Incremental_learning ｜抓取 2026-11-17｜官方 wiki 词条
- https://supermemo.guru/wiki/Minimum_definition_of_incremental_reading ｜抓取 2026-11-17｜官方 wiki
- https://supermemo.guru/wiki/Overload ｜抓取 2026-11-17｜官方 wiki 词条
- https://supermemo.guru/wiki/Myth:_SuperMemo_will_overwhelm_you_with_work ｜抓取 2026-11-17｜官方 wiki
- https://supermemo.guru/wiki/Rational_procrastination ｜抓取 2026-11-17｜官方 wiki
- https://supermemo.guru/wiki/How_does_incremental_reading_interact_with_spaced_repetition%3F ｜抓取 2026-11-17｜官方 wiki
- https://help.supermemo.org/wiki/Incremental_learning ｜抓取 2026-11-17｜403 / Cloudflare，未取得

**Readwise（官方 docs）**

- https://docs.readwise.io/highlights/docs/faqs/reviewing-highlights ｜抓取 2026-11-17｜官方 docs（无更新日期）
- https://docs.readwise.io/highlights/guides/themed-reviews ｜抓取 2026-11-17｜官方 docs（无更新日期）
- https://docs.readwise.io/highlights/docs ｜抓取 2026-11-17｜官方 docs（背景）
- https://docs.readwise.io/readwise/docs/faqs/daily-review ｜抓取 2026-11-17｜404
- https://readwise.io/dailyreview ｜抓取 2026-11-17｜登录墙，无内容

**Michael Nielsen（个人博客）**

- https://augmentingcognition.com/ltm.html ｜2018｜个人博客
- https://cognitivemedium.com/srs-mathematics ｜2019-01｜个人博客

**RemNote（官方 help；仅集合页与文章摘要，未读全文）**

- https://help.remnote.com/zh-CN/collections/3370931-记忆卡片 ｜抓取 2026-11-17｜官方 help
- https://help.remnote.com/zh-CN/collections/4667103-学习目标与进度 ｜抓取 2026-11-17｜官方 help
- https://help.remnote.com/zh-CN/articles/7950933-目标与连击 ｜抓取 2026-11-17｜官方 help（摘要）
- https://help.remnote.com/zh-CN/articles/16213222-管理新卡片 ｜抓取 2026-11-17｜官方 help（摘要）
- https://help.remnote.com/zh-CN/articles/7950982-设置优先级和禁用闪卡 ｜抓取 2026-11-17｜官方 help（摘要）
- https://help.remnote.com/zh-CN/articles/9745718-我应该制作多少张闪卡 ｜抓取 2026-11-17｜官方 help（摘要）
- https://help.remnote.com/zh-CN/articles/7925835-记忆卡片主页 ｜抓取 2026-11-17｜官方 help（摘要）

**Mochi（官方 docs）**

- https://mochi.cards/docs/reviewing ｜抓取 2026-11-17｜官方 docs（无更新日期）
- https://mochi.cards/ ｜抓取 2026-11-17｜官方站点（导航）
