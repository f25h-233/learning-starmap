# 05 人的笔记方法：入口、分层与批处理

- 调研日期：2026-11-17
- 范围：只归纳机制，不核验方法有效性；不重复 `report.md` 已覆盖的 FSRS / 闸门 / CBR / 选型。
- 标记：**官方原文** = 方法作者/官方站点；**二手整理** = 第三方指南；**本报告归纳** = 跨来源综合或推断，不是原文。

## 一句话结论

成熟方法都不把「全部笔记 / 全部卡」当入口，而是先用少量人工维护的结构层（structure note / MOC / Home note / title-as-API）做入口；材料按成熟度或可行动性分层；捕获与判定分离，压缩只在「本来就要用」时顺手做，每层都有合法的降级/丢弃出口。**「不看全部内容」是设计前提，不是失败；「每条都不给归宿」才是失败**——GTD 要求每条进 in list 的东西都被 clarify 一次，只是结果可以是扔掉、参考、someday 或 tickler。人必须做的是判断可行动性、定义下一步、命名/排序/合并、决定丢弃；捕获、聚类候选、按情境过滤、到期回捞可以自动化。

## 逐个体

### 1. Zettelkasten：structure notes / hub notes / 入口

- **它面对的问题**：笔记过千后，全文搜索和标签会返回几百条，作者「失去对档案的握力」；他在 500–700 条时引入 hub notes，1000–1500 条时引入 structure notes。【信源：https://zettelkasten.de/posts/three-layers-structure-zettelkasten/；2018-03-27；官方原文】站方 Getting Started 也明说：只靠全文搜索不够，必须建立笔记间链接。【信源：https://zettelkasten.de/posts/overview/；未标日期（访问 2026-11-17）；官方原文】
- **机制**：
  - 三层：底层内容笔记（content notes）；中层 structure notes（「目录」）；顶层 main structure notes（组织「结构笔记的集合」）。【信源：同上 three-layers；2018-03-27；官方原文】
  - structure note 是「一组笔记的集合 + 额外结构」，看起来像目录，有层级和顺序；不必服务教学，只服务作者本人。【信源：同上 three-layers；2018-03-27；官方原文】
  - 顶层结构笔记两种形成方式：自然浮现（如 Human Movement 伞状结构）或一开始就设计为顶层并用双井号标签标记（如 `##self-worth`）。【信源：同上 three-layers；2018-03-27；官方原文】
  - 双井号是入口快捷键：`#self-worth` 返回所有相关笔记；`##self-worth` 直接跳到顶层结构笔记。【信源：同上 three-layers；2018-03-27；官方原文】
  - 标签也是入口：作者说标签是「进入档案的重要入口」，但标签返回的是集合，结构笔记给集合加上结构。【信源：同上 three-layers；2018-03-27；官方原文】
  - buffer notes：在「笔记生产」与「分配给项目」之间设缓冲容器；只记 ID + 标题 + 为什么以后可能用；刻意保持非结构化，避免新笔记必须立刻并入项目。【信源：https://zettelkasten.de/posts/buffer-notes/；2018-01-19（更新 2018-03-06）；官方原文】
- **structure note 长什么样（本报告据原文合成，非原文格式）**：

```markdown
# 主题：习惯
## 子主题 A
- [[笔记 1]] — 为什么放这里
- [[笔记 2]]
## 子主题 B
- [[笔记 3]]
```

  原文只规定「结构化的链接列表、有层级和顺序、像目录」，没有规定具体字段；上面的「一句为什么」是从 buffer notes 的「ID + 标题 + 上下文」借来的。
- **落在哪个环节**：呈现（入口）/ 处理（归位与重排）/ 留存；内容笔记本身在生成与入库。
- **代价或已知失效**：
  - 结构不是预先设计的，是多年工作中「涌现」的；作者说自己没有提前规划。【信源：同上 three-layers；2018-03-27；官方原文】
  - 阈值很晚：500–700 才 hub，1000–1500 才 structure；小库用全文搜索和标签就够了，过早建结构是过度工程。【信源：同上 three-layers；2018-03-27；官方原文】
  - 需要长期手工维护；文件夹/项目被作者视为「封装复杂性」的补偿，会妨碍跨主题连接；structure note 本身也可能退化成静态目录。【信源：同上 three-layers；2018-03-27；官方原文】
  - buffer note 这个命名被作者承认「选得怪」，说明约定不直观、难传播。【信源：同上 buffer-notes；2018-01-19；官方原文】
