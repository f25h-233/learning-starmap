# 04 自适应学习：谁决定今天学什么

- 日期：2026-11-17
- 范围：只查「学习应用如何把『今天学什么』从用户手里拿走」，不核验产品真伪
- 信源口径：均为厂商官方帮助中心 / 官方博客原文；每节标注抓取到的更新日期

## 一句话结论

成熟产品都不让用户面对「全部库存」，而是把当天内容压成**一个有明确终点的队列**：先用知识追踪（掌握度 / 到期时间 / 自评）决定候选，再用每日目标或路径位置截断数量，最后由 streak 只考核「有没有来」而不考核「清空多少」。RemNote 的「新卡独立等待队列」与「小连击目标 + 大每日目标」双轨，是对 starmap「十几张待确认卡堆着」最直接的对症机制。

## 逐个体

### Duolingo

- **它面对的问题**：零基础用户不知道下一课该学什么；课程内容量大，需要把「选内容」变成「跟着走」。
- **机制（具体档位/流程/默认值）**
  - 课程组织为 section → unit → 线性 learning path；系统把个性化练习嵌入学习路径。
  - 用户可以自己选择「学新内容往下走」还是「复习指定主题」，不必被路径锁死。
  - 每个 section 有 Duolingo Score，可查看对应 CEFR 级别与覆盖的词汇/语法。
  - 【来源：https://blog.duolingo.com/how-to-review-lessons-on-duolingo/；2026-10-01；官方博客】
- **落在哪个环节**：呈现（决定下一课）；留存（路径进度本身是回访理由）。
- **代价或已知失效**：官方博客只说明「路径 + 可自主复习」并存，未披露路径排序算法、每日目标档位、hearts 规则，也未说明卡住时如何降难度。**本轮未取得**。
- **对 starmap 的可迁移点**
  1. **高**：把待确认卡放进一条「当前位置」明确的路径，主界面只显示「下一站」，而不是整个待办列表。
  2. **中**：新内容与复习分成两个入口，用户可主动切换，但默认由系统给顺序。
  3. **低**：用「分数 / 等级」这类单一进度标尺给用户方向感（starmap 的元知识卡未必需要）。

### Quizlet

- **它面对的问题**：学习材料是用户自建卡片集，熟悉度参差；需要在不增加决策的前提下给出个性化顺序。
- **机制（具体档位/流程/默认值）**
  - Learn 模式会基于「本次学习目标 + 对该卡组的熟悉程度」生成个性化学习路径，官方称由机器学习驱动；开始前用户选一个 goal，之后系统排题。
  - Study path 提供「最聪明的学习顺序」建议，并按用户水平适配；进度跨 Web/App 同步。
  - 间隔重复提供 4 档自评：Repeat（没记住，几分钟内回来）、Hard（勉强记住，很快回来）、Okay（记住，约 1 天后）、Easy（轻松记住，4 天或更久）。
  - 可设置 `New cards per day`（每日新卡数）；有到期卡时可能在当地时间上午 10:00 发每日提醒；复习到「没有更多到期卡」为止。
  - 【来源：https://help.quizlet.com/hc/en-us/articles/360030986971-Studying-with-Learn；更新 2026-11-16；官方帮助中心】
  - 【来源：https://help.quizlet.com/hc/en-us/articles/360048314692-Setting-up-a-study-path；更新 2026-07-22；官方帮助中心】
  - 【来源：https://help.quizlet.com/hc/en-us/articles/48324742264077-Studying-with-Spaced-Repetition；更新 2026-11-16；官方帮助中心】
- **落在哪个环节**：呈现（排序）；处理（4 档自评）；留存（每日提醒）。
- **代价或已知失效**：Learn / Study path 均为 Quizlet Plus 订阅功能；间隔重复目前只在网页版可用；「每次 session 的 goal」具体档位（题数/时长）官方文章未列出。
- **对 starmap 的可迁移点**
  1. **高**：一次 session 只让用户选一次「今天做到什么程度」，之后不再逐张询问。
  2. **高**：用 4 档粗粒度自评映射复习间隔，替代「逐张通过/拒绝」的二元决策。
  3. **中**：以「没有更多到期项」作为「今天做完了」的硬判据，而不是以「库存清零」为判据。

### Khan Academy