- **对 starmap 的可迁移点**：
  - **高**：卡库前加一层「主题结构卡」，只维护少量主题入口；用户从主题进，不从待确认队列进。
  - **高**：双层入口——普通主题入口 + 少量「顶层结构卡」（跨主题、可手工钉住，等价于 `##`）；顶层卡必须少。
  - **中**：按规模触发建层：卡少时搜索即可；一次筛出几十张时才建结构层，不强制全量分类。

### 2. Nick Milo：MOC / LYT / Home note

- **它面对的问题**：笔记越多越容易丢想法；到「Mental Squeeze Point」（开始担心会丢想法）时，需要一种非破坏性的工作台；文件夹不适合想法之间的流动。【信源：https://notes.linkingyourthinking.com/Cards/The%203%20Phases%20of%20MOCs；未标日期（访问 2026-11-17）；官方原文】
- **机制**：
  - MOC 定义：一簇按上下文映射「事物」与「其他事物」的信息；实际是一篇把相关笔记链接分组的笔记；不是无聊的索引，而是「工作台 + 地图」，作者是制图者。【信源：https://notes.linkingyourthinking.com/Cards/MOCs%20%28defn%29；未标日期（访问 2026-11-17）；官方原文】
  - 三阶段（重叠）：
    1. **Gather**：新建一篇 `Subject XYZ MOC`，把相关笔记链接全部丢进去；此时只收集、不组织。【信源：https://notes.linkingyourthinking.com/Cards/Habits%20MOC%20-%20Gather；未标日期（访问 2026-11-17）；官方原文】
    2. **Collide / Develop**：把 MOC 当坩埚，让想法争夺关系位置；具体动作包括把过大的笔记拆成常青笔记、合并重复、给笔记命名、追问「它们想说什么 / 哪里冗余 / 哪条该拆 / 与哪些外部概念相关」。【信源：https://notes.linkingyourthinking.com/Cards/Habits%20MOC%20-%20Collide；未标日期（访问 2026-11-17）；官方原文】
    3. **Navigate**：用 MOC 在其中移动；原文只给阶段名与示例链接，未展开步骤。【信源：同上 3 Phases；未标日期；官方原文】
  - Home note：整个系统的「北极星」，导航到各个 MOC；设置步骤是查看 Home 里的 MOC → 点链接熟悉 → 选一个已有笔记的主题 → 把自己的笔记链到现有 MOC → 自定义。【信源：https://notes.linkingyourthinking.com/Cards/Set%20Up%20Your%20Home%20Note；未标日期（访问 2026-11-17）；官方原文】
  - 起步原则：「Less is more」；项目符号列表比复杂表格更快、更好维护；「你完全可以创建几千条笔记而一次都不看 Home note」——结构为人服务。【信源：同上 Home note；未标日期；官方原文】
- **落在哪个环节**：呈现（Home/MOC 入口）/ 处理（Collide）/ 生成（拆常青笔记）/ 入库（Gather）。
- **代价或已知失效**：
  - 手工维护：Gather 和 Collide 都靠人；MOC 可能退化成索引；站内有一篇《Commentary on the silliness of trying to maintain an A-Z list of MOCs》，说明「维护所有 MOC 的清单」是已知的麻烦（只看到标题，未读正文，不作事实展开）。【信源：https://publish-01.obsidian.md/cache/ef85e52fdf7db6b819c27e29543bbe0b；未标日期（访问 2026-11-17）；官方站点元数据】
  - 三阶段是「重叠」而非流水线；没有完成标准；何时从 Gather 进 Collide 靠「Mental Squeeze Point」的感觉。【信源：同上 3 Phases；未标日期；官方原文】
  - Home note 可能变成另一个需要维护的目录；原文承认可以完全不用它。【信源：同上 Home note；未标日期；官方原文】
- **对 starmap 的可迁移点**：
  - **高**：把「待确认卡」先自动聚成 3–5 个主题工作台（Gather），用户面对工作台而不是十几张散卡；进工作台后再批量 Collide。
  - **高**：主界面放一个 Home（只链主题 MOC），卡库降为字典；Home 不展示单卡。
  - **中**：把主题工作台做成可重排的链接列表，而不是自动分类树；允许用户合并/重命名/拆分。

### 3. Tiago Forte：渐进总结（Progressive Summarization）

- **它面对的问题**：捕获容易，把内容「送过时间」难；未来的自己不耐烦，要在几秒内判断值不值得看；压缩与上下文天然矛盾。【信源：https://fortelabs.com/blog/progressive-summarization-a-practical-technique-for-designing-discoverable-notes/；2017-12-27（更新 2023-05-16）；官方原文】
- **机制（四层 + 基线 + Remix）**：

| 层 | 动作 | 何时做 | 判断标准 | 产出 |
|---|---|---|---|---|
| Layer 0 | 原始全文 | — | — | 源文本 |
| Layer 1 | 把摘录/想法捕获进笔记 | 读到时 | 只要觉得有洞察/有趣/有用 | 原始摘录集合 |
| Layer 2 | 加粗最好的部分 | 以后本来就要 review 这条笔记时 | 关键词/短语/句子，能代表核心 | 加粗版 |
| Layer 3 | 高亮「优中优」 | 同上，顺手 | 只有真正独特/有价值才高亮 | 高亮版 |
| Layer 4 | 用自己的话写执行摘要，放笔记顶部 | 只对少数最有洞察的笔记 | 非原文转述 | 自述摘要 |
| （未编号）Remix | 改写成文章/图/视频等 | 极少数 | 想立刻变成自己思维的一部分 | 新作品 |

  - 关键规则：所有前层保留，压缩不删除原文；「机会主义压缩」——分散在时间里、在做别的事时顺手做、按信息值得多少来决定做多少。【信源：同上 Forte-PS；2017-12-27；官方原文】
  - 明确承认：总结就是丢弃大部分要点；不可能既高度压缩又保留全部上下文。【信源：同上 Forte-PS；2017-12-27；官方原文】
- **落在哪个环节**：处理 / 留存 / 呈现；不在入库。
- **代价或已知失效**：
  - L2–L4 都要求「以后本来就要 review」；如果笔记不被复用，就永远停在 L1。L4 只覆盖「少数最有洞察的笔记」，Remix 只覆盖「极少数」。【信源：同上 Forte-PS；2017-12-27；官方原文】
  - 压缩有风险：可能压错重点；靠保留前层兜底。【信源：同上 Forte-PS；2017-12-27；官方原文】
  - 没有安排「何时回来」的调度；它假设你会因为项目/写作而回来。【信源：同上 Forte-PS；2017-12-27；官方原文】
- **对 starmap 的可迁移点**：
  - **高**：卡默认只显示「一句话 claim / 摘要」（相当于 L4），详情折叠（L1–L3）；只有被点开/复用的卡才值得展开全文。
  - **高**：把压缩绑定到「本来就要用」的场景（S3 按需复用），不专门为清库存做压缩。
  - **中**：自动抽取关键字/高亮只能做到 L2–L3；L4 的「用自己的话」必须人做或人审，因为它是理解信号。

### 4. Tiago Forte：PARA

- **它面对的问题**：需要一个「告诉你每条信息放哪、去哪找」的系统；按学科主题组织不导向行动。【信源：https://fortelabs.com/blog/para/；2023-02-24（更新 2026-04-15）；官方原文】
- **机制**：
  - 四个顶层桶：Projects（有目标、短期在做）、Areas（需持续关注的责任）、Resources（感兴趣/在学的主题）、Archives（前三类中不再活跃、但想留作参考的）。【信源：同上 Forte-PARA；2023-02-24；官方原文】
  - 组织原则是「按可行动性」（organize by actionability），不是按学科主题；按你当前承诺的项目和目标来放。【信源：同上 Forte-PARA；2023-02-24；官方原文】
  - 归档是合法出口：完成/搁置的项目、不再活跃的领域、不再感兴趣的资源都进 Archives。【信源：同上 Forte-PARA；2023-02-24；官方原文】