- **它面对的问题**：避免「做过一遍就算学会」；要在大量 skill 上追踪掌握度并安排复习。
- **机制（具体档位/流程/默认值）**
  - 五级掌握度：Not started / Attempted / Familiar / Proficient / Mastered。
  - 判定阈值：练习正确率 <70% → Attempted；70%–99% → Familiar；100% → Proficient；在混合测评中答对可把 Familiar 升 Proficient、把 Proficient 升 Mastered；答错会降级（Mastered→Proficient→Familiar）。
  - Course / Unit Mastery 百分比只统计 **Proficient + Mastered** 的 skill；Not started / Attempted / Familiar 不计入。
  - 完成 exercise、quiz、unit test、course challenge 后，会显示哪些 skill 升级/降级，并可能给出基于表现的 **recommended lessons**。
  - Mastery Challenge（数学课专属）解锁条件：至少 3 个 skill 到 Familiar、至少 1 个到 Proficient、距上次开始挑战超过 12 小时。每次固定 **6 题 / 3 个 skill**，每个 skill 2 题：两题全对升级，两题全错降级，一对一错维持；题目按「距上次复习时间 + 掌握度」个性化抽取；12 小时内完成，每 12 小时只能做一次。
  - 【来源：https://support.khanacademy.org/hc/en-us/articles/5548760867853--How-do-Khan-Academy-s-Mastery-levels-work；更新 2026-11-17；官方帮助中心】
  - 【来源：https://support.khanacademy.org/hc/en-us/articles/115002552631-What-are-Course-and-Unit-Mastery；更新 2026-11-12；官方帮助中心】
  - 【来源：https://support.khanacademy.org/hc/en-us/articles/360037127892-What-are-Mastery-Challenges-in-course-mastery；更新 2026-11-10；官方帮助中心】
- **落在哪个环节**：处理（知识追踪）；呈现（推荐下一步）。
- **代价或已知失效**：Mastery Challenge 目前只在数学课程提供；掌握度百分比把 Attempted/Familiar 排除在外（**推断**：初学者的进步在总进度上不可见，可能削弱反馈）；混合测评的升降级规则要求用户理解一套较复杂的等级语义。
- **对 starmap 的可迁移点**
  1. **高**：用「上次复习距今时间 + 当前掌握度」挑复习项，而不是按卡片创建时间排队 —— 直接避免重复已会的卡。
  2. **高**：一次只给一个小批量（6 题 / 3 个 skill），且有明确结束点，天然控制认知带宽。
  3. **中**：掌握度允许降级，避免「确认过就永久转正」造成的虚假掌握。

### Brilliant

- **它面对的问题**：成年人碎片时间学习数学/编程；需要短课与每日习惯。
- **机制（具体档位/流程/默认值）**
  - Learning Paths = 按主题组织的引导式序列，给出推荐主题顺序（基础→进阶），每个 concept 混合讲解与动手题，并有阶段练习检查点。
  - 免费用户可任选主题，但主题内的 concept 必须按顺序完成；Premium 用户可任意顺序学习。主题之间不必按顺序解锁。
  - streak = 连续学习天数；**当天完成 3 道题或一个完整 concept** 即可续 streak。
  - Streak Charge：完成 concept/练习时有机会获得，最多存 2 个；漏一天自动消耗一个保住 streak，但不延长 streak；不会过期。
  - XP 每周清零并用于 Leagues 排名；同一 concept 当天重复不得 XP，隔天重做可再得 XP。
  - 【来源：https://brilliant.org/help/features/what-are-learning-paths/；最后更新 2026-10-07；官方帮助中心】
  - 【来源：https://brilliant.org/help/features/what-is-a-streak/；最后更新 2026-10-07；官方帮助中心】
  - 【来源：https://brilliant.org/help/features/what-is-a-streak-charge/；最后更新 2026-10-07；官方帮助中心】
  - 【来源：https://brilliant.org/help/features/what-is-xp/；最后更新 2026-10-07；官方帮助中心】
- **落在哪个环节**：呈现（路径顺序）；留存（streak / XP / league）。
- **代价或已知失效**：streak 门槛只有 3 题，容易被「为保 streak 而刷易题」；官方用 Streak Charge 缓解断签，但 Charge 不延长 streak，只保数字。XP 允许隔天重做同一 concept 再得分（**推断**：可能鼓励重复已会内容而非学新内容）。
- **对 starmap 的可迁移点**
  1. **高**：「今天完成」用极低的最小判据（3 题 / 1 个概念），而不是「清空所有待确认卡」。
  2. **高**：给 1–2 个「补签/冻结」额度，降低断签导致的整体放弃。
  3. **中**：推荐顺序但允许跳主题；只在主题内部强制顺序。

### Brainscape

- **它面对的问题**：闪卡复习的启动摩擦与长期坚持；用户不知道该复习哪些卡。
- **机制（具体档位/流程/默认值）**
  - 每张卡翻面后让用户自评信心 **1–5**，自评驱动 confidence-based repetition（CBR）安排下次出现时间；官方称会在「即将遗忘前」复习。
  - **Smart Study** 按钮：一次点击给出跨学科的 interleaved 混合队列，官方明确说这是为了「消除开始学习的痛苦」。
  - streak 门槛：**每天至少学 1 张卡**即可保住。
  - 另有 Estimated Time Left（预估剩余时间）、leaderboards、学习提醒（官方称避免「what-the-hell effect」）。
  - 【来源：https://www.brainscape.com/spaced-repetition；页面无发布日期，© 2026；官方产品页】