- **落在哪个环节**：入库 / 留存 / 呈现。
- **代价或已知失效**：
  - 只有四个桶，粒度粗；「active vs inactive」的判断需要持续维护；Archives 容易变成垃圾场（此句为本报告推断）。【信源：同上 Forte-PARA；2023-02-24；官方原文 + 本报告归纳】
  - 按项目组织会忽略「现在没用、以后可能跨项目有用」的知识；Archives 是补救，但检索依赖你记得它存在（本报告推断）。【信源：同上 Forte-PARA；2023-02-24；官方原文 + 本报告归纳】
- **对 starmap 的可迁移点**：
  - **高**：按可行动性分桶：现在要用 / 以后可能用 / 归档；不要按来源或主题分待确认队列。
  - **中**：给「归档」一个明确位置和复活路径；归档不是删除，但也不该混在待确认区。
  - **低**：PARA 的四个顶层桶对卡片系统太重；只借「按可行动性」原则，不要照搬文件夹。

### 5. Andy Matuschak：Evergreen notes / writing inbox

- **它面对的问题**：大多数人只写 transient notes，不会累积；笔记要跨项目演化、贡献、积累。【信源：https://notes.andymatuschak.org/Evergreen_notes；未标日期（访问 2026-11-17）；官方原文】
- **机制**：
  - 原则：atomic（一条笔记只讲一件事，但尽量穷尽这件事）、concept-oriented、densely linked、prefer associative ontologies to hierarchical taxonomies；默认为自己写、不考虑读者。【信源：同上 Andy-Evergreen；未标日期；官方原文】
  - 原子性：太宽会漏连接、链接变浑；太碎会把链接网络切碎；没有 litmus test，只有 tradeoff；类似软件工程的 separation of concerns。【信源：https://notes.andymatuschak.org/zNUaiGAXp21eorsER1Jm9yU；未标日期（访问 2026-11-17）；官方原文】
  - 标题即 API：标题是整个笔记的抽象/句柄，可用它引用整条笔记；好 API 的技术是 separation of concerns、sharp titles（完整短语）、positive framings。【信源：https://notes.andymatuschak.org/zDh1yhNFQNxDEre12B4zd8k；未标日期（访问 2026-11-17）；官方原文】
  - writing inbox：快速捕获 transient notes，并明确与 evergreen notes 隔离；需要一个「可靠排空」的实践；作者在早晨写作时翻 inbox，挑有感觉的继续发展；多数日子大部分写作时间花在这上面；一条笔记看了几次仍不够有趣，就 archive 或 delete。【信源：https://notes.andymatuschak.org/zUP4GuzPF33dWkZPiu9N6V5；未标日期（访问 2026-11-17）；官方原文】
  - 关键句：「Inboxes only work if you trust how they're drained」；「Triage strategies for maintaining inboxes (e.g. Inbox Zero) are often too brittle」。【信源：同上 Andy-写作收件箱；未标日期；官方原文】
- **落在哪个环节**：生成（写常青笔记）/ 入库（writing inbox）/ 呈现（标题 + 链接）/ 处理（排空 inbox）/ 留存。
- **代价或已知失效**：
  - 写常青笔记很难、很慢；原子性没有正确答案，只有取舍。【信源：同上 Andy-Evergreen；Andy-原子；未标日期；官方原文】
  - inbox 必须有可信的排水规则，否则就是堆积；Andy 明确说 Inbox Zero 式 triage 往往太脆。【信源：同上 Andy-写作收件箱；未标日期；官方原文】
  - 「看几次不心动就归档/删除」意味着主动放弃一部分内容；不是所有捕获都值得发展。【信源：同上 Andy-写作收件箱；未标日期；官方原文】
- **对 starmap 的可迁移点**：
  - **高**：卡标题必须是完整 claim / 情境触发句，让「只看标题」就能做去留判断（title as API）。
  - **高**：待确认区 = writing inbox，但必须配「可信排水口」：明确看几次、什么条件转正/合并/归档/删除；没有规则就不开 inbox。
  - **中**：给卡设「被略过 N 次自动归档」；允许「看了几次不心动就删」，这是设计而不是失败。

### 6. GTD：capture / clarify 分离与 inbox 批处理

- **它面对的问题**：大脑不适合记 open loops；需要一个 100% 可信的外部系统，把「记着」变成「看得见」。【信源：https://hamberg.no/gtd/；未标日期（访问 2026-11-17）；二手整理】
- **机制（批处理流程）**：