- **落在哪个环节**：呈现（Smart Study 决定队列）；处理（1–5 自评）；留存（streak / 提醒）。
- **代价或已知失效**：官方未披露 1–5 自评到间隔的具体映射，也未披露每日上限；1–5 自评依赖用户校准，可能出现「自评偏高→复习不足」（**推断**）。
- **对 starmap 的可迁移点**
  1. **高**：一键「Smart Study」式混合队列，用户完全不选，系统直接开饭。
  2. **中**：把续 streak 的最低门槛降到「1 张卡」，把「多做」留给可选的每日目标。
  3. **中**：给出「预计还剩多少」的时间估计，帮助用户决定现在是否开始。

### RemNote

- **它面对的问题**：导入/AI 生成会在几秒内产出数百张卡；若直接进每日队列，会造成数周超负荷。
- **机制（具体档位/流程/默认值）**
  - **双目标**：连击目标（默认每天 **10 张**，刻意设小，只为保持习惯）+ 每日学习目标（当天计划练习的完整卡数）。
  - 每日目标三种算法：①把未来一周的复习**平均摊到每天**；②每天复习**所有到期卡**；③用户自设**每日上限**。范围可选「所有文档」或「仅考试 + 正在学习」。
  - 文档四级优先级：考试 / 正在学习 / 维持中（不计入每日目标，但到期仍会出现）/ 已暂停（全部卡禁用）。
  - **新卡隔离队列**：导入的、AI 生成的、他人共享的卡不会与到期复习一起排程，而是单独等待，用户决定何时开始；手动逐张创建的卡才会立即进入计划。练习时总是先到期卡、后新卡。
  - 考试调度器：考试卡在全局队列优先；考前最后几天每张卡都会再出现一次（无论是否到期）；可设每日最大复习量、每卡复习次数、开始日期；进度落后会建议临时提高每日目标或追赶期。
  - 达成每日目标后给**挑战目标 = 前目标的 1.5 倍**（50 → 75 → 112），可选不做。
  - 连击冻结：每连续达成连击目标 6 天获得 1 次，最多存 2 次，漏一天自动使用。
  - 点「忘记」的卡不计入每日目标（目标衡量的是「今天答对的卡数」），该卡几分钟后会再次出现。
  - 【来源：https://help.remnote.com/zh-CN/articles/7950933-目标与连击；帮助中心未显示日期；官方帮助中心】
  - 【来源：https://help.remnote.com/zh-CN/articles/7925835-记忆卡片主页；未显示日期；官方帮助中心】
  - 【来源：https://help.remnote.com/zh-CN/articles/16213222-管理新卡片；未显示日期；官方帮助中心】
  - 【来源：https://help.remnote.com/zh-CN/articles/9101991-备战考试；未显示日期；官方帮助中心】
- **落在哪个环节**：入库（新卡闸门）；呈现（目标/优先级/队列）；处理（到期 vs 新卡）；留存（连击 + 冻结）。
- **代价或已知失效**：配置项多（两个目标、三种算法、四种优先级、考试计划），新用户学习成本高；官方自己指出，若把连击目标设成「完成全部每日目标」，某天没清空就会断签，「可能让人感到不公，甚至放弃本来坚持很好的习惯」。
- **对 starmap 的可迁移点**
  1. **高**：**新卡独立等待队列** —— AI 产出的 draft 卡不进入「今日待确认」，用户主动选择何时开始处理，直接对应「十几张堆着」的痛点。
  2. **高**：**双目标**：小目标（如每天确认 1–3 张）负责不断签，大目标（如清掉当天到期）负责进度；两者分开。
  3. **高**：按优先级分区（考试 / 学习中 / 维持 / 暂停），让「现在不重要」的卡不占今天的认知带宽。
  4. **中**：每 6 天送 1 次、最多 2 次的冻结额度。

## 横向对比