| 步骤 | 问题 | 分支 | 动作 |
|---|---|---|---|
| Capture | 有想法/任务？ | — | 进 in list；添加门槛尽可能低；可有多个捕获点（手机/笔记本）【GTD-二手】 |
| Clarify | 是否可行动？ | 否 | 扔掉 / 参考资料 / someday-maybe / tickler（日历或 tickler file，过段时间再看）【GTD-二手】 |
| Clarify | 是 → 下一个动作是什么？ | — | 必须是物理、可见的动作（不是「计划蛋糕抽奖」，而是「发邮件给 Arthur 和 Camille 提醒烤蛋糕」）【GTD-二手】 |
| Clarify | 动作少于 2 分钟？ | 是 | 立刻做；理由：跟踪开销大于直接做【GTD-二手】 |
| Clarify | 可委托？ | 是 | waiting-for 列表，记下委托给谁、何时【GTD-二手】 |
| Clarify | 否 | — | next actions 列表【GTD-二手】 |
| Clarify | 需要多于一个动作？ | 是 | 同时进 projects 列表；项目定义 = 需要多于一个动作的目标【GTD-二手】 |
| Organize | 在哪儿做？ | — | next actions 按 context 分（@home/@computer/@office）；calendar 只放必须在某日某时做的事，其他不放进日历，避免稀释【GTD-二手】 |
| Reflect | 每周 review | — | 至少 30 分钟；检查每个项目至少有一个 next action；每个 next action 是本周真的想做/需要做的，否则移到 someday 或删掉；翻 someday/maybe 看有没有该激活的；用 trigger list 唤醒遗漏【GTD-二手】 |
| Engage | 现在做什么？ | — | 按 context/时间/精力/优先级选择当前动作（「engage」一词为本报告归纳，hamberg 原文用 context 段落表达）【GTD-二手 + 本报告归纳】 |

  - 关键规则：next action 必须是「下一个物理、可见的动作」；hamberg 称之为最重要的规则。【信源：同上 GTD-二手；未标日期；二手整理】
  - 初次 brain dump + 处理可能花很久；之后 in list 持续处理，按顺序一次一条。【信源：同上 GTD-二手；未标日期；二手整理】
  - 列表之间要有「硬边界」；系统必须可信，否则大脑不会交出 open loops。【信源：同上 GTD-二手；未标日期；二手整理】
- **落在哪个环节**：入库（capture）/ 处理（clarify）/ 呈现（context 过滤、calendar）/ 留存（projects/someday/reference）/ 复盘（weekly review）。
- **代价或已知失效**：
  - 初次 brain dump + 处理可能花很久；hamberg 明说「processing can take a while」。【信源：同上 GTD-二手；未标日期；二手整理】
  - 每周 review 至少 30 分钟；不做就会滑。【信源：同上 GTD-二手；未标日期；二手整理】
  - GTD 处理的是任务，不是知识卡；把知识卡硬套 GTD 会产生「每张卡都要有 next action」的行政负担（本报告判断）。【信源：同上 GTD-二手；本报告归纳】
- **对 starmap 的可迁移点**：
  - **高**：捕获与判定分离——聊天时只捕获 draft，绝不当场要求用户确认；确认放到独立批次。
  - **高**：每张卡必须有「下一步」：转正/合并/改写/归档/删除；不允许无限期待定（或给待定到期日）。
  - **高**：2 分钟规则变体——一眼能判断的卡当场批量过；需要思考的卡不进批量队列，转到「深处理」通道；批量节奏可按周/按主题。

### 7. Inbox Zero / 「全部已读」的争论

- **它面对的问题**：收件箱（邮件/消息/笔记）持续流入，用户想用「清空」重获控制。
- **机制（能核到的部分）**：
  - Merlin Mann 的 43folders iZero 系列原始页面已不可达：`43folders.com/izero` 显示「This domain is parked」；web.archive.org 连接超时；Wikipedia 连接被重置。因此本报告无法核对 Inbox Zero 的原始步骤与主张，只能记录旁证。【信源：https://www.43folders.com/izero；域名停放；未取得】【信源：https://web.archive.org/web/2023/https://www.43folders.com/izero；连接失败；未取得】【信源：https://en.wikipedia.org/wiki/Inbox_zero；连接失败；二手】
  - Andy Matuschak 明确反对把 Inbox Zero 式 triage 当通用方案：「Triage strategies for maintaining inboxes (e.g. Inbox Zero) are often too brittle」；他认为 inbox 能否工作取决于「你是否信任它的排空方式」。【信源：https://notes.andymatuschak.org/zUP4GuzPF33dWkZPiu9N6V5；未标日期（访问 2026-11-17）；官方原文】
  - Forte 的 PS 事实上接受「大多数笔记停在低层」：L4 只给少数，Remix 只给极少数；总结必然丢弃大部分要点。【信源：同上 Forte-PS；2017-12-27；官方原文】
  - ZK 的 buffer notes 刻意让一部分笔记「暂不分配」，作为生产与项目之间的缓冲；不要求立刻处理完。【信源：同上 ZK-缓冲区；2018-01-19；官方原文】
  - GTD 的 someday/maybe、reference、tickler 都是合法「不现在处理」的出口；但 GTD 仍要求定期 review 和排空 in list。【信源：同上 GTD-二手；未标日期；二手整理】
- **落在哪个环节**：处理 / 呈现 / 留存。
- **代价或已知失效**：
  - 「清空」作为目标会把注意力从「什么值得处理」转移到「把队列变空」；Andy 说这太脆。【信源：同上 Andy-写作收件箱；未标日期；官方原文】
  - 完全不排空也会堆；关键是「可信的排水规则」，不是「零」或「全看」二选一。【信源：同上 Andy-写作收件箱；未标日期；官方原文 + 本报告归纳】
- **对 starmap 的可迁移点**：
  - **高**：不要设计「清空待确认卡」的目标；设计「可信排水」：每天/每周处理一小批，剩余合法留在库里。
  - **中**：给积压一个「到期自动降级/归档」的机制，避免无限堆积。

## 横向对比

下表左半部分来自各方法原文；「人必须做 / 可自动化」两列是本报告归纳。

| 方法 | 入口是什么 | 怎么分层 | 批量/节奏 | 合法丢弃/降级 | 必须人做 | 可自动化 | 「不看全部」 |
|---|---|---|---|---|---|---|---|
| ZK structure notes | 主题结构笔记（TOC） | 内容 / 结构 / 主结构 3 层 | 无固定节奏；按写作需要进 | buffer notes 暂存；结构外笔记可不管 | 选主题、排序、合并、命名 | 链接反查、按标签/主题聚候选 | 是；档案像深水，只从结构入口下潜 |
| MOC / LYT | Home note → MOC | Home / MOC / 笔记 3 层 | Gather→Collide→Navigate，重叠 | 不用的 MOC 可弃；未链笔记留在库里 | 制图、重排、拆分、命名 | 按主题自动 Gather 候选 | 是；Home 只导航到 MOC |
| 渐进总结 | 笔记本身，按层展开 | L0–L4 + Remix | 只在复用/review 时顺手做 | 停在 L1 合法；L4 只给少数 | L4 自述、Remix | 抽取、加粗/高亮候选 | 是；大多数笔记本来就不会到 L4 |
| PARA | 四个顶层桶 | Projects / Areas / Resources / Archives | 随项目启动/结束移动 | Archives | 判断 active/inactive | 按项目/日期建议归档 | 是；Archives 是合法终点 |
| Evergreen + writing inbox | 标题即 API + 链接 | transient → evergreen | 每日早晨排空一小批 | 看几次不心动→archive/delete | 命名、原子化、合并、删 | 捕获、标题候选、链接建议 | 是；Inbox Zero 被明确批评为脆 |
| GTD | next actions（按 context 过滤） | in / next / waiting / projects / someday / calendar | 持续处理 + 每周 review | trash/reference/someday/tickler | 判断可行动性、定义 next action、每周 review | 捕获、提醒、到期回捞、按 context 过滤 | 每条都要 clarify，但结果可以是「不现在做」 |
| Inbox Zero | 收件箱清零 | 原文不可达 | 原文不可达 | 原文不可达 | 原文不可达 | 原文不可达 | 原文不可达；Andy 批评其脆 |

### 四问直答