| 产品 | 一次给多少 | 谁决定顺序 | 「今天做完了」判据 | 知识追踪如何避免重复已会 | streak 的作用与代价 |
|---|---|---|---|---|---|
| Duolingo | 未查到官方定量；路径上的下一课/下一单元 | 系统按路径位置；用户可切换到复习 | 未查到 | 未查到（仅知路径内嵌个性化练习） | 未查到官方规则（本轮未取得帮助页） |
| Quizlet | 一个 session goal（用户开始前选一次） | Learn 算法按「目标 + 熟悉度」排；Study path 给「最聪明顺序」 | 达到 session goal / 没有更多到期卡 | 4 档自评（Repeat/Hard/Okay/Easy）映射到分钟/很快/约 1 天/4 天+ | 未查到（Quizlet 以学习 session 为主，未见 streak 官方页） |
| Khan Academy | 一个练习，或 6 题 / 3 skill 的 Mastery Challenge | 系统按掌握度 + 距上次复习时间推荐；活动后给 recommended lessons | 完成当前 activity / challenge | 五级掌握度；Mastery Challenge 按「elapsed time + mastery」抽 3 个 skill；答错降级 | 未查到（Khan 以课程掌握度为目标，未见 streak 机制） |
| Brilliant | 一个 concept（含若干题），或至少 3 题 | Learning Path 推荐主题顺序；免费用户 concept 内强制顺序，Premium 可任意 | 完成 3 题或 1 个完整 concept | 未查到显式掌握度模型（只有进度与 XP） | 3 题即可续；有 2 个自动补签；代价是门槛低、易为保号刷题 |
| Brainscape | 一键 Smart Study 的跨学科混合队列 | 系统按 CBR + 自评；用户选 deck | 每天 1 张即续 streak（完整目标未披露） | 1–5 信心自评驱动 CBR | 门槛极低（1 张）；官方用提醒避免「what-the-hell」整体放弃 |
| RemNote | 今日目标卡数（连击默认 10 张；每日目标可摊平/全部到期/自设上限） | 系统按到期 + 文档优先级 + 考试；新卡与到期分离 | 完成每日目标；连击只需完成连击目标 | FSRS/SM-2 到期调度；「忘记」不计入目标；导入/AI 新卡隔离 | 双目标避免「没清空就断签」；冻结每 6 天 1 次、最多 2 次；配置复杂 |

## 未查到 / 不确定

1. **Duolingo 每日目标档位**（casual/regular/serious/intense 之类）、hearts 规则、streak 规则、单次 session 的结束判据：官方帮助中心为 JS 单页应用，`www.duolingo.com/help` 渲染后 FAQ 答案未展开，`duolingo.com/approach` 亦为空壳；本轮只取得官方博客对「学习路径 + 自主复习」的描述。
2. **Duolingo 下一课的排序算法**：官方博客未披露。
3. **Quizlet Learn 的 session goal 具体档位**（题数/时长）与是否有每日目标：官方文章只说「Choose a goal for your session」，未列数值。
4. **Quizlet 是否有 streak**：帮助中心搜索未出现 streak 条目，不能据此断言「没有」。
5. **Khan Academy 面向学习者的「今日推荐」界面**：只查到活动结束后的 recommended lessons，未查到独立的每日队列/每日目标。
6. **Brainscape 1–5 自评到间隔的具体映射、每日上限**：官方产品页未披露。
7. **RemNote 帮助文章日期**：页面未显示更新时间，只能确认 2026-11-17 抓取时有效。
8. 本报告只覆盖厂商自述机制，**未做独立实证**；「代价」中标注「推断」的条目不是官方结论。

## 来源（URL 列表）

- https://blog.duolingo.com/how-to-review-lessons-on-duolingo/（2026-10-01）
- https://www.duolingo.com/help（JS 渲染，FAQ 答案未取得）
- https://www.duolingo.com/approach（JS 空壳，未取得内容）
- https://help.quizlet.com/hc/en-us/articles/360030986971-Studying-with-Learn（更新 2026-11-16）
- https://help.quizlet.com/hc/en-us/articles/360048314692-Setting-up-a-study-path（更新 2026-07-22）
- https://help.quizlet.com/hc/en-us/articles/48324742264077-Studying-with-Spaced-Repetition（更新 2026-11-16）
- https://support.khanacademy.org/hc/en-us/articles/5548760867853--How-do-Khan-Academy-s-Mastery-levels-work（更新 2026-11-17）
- https://support.khanacademy.org/hc/en-us/articles/115002552631-What-are-Course-and-Unit-Mastery（更新 2026-11-12）
- https://support.khanacademy.org/hc/en-us/articles/360037127892-What-are-Mastery-Challenges-in-course-mastery（更新 2026-11-10）
- https://brilliant.org/help/features/what-are-learning-paths/（最后更新 2026-10-07）
- https://brilliant.org/help/features/what-is-a-streak/（最后更新 2026-10-07）
- https://brilliant.org/help/features/what-is-a-streak-charge/（最后更新 2026-10-07）
- https://brilliant.org/help/features/what-is-xp/（最后更新 2026-10-07）
- https://www.brainscape.com/spaced-repetition（无日期，© 2026）
- https://help.remnote.com/zh-CN/articles/7950933-目标与连击（无日期）
- https://help.remnote.com/zh-CN/articles/7925835-记忆卡片主页（无日期）
- https://help.remnote.com/zh-CN/articles/16213222-管理新卡片（无日期）
- https://help.remnote.com/zh-CN/articles/9101991-备战考试（无日期）