| 问题 | 这些方法给出的答案 | 证据 |
|---|---|---|
| 人怎么处理积压？ | 不一次性看完；按主题开工作台，分批处理；每张卡/每条笔记给一个下一步；允许归档/丢弃 | ZK 结构层；LYT Gather/Collide；GTD 批处理；Andy 写作 inbox |
| 入口是什么？ | 少量人工维护的结构层：structure note / MOC / Home note / title-as-API；不是全库列表 | ZK 三层；LYT Home；Andy 标题即 API |
| 哪些必须人做？ | 判断可行动性/价值、定义下一步、命名/排序/合并/丢弃、写 L4 自述 | GTD clarify；LYT Collide；Andy 命名；Forte L4 |
| 哪些可以自动化？ | 捕获、按主题聚候选、按 context 过滤、到期回捞、提醒、抽取候选高亮；自动聚类只能做候选，最终排序由人 | 本报告归纳（各方法只提供原则，未给自动化实现） |
| 「不看全部」是常态还是失败？ | 「不看全部内容」是常态；「每条都不给归宿」才是失败。GTD 要求每条 in list 都被 clarify 一次，但结果可以是扔掉/参考/someday/tickler | GTD；Andy；Forte；ZK buffer |

### 对 starmap 的合成流程（建议，不是原文）

1. **生成端**：卡继续 draft，不推送；每张卡带「标题级 claim + 主题候选 + 情境触发」。
2. **入口端**：主界面只放 Home（3–5 个主题 MOC）；卡库降为字典/搜索。
3. **批处理**：每周一次 10–15 分钟，只开一个主题工作台；批量动作：全选转正 / 合并 / 归档；单卡只显示标题级 claim。
4. **生命周期**：draft 超过 N 天或被略过 M 次 → 自动归档；归档可搜索、可复活。
5. **质量信号**：不要用「确认」当质量信号；用「点开 / 复用 / 引用」当信号（本报告推断，需产品验证）。

## 未查到 / 不确定

- **Inbox Zero 原文**：`43folders.com/izero` 域名已停放；web.archive.org 连接失败；Wikipedia 连接被重置。未取得 Merlin Mann 原文，无法核对步骤与主张；只记录 Andy 的批评与旁证。【信源：见上 Inbox Zero 节】
- **GTD 官方 5 steps 页面**：gettingthingsdone.com 被 Cloudflare 拦截（fetch.py 与 fetch_js 均未取得正文）。本报告用 hamberg.no/gtd 的二手整理；官方原话与五步命名未核对。【信源：https://gettingthingsdone.com/2011/01/the-5-steps-of-getting-things-done/；2011-01（页面标题；正文未取得）；官方页面】
- **LYT 的 Navigate 阶段**：只拿到阶段名与示例链接，未拿到展开步骤。`notes.linkingyourthinking.com` 的 `+ Start Here` 页面返回 Not found；笔记源是通过 Obsidian Publish 缓存/源文件端点取得的。【信源：同上 3 Phases；未标日期；官方原文】
- **LYT 两篇反思笔记**：《The Home note vs The MOC Library》《Commentary on the silliness of trying to maintain an A-Z list of MOCs》只看到标题，未读正文；正文内容不作事实使用。【信源：https://publish-01.obsidian.md/cache/ef85e52fdf7db6b819c27e29543bbe0b；未标日期；官方站点元数据】
- **日期**：ZK overview、Andy 全部笔记、LYT 全部笔记、hamberg GTD 均未标出版日期；只能标「未标日期（访问 2026-11-17）」。
- **「不看全部」的原文主张**：没有找到任何一句「不要看全部笔记」；各方法说的是「入口选择性 + 分层 + 合法丢弃」。本报告的「接受度」列是归纳，不是原文直接主张。
- **「全部已读」正方**：未查到可引用的原始文本；不写假平衡。
- **效果数据**：各方法的成功率、积压下降幅度、用户认知负荷变化，均未查到；本报告只归纳机制，不做效果评估。

## 来源（URL 列表）

| 标签 | URL | 日期 | 类型 | 用途 |
|---|---|---|---|---|
| ZK-入门 | https://zettelkasten.de/posts/overview/ | 未标日期（访问 2026-11-17） | 官方原文 | 搜索不够、链接重要 |
| ZK-3层 | https://zettelkasten.de/posts/three-layers-structure-zettelkasten/ | 2018-03-27 | 官方原文 | 三层结构、hub/structure notes、双井号 |
| ZK-缓冲区 | https://zettelkasten.de/posts/buffer-notes/ | 2018-01-19（更新 2018-03-06） | 官方原文 | buffer notes |
| LYT-主页 | https://www.linkingyourthinking.com/ | 未标日期（访问 2026-11-17） | 官方（营销页） | 仅背景；未用于机制事实 |
| LYT-笔记站 | https://notes.linkingyourthinking.com/ | 未标日期（访问 2026-11-17） | 官方站点 | 站点入口；JS shell |
| LYT-缓存 | https://publish-01.obsidian.md/cache/ef85e52fdf7db6b819c27e29543bbe0b | 未标日期（访问 2026-11-17） | 官方 Publish 元数据 | 定位笔记文件；标题证据 |
| LYT-MOC定义 | https://publish-01.obsidian.md/access/ef85e52fdf7db6b819c27e29543bbe0b/Cards/MOCs%20%28defn%29.md | 未标日期（访问 2026-11-17） | 官方原文 | MOC 定义 |
| LYT-3阶段 | https://publish-01.obsidian.md/access/ef85e52fdf7db6b819c27e29543bbe0b/Cards/The%203%20Phases%20of%20MOCs.md | 未标日期（访问 2026-11-17） | 官方原文 | Gather/Collide/Navigate |
| LYT-Gather | https://publish-01.obsidian.md/access/ef85e52fdf7db6b819c27e29543bbe0b/Cards/Habits%20MOC%20-%20Gather.md | 未标日期（访问 2026-11-17） | 官方原文 | Gather 具体动作 |
| LYT-Collide | https://publish-01.obsidian.md/access/ef85e52fdf7db6b819c27e29543bbe0b/Cards/Habits%20MOC%20-%20Collide.md | 未标日期（访问 2026-11-17） | 官方原文 | Collide 具体动作 |
| LYT-Home | https://publish-01.obsidian.md/access/ef85e52fdf7db6b819c27e29543bbe0b/Cards/Set%20Up%20Your%20Home%20Note.md | 未标日期（访问 2026-11-17） | 官方原文 | Home note 设置 |
| Forte-PS | https://fortelabs.com/blog/progressive-summarization-a-practical-technique-for-designing-discoverable-notes/ | 2017-12-27（更新 2023-05-16） | 官方原文 | 渐进总结各层 |
| Forte-PARA | https://fortelabs.com/blog/para/ | 2023-02-24（更新 2026-04-15） | 官方原文 | PARA 四桶 |
| Andy-Evergreen | https://notes.andymatuschak.org/Evergreen_notes | 未标日期（访问 2026-11-17） | 官方原文 | 常青笔记原则 |
| Andy-原子 | https://notes.andymatuschak.org/zNUaiGAXp21eorsER1Jm9yU | 未标日期（访问 2026-11-17） | 官方原文 | 原子性与取舍 |
| Andy-标题API | https://notes.andymatuschak.org/zDh1yhNFQNxDEre12B4zd8k | 未标日期（访问 2026-11-17） | 官方原文 | 标题即 API |
| Andy-写作收件箱 | https://notes.andymatuschak.org/zUP4GuzPF33dWkZPiu9N6V5 | 未标日期（访问 2026-11-17） | 官方原文 | writing inbox / Inbox Zero 批评 |
| GTD-二手 | https://hamberg.no/gtd/ | 未标日期（访问 2026-11-17） | 二手整理 | GTD 流程、2 分钟规则、weekly review |
| GTD-官方 | https://gettingthingsdone.com/2011/01/the-5-steps-of-getting-things-done/ | 2011-01（页面标题；正文未取得） | 官方（Cloudflare 拦截） | 仅证明官方 5 steps 页面存在，正文未核对 |
| InboxZero-原站 | https://www.43folders.com/izero | 未标日期；域名停放 | 原站已失效 | 未取得 |
| InboxZero-存档 | https://web.archive.org/web/2023/https://www.43folders.com/izero | 2023 存档路径 | 存档（连接失败） | 未取得 |
| Wikipedia-InboxZero | https://en.wikipedia.org/wiki/Inbox_zero | 未标日期 | 二手（连接失败） | 未取得 |
| Todoist-GTD | https://todoist.com/productivity-methods/getting-things-done | 未标日期 | 二手（连接失败） | 未取得；备用路径 |
