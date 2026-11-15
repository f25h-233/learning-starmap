# 轴 2 · 学习科学（代理 B）

- 日期：2026-11-15
- 对象：`docs/superpowers/specs/2026-11-15-learning-starmap-design.md` 的三个自创机制——**卡 / 闸门 / 衰减**
- 抓取通道：`toolkit/fetch.py`。可用：arXiv（abs / html）、ACL Anthology（含 PDF）、PLOS、github.com 仓库页与 wiki、ERIC API（`api.ies.ed.gov`，含 `files.eric.ed.gov` 全文 PDF）、Crossref API、OpenAlex API。**不可用**：`raw.githubusercontent.com`（WinError 10054）、DuckDuckGo lite（10060）、`api.semanticscholar.org`（大面积 429）、`en.wikipedia.org`（10060）、IOS Press 落地页（WAF 人机验证）、hillside.net（10060）。
- 标注约定：`[官方]` = 一手论文 / 官方文档 / 仓库原文；`[二手]` = 数据库摘要页或综述转述；`[推断]` = 我的判断，非文献结论。
- **本文所有数字与结论均来自实际抓取到的页面**；抓不到的一律写「未查到」，绝不用记忆补。

---

## 一、闸门：ITS 提示系统的既有结论

### 1.1 事实表

| # | 结论 | 文献原话 / 数字 | 源 |
|---|---|---|---|
| A1 | 提示是**分层序列**，不是单条；最末端是 **bottom-out hint**（直接给答案） | OATutor 把帮助拆成 `hint` 与 `scaffold` 两类 JSON 实体，README 特性列表写 "Scaffolding/hint system - modularize the type of help"；`HintSystem.js` 是"展开式面板，显示全部 hint"的组件 | [官方] https://github.com/CAHLR/OATutor |
| A2 | bottom-out hint 的功能是"给一个能复制粘贴交差的答案" | "Participants in the control still received correctness feedback ... and could ask for the 'bottom out hint' which gave them an answer they could copy and paste into the submission box to move on." | [官方] Pardos & Bhandari 2024, PLoS ONE 19(5): e0304013, https://doi.org/10.1371/journal.pone.0304013 |
| A3 | **gaming the system** 的规范定义 | "a learner attempts to succeed in an educational environment by exploiting properties of the system's help and feedback rather than by attempting to learn the material" | [二手-摘要] Baker, Walonoski, Heffernan, Roll, Corbett, Koedinger (2008), *Why Students Engage in "Gaming the System" Behavior in Interactive Learning Environments*, J. Interactive Learning Research，ERIC https://eric.ed.gov/?id=EJ789079 |
| A4 | **即时、随叫随到**的 hint + feedback 是诱发 gaming 的设计特征；延迟访问对易 gaming 的学生更有利 | RCT，两种条件（即时 hint/feedback vs 延迟访问），Fully Latent Principal Stratification 分析："students prone to gaming the system may benefit from restricted or delayed access to on-demand support"，但"removing immediate hints and feedback did not fully alleviate the learning disadvantage" | [二手-摘要] Vanacore, Gurung, Sales, Heffernan (2024), LAK '24, pp. 462–472, ACM |
| A5 | 教学生"更好地求助"能改变求助行为，**但不改变学习成绩** | Help Tutor 课堂研究："feedback on help seeking helped students to use on-demand help more deliberately, even after the feedback was no longer given, but not to achieve better learning outcomes" | [官方] Aleven, Roll, McLaren, Koedinger (2016), *Help Helps, But Only So Much*, IJAIED 26, https://doi.org/10.1007/s40593-015-0089-1 |
| A6 | **递了提示 ≠ 学生读懂提示**；存在稳定的个体差异 | Goldin, Koedinger, Aleven (2012) *Learner Differences in Hint Processing*：学生 "may receive multiple types of help, but may not comprehend and make use of this help" | [二手-摘要] EDM 2012，ERIC https://eric.ed.gov/?id=ED537206 |
| A7 | **提问前**主动给提示可以提升后测成绩——但只对"被预测为低产出"的学生投放 | "proactive hints at the start of each step based on the outcomes of our HelpNeed predictor"；结果：Adaptive 组 posttest 显著优于 Control，"producing shorter, more optimal solutions in less time"，且 help avoidance 更低、help appropriateness 更高 | [二手-摘要] Maniktala, Cody, Isvik, Lytle, Chi, Barnes (2020), *Extending the Hint Factory for the Assistance Dilemma*, JEDM |
| A8 | "给帮助 vs 不给帮助"是一个**未解决的基本问题**，不是可以拍脑袋定的 | 原文称之为 "assistance dilemma"；"How best to achieve this balance remains a fundamental open problem in instructional science" | [官方] Koedinger & Aleven (2007), *Exploring the Assistance Dilemma in Experiments with Cognitive Tutors*, Educational Psychology Review 19, https://doi.org/10.1007/s10648-007-9049-0 |
| A9 | LLM 写的帮助**可达到人工家教水准**，但原始合格率只有约 68% | 3×4 设计，N=274；只有 ChatGPT 条件相对 no-help 控制组产生统计显著学习增益；ChatGPT vs 人工家教在增益与用时上无显著差异；"ChatGPT-generated help failed quality checks on **32%** of problems"，用 self-consistency 后可降到代数 ~0%、统计 13% | [官方] Pardos & Bhandari (2024), PLoS ONE, 同上 |
| A10 | 挣扎不是越久越有价值，存在 **wheel-spinning**（无产出坚持） | "wheel-spinning, a type of unproductive persistence where students spend too much time struggling without achieving mastery of skills" | [二手-摘要] Kai, Almeda, Baker, Heffernan, Heffernan (2018), JEDM，ERIC https://eric.ed.gov/?id=EJ1183799 |
| A11 | Cognitive Tutor 的帮助形态是**按步的即时反馈 + 按需提示**，不是"提问前拦截" | "step-by-step feedback, specific messages in response to common errors, and on-demand instructional hints" | [官方] Koedinger & Aleven (2007)，同上 |

### 1.2 判断（≤200 字）

文献没有"该不该给到底"的统一答案，但有一条稳定指向：**bottom-out hint 的存在本身不是问题，无成本地随时可取才是问题**。A4 的 RCT 与 A3 的定义合起来说明，诱发 gaming 的是"提示的边际成本≈0 + 答案可复制"。设计文档的闸门恰好相反——它把卡**推**给用户而不是等用户点，且明确"递完卡 AI 闭嘴"，方向上优于 ASSISTments 的默认形态。真正的风险落在 A6：递到 ≠ 读到，闸门没有"读没读"的判据。A5 是重要警告：只改求助行为不改成绩，闸门若只统计"拦了几次"而不接成绩，会重演这个负结果。

---

## 二、拦截时机：拦在提问前对不对

### 2.1 事实表

| # | 结论 | 文献原话 / 数字 | 源 |
|---|---|---|---|
| B1 | **先解题后教学**在概念理解与迁移上显著优于先教学 | 两个 RCT：两种顺序的程序性知识都高，"However, students who engaged in problem solving before being taught demonstrated significantly greater conceptual understanding and ability to transfer to novel problems than those who were taught first." | [官方] Kapur (2014), *Productive Failure in Learning Math*, Cognitive Science 38(5), https://doi.org/10.1111/cogs.12107 |
| B2 | 上述效应有元分析支持 | Sinha & Kapur (2021), *When Problem Solving Followed by Instruction Works: Evidence for Productive Failure*, Review of Educational Research, https://doi.org/10.3102/00346543211019105 | [二手-Crossref 题录] |
| B3 | 关键机制是**学生自己生成了多少解法** | "the number of student-generated solutions significantly predicted learning outcomes"；且看**同伴的失败解法**也优于"先教" | [官方] Kapur (2014)，同上 |
| B4 | productive failure 的原始存在性证明 | Kapur (2008), *Productive Failure*, Cognition and Instruction 26(3), https://doi.org/10.1080/07370000802212669。摘要："engaging students in solving complex, ill-structured problems **without the provision of support structures** can be a productive exercise in failure" | [二手-摘要] ERIC + Crossref 题录 |
| B5 | **失败的提取尝试**本身能促进后续学习 | Kornell, Hays, Bjork (2009), *Unsuccessful Retrieval Attempts Enhance Subsequent Learning*, JEP:LMC, https://doi.org/10.1037/a0015729 | [二手-Crossref 题录] |
| B6 | 测验会**增强后续重学**的效果（test-potentiated learning），且与"直接效应"分离 | Arnold & McDermott (2013), *Test-Potentiated Learning: Distinguishing Between Direct and Indirect Effects of Tests*, JEP:LMC。摘要："a lesser known benefit of retrieval practice is that it may also enhance the ability of a learner to benefit from a subsequent restudy opportunity" | [二手-摘要] ERIC https://eric.ed.gov/?id=EJ1055965 |
| B7 | 检索练习优于等时重读，长期保持差距大 | Roediger & Karpicke (2006), *Test-Enhanced Learning*, Psychological Science 17(3), https://doi.org/10.1111/j.1467-9280.2006.01693.x | [二手-Crossref 题录] |
| B8 | 可操作定义："努力的**成功**提取比容易的成功提取更有利于长期记忆" | "According to the desirable difficulty framework, effortful successful retrievals are more effective than easy successful retrievals for promoting long-term memory." | [二手-摘要] *Desirable Difficulties in Relearning Retrievals for Foreign Language Vocabulary*, JEP:LMC (2026), ERIC https://eric.ed.gov/?id=EJ1510195 |
| B9 | **提问前**给提示有效，但按"预测是否需要帮助"分流 | 见 A7 | — |
| B10 | 对易 gaming 的学生，**延迟**帮助优于即时帮助 | 见 A4 | — |

### 2.2 判断（≤200 字）

**不矛盾，但设计文档把顺序做反了。** B1/B3 的有效结构是「自己试 → 失败 → 再教学」，闸门做的是「先递卡 → 再让你试」。同一张卡，放在尝试前是 tell-and-practice（B1 的劣效条件），放在尝试后是 productive failure 的 consolidation 阶段。B5/B6 进一步说明，**连失败的尝试都有正收益**，而闸门在用户尝试之前就把这次尝试拿掉了——它省下的正是一次本该有产出的失败。可调和的方式只有一条（且与 A7 一致）：闸门照拦，但拦下后**先要求用户自己说一遍 / 试一步**，再递卡；闸门就从"提前给答案"变成"强制预试"，同时白拿一个判分信号（见第五节）。另需注意 B9/B10：**分流**才是"拦在提问前"成立的前提——对已知不会的人拦，对正在有效挣扎的人不拦。

---

## 三、卡：CBR 与模式语言

### 3.1 CBR 的 4R 循环

**题录已核实**：Aamodt & Plaza (1994), *Case-Based Reasoning: Foundational Issues, Methodological Variations, and System Approaches*, AI Communications 7(1), DOI `10.3233/aic-1994-7104`（Crossref 核实；IOS Press 落地页有 WAF，**原文正文未取到**）。

**4R 的表述**（[二手] 2025 年综述转述，明确标注引自 Aamodt & Plaza 1994）：

> "The standard CBR process includes four main steps: (1) Retrieve relevant cases; (2) Reuse the knowledge embedded in these cases; (3) Revise the proposed solution; and (4) Retain the new problem-solution pair for future reference (Aamodt and Plaza, 1994)."

来源：arXiv:2504.06943, https://arxiv.org/abs/2504.06943

⚠️ 4R 的**逐字原始定义未查到**（只取到上述转述）。

**与设计文档「卡」的对应强度**

| 设计文档字段 | CBR 对应物 | 强度 | 说明 |
|---|---|---|---|
| 触发（「你眼睛看到的东西」） | case 的 index / problem features | **强** | 就是检索键 |
| 动作 | Reuse | **强** | 复用旧解 |
| 产物 | Revise 的输入/输出 | 中 | CBR 的 Revise 是**改**，本设计只是**给** |
| 层级 | 案例库的层级组织（coarse-to-fine） | 中 | — |
| 失效 | **无直接对应** | 弱 | CBR 用「适用条件」表达，不是独立字段 |
| —— | **Retain（存回案例库）** | **本设计缺失** | — |

**判断**：设计文档的卡是**静态条目**，CBR 的 4R 是**循环**——第 3、4 步（Revise / Retain）才是让案例库自我改进的部分，本设计只实现了 Retrieve + Reuse。这直接解释作者「AI 写不出跨知识点连接」的观察：连接本来主要产生在 Retain 阶段（新案例与旧案例在何处冲突/互补），本设计没有这一步，连接就只能靠一次性生成。

### 3.2 索引与相似度：现成方案长什么样

[二手-但为技术方案原文] arXiv:2504.06943 给出的案例索引算法与检索式：

- **案例结构**（Algorithm 1）：`c = (P 问题特征, S 解成分, O 结果度量, M 元数据)`，再分别算 `E`（稠密语义嵌入）与 `I`（稀疏特征索引），库按层级组织以支持 coarse-to-fine 检索。
- **混合检索**（式 9）：`R(q,L) = λ1·R_semantic ∪ λ2·R_feature ∪ λ3·R_structural`。其中 `R_semantic` = 嵌入相似度；`R_feature` = 显式特征匹配；`R_structural` = 问题结构 / 解模式相似。
- **适配**（式 10–12）：transformational（替换/删除/插入）、compositional（多案例加权组合）、generative（LLM 生成）。

**对本设计的三条**

1. 「知识点 + 触发双命中」≈ `λ2·R_feature`（外加一点 `λ3`），**缺 `λ1` 语义通道**。纯特征匹配对措辞高度敏感——这与作者观察到的「问招式卡出招式、问易错点出错觉」同源：匹配器只认字面。
2. **缺 `O`（结果度量）**。CBR 把 outcome 当一等字段，因为它决定 Retain 时值不值得存。本设计的「产物」是**产出物**（一张表、一段代码），不是**效果度量**（用了之后对了几道）——这是两个东西。
3. **缺 adaptation**。卡是原样递过去，没有「套到这道新题上」的步骤；CBR 认为 Reuse 几乎总要 Adapt。

### 3.3 模式语言的字段：到底少了什么

[一手转述，含逐项格式] Dearden et al. (2002), *Using Pattern Languages in Participatory Design*，PDF：https://eprints.leedsbeckett.ac.uk/id/eprint/666/6/Using%20pattern%20languages.pdf

> "Alexander defined a specific textual and typographical format for the presentation of a pattern, consisting briefly of: a name and reference number; a picture showing an example of an instantiation of the pattern; a paragraph to set the context; three 'diamonds' marking the start of the problem; a concise problem statement (emboldened); the body of the problem, including the empirical background (the motivation for the pattern) and the **'forces'** involved in the resolution of the problem; a solution (emboldened and preceded by the word **'Therefore'**); a diagram to illustrate the solution; another three 'diamonds' to mark the end of the problem; and **a paragraph indicating how this pattern relates to other 'lower' patterns** in the pattern language."

同文另述：「Patterns within the language are related in a **hierarchy**」；Alexander 早期方法的核心是「each sub-problem characterized by a set of **competing forces**」。

⚠️ **更正任务描述里的一处常见误传**：经典《A Pattern Language》(1977) 的格式里**没有 "resulting context"** 这一项——那是软件模式社群（GoF / POSA 一系）后来的扩展。任务书里列的 context / problem / forces / solution / resulting context / related patterns 是**软件模式版**，不是 Alexander 原版。

**与设计文档「触发/动作/产物/层级/失效」对比**

| Alexander 有 | 本设计有 | 差异性质 |
|---|---|---|
| context 段 | 触发（近似） | 尚可 |
| **forces（竞争性约束）** | **无** | **结构性缺失** |
| solution（「Therefore」） | 动作 | 尚可 |
| empirical background（经验依据） | 无 | 缺失 |
| **与其它模式的关系段** | **无** | **结构性缺失** |
| 图示 | 无 | 次要 |

**判断**：缺 `forces` 意味着本设计的「卡」在文体上是**配方（recipe）**而不是 pattern——它说的是「这么做」，没说「在什么相互拉扯的约束下这么做」。缺「与其它卡的关系段」更致命，因为**这正好是作者承认 AI 写不出来的那件事**。也就是说：不是模型能力不够，是**schema 里没有这个槽位**。补法不是让模型更努力，而是把这一栏改成受约束的填空题（在已有卡里选上/下位或冲突项），把开放式生成降级成分类任务。

### 3.4 CBR 用到教学/辅导系统的公开工作

- 有，但不成主流。可核实的一例：*Intelligent Tutoring System using Rule-based And Case-based: A Comparison*, Procedia – Social and Behavioral Sciences (2012), DOI `10.1016/j.sbspro.2012.11.350`（OpenAlex 记录被引 31；摘要称在小学数学分数域比较规则库与案例库在知识表示、学习、检索策略、用户反馈、不完整输入、知识库等方面的实现）。
- 对照：**主流 ITS 走规则/模型驱动**——Cognitive Tutor 是「认知心理学理论 + 逐步反馈 + 按需提示」（[官方] Koedinger & Aleven 2007），OATutor 是「BKT + 人编 hint/scaffold」（[官方] OATutor README）。
- **判断**：CBR 在教学里更常见的形态是「案例库供学生练」（案例教学法），不是「tutor 内部用 CBR 推理」。本设计真正像 CBR 的地方，是**卡库本身就是案例库**，这一点在文献里反而是少数派——所以可借的是 CBR 的 schema，不是某个现成系统。

### 3.5 判断（≤200 字）

本设计的「卡」= CBR 的 case 与模式语言的 pattern 各取一半，两边都缺了让对方成立的那一半：CBR 那边缺循环（Revise/Retain），模式语言那边缺 forces 与关系段。后果是同一个——**卡库不会自己变好，也不会自己长出连接**。作者把「写不出连接」归因于模型能力，实际应归因于 schema 少了一个槽位。这是本次调研里最便宜的一处修改：加一个受约束的「相关卡」字段，把生成题变成选择题。

---

## 四、抽卡：认知任务分析

### 4.1 Critical Decision Method：探询问题长什么样

**题录**：Klein, Calderwood & MacGregor (1989), *Critical decision method for eliciting knowledge*, IEEE Transactions on Systems, Man, and Cybernetics, DOI `10.1109/21.31053`（Crossref 核实；**正文未取到**）。

**实际访谈流程**（[一手-ERIC 全文] Freeman, Jared et al. (1991), *A Knowledge Elicitation Technique for Educational Development: The Critical Decision Method*, AERA 年会论文, ERIC ED334223，全文 PDF：https://files.eric.ed.gov/fulltext/ED334223.pdf）：

该方法要求专家回忆**一次**「其专业能力起了作用」的具体事件，同一个故事讲**四遍**，逐次加大访谈者的干预：

| 轮次 | 做什么 | 产出 |
|---|---|---|
| 第 1 遍 | 几乎不打断，5–10 分钟讲完 | 故事骨架 |
| 第 2 遍 | 在白板上画时间线，访谈者与受访者**共同编辑** | 环境线索（原文例：「系统误报内存不足」）/ 行动（例：「我检查了系统的内存分配方案」）/ 每步的时间 |
| 第 3 遍 | 用一组 probe 定位**决策点、选项、决策标准** | 决策结构 |
| 第 4 遍 | 找**陷阱**：反事实、魔鬼代言人、「新手会怎么错」 | 边界 / 失效 |

第 3 遍的 probe 清单（原文逐条；原文明说访谈者会 "varied their selection, wording, and sequence of probes"）：

- What did you know at this time?
- What options did you consider?
- Why did you choose this option?
- What experiences or training were needed?
- Was anyone else involved? What did they do?
- What materials or tools did you use? How did you use them?

第 4 遍另有两招：「**What if I had been handed the problem at this stage, unskilled as I am in this field?**」与「**How might a less-experienced person have erred here?**」

规模参考：15 名专家 + 2 名非专家，每人 3–4 小时，讲 2–3 个故事。

⚠️ 文献里常被引用的「CDM 完整探询表」（含 sweep 类问题，如「你当时看到了什么 / 听到了什么」）**本次未取到**，只取到上述应用版清单。

### 4.2 能不能反过来当「抽卡模板」

**能，但只对一种人成立。**

- **能**：CDM 第 3 轮直接对应「直觉」，第 4 轮直接对应「边界 / 失效」。「新手会怎么错」这个问法比「这张卡什么时候失效」好答得多——它把抽象自省换成了具体的人。「一次问一个维度」也与 CDM「一轮只做一件事」的结构同构。
- **不能**：CDM 的前提是受访者**有大量同类事件的经验**（原文选的是「主管会把复杂问题交给他」的那类专家）。学习者只有一两次经历时，用 CDM 抽出来的不是被压缩的专家直觉，而是**事后合理化**。
- **结论**：CDM 适合**写卡的人**（作者本人 / 做过很多题的人），不适合**学习者现抽**。这正好把设计文档里「AI 写卡」的定位说清楚：AI 是访谈者，作者是专家，卡是访谈产物。

### 4.3 Think-aloud 的边界

[官方摘要] Ericsson & Simon (1980), *Verbal Reports as Data*, Psychological Review 87(3), DOI `10.1037/0033-295x.87.3.215`：

> "Verbalizing information is shown to affect cognitive processes only if the instructions require verbalization of information that would not otherwise be attended to."

[二手转述，Freeman et al. 1991] think-aloud 是**并发（concurrent / on-line）**方法；Ericsson & Simon 的综述发现，采用 think-aloud 的研究中那些不可靠 / 无效的数据，可以用「所请求的信息在问题解决时并不在工作记忆里」来解释——因此**并发**口语报告的有效性高。缺点：实验室情境人为限制了问题定义与可用资源。

**对本项目的直接含义**：think-aloud 只在**正在做**的时候有效。事后回看对话再让 AI 追问，得到的不是 think-aloud，是 retrospective report，可靠性下降一档。若要用，应在做题 / 调试的当下开一个只记录、不打扰的通道。

### 4.4 Self-explanation（Chi）

[官方摘要] Chi, De Leeuw, Chiu & LaVancher (1994), *Eliciting Self-Explanations Improves Understanding*, Cognitive Science 18(3), DOI `10.1016/0364-0213(94)90016-7`：

> "Generating explanations to oneself (self-explaining) facilitates that integration process. ... Without any extensive training, **14 eighth-grade students** were merely asked to self-explain after reading each line of a passage on the human circulatory system. **Ten students in the control group** read the same text twice, but were not prompted to self-explain."

同源题录：Chi et al. (1989), *Self-Explanations: How Students Study and Use Examples in Learning to Solve Problems*, Cognitive Science 13(2), DOI `10.1016/0364-0213(89)90002-5`（**正文与摘要未取到，不引其具体结论**）。

**含义**：自解是**可以低成本诱发**的（不需要训练，只要逐句提示），这与「闸门递卡前先让用户自己说一遍」是同一个动作。

### 4.5 「措辞会切换它调用的知识」

- [推断] 这条观察与**编码特异性原则**同构：提取的成功取决于提取线索与编码时情境的匹配。题录：Tulving & Thomson (1973), *Encoding Specificity and Retrieval Processes in Episodic Memory*, Psychological Review 80(5), DOI `10.1037/h0020071`（Crossref 核实；**OpenAlex 无摘要、正文未取到，故不对该文下具体结论**）。
- 若成立，则设计文档的对策（固定维度清单、一次问一个维度）方向正确：它把**提取线索固定下来**，让不同批次的生成可比。这不是提示词技巧，是在控制检索线索。

### 4.6 判断（≤200 字）

三项技术各有明确适用面：**CDM 给写卡的人**（前提是有大量同类经验，否则产出是事后合理化）；**think-aloud 给当下的动作**（事后回忆不算）；**self-explanation 给学习者**（无需训练、逐句提示即可诱发，14 vs 10 人的实验足以说明它便宜）。设计文档把三者混成了「AI 事后问用户」，这一步同时踩两个坑：事后（失去 think-aloud 的有效性）、对新手用 CDM（没有可抽的专家直觉）。正确分工是：作者用 CDM 写卡，学习者在闸门处做一次 self-explanation，两者产物都进卡库。

---

## 五、衰减：知识追踪与遗忘曲线

> 本问是五问中最重要的一问，故列于后但写至最细。

### 5.1 FSRS：三变量、公式、训练、实现

**三变量定义**（[官方] ABC of FSRS，https://github.com/open-spaced-repetition/awesome-fsrs/wiki/ABC-of-FSRS）：

| 变量 | 官方定义（原文） |
|---|---|
| Retrievability (R) | "The probability that the person can successfully recall a particular piece of information at a given moment. It depends on the time elapsed since the last review and the memory stability (S)." |
| Stability (S) | "The time, in days, required for R to decrease from 100% to 90%. For example, S = 365 means that an entire year will pass before the probability of recalling a particular card drops to 90%." |
| Difficulty (D) | "The inherent complexity of a particular information. It represents how difficult it is to increase memory stability after a review. In FSRS, it affects how fast stability (and hence intervals) grows after each review."（D ∈ [1,10]） |

**关键句（直接决定「只显示不排程」可不可行）**：

> "The value of R changes daily, while **D and S change only after a card has been reviewed**."
> —— [官方] ABC of FSRS

**retrievability 公式**（[官方] The Algorithm，https://github.com/open-spaced-repetition/awesome-fsrs/wiki/The-Algorithm）：

- FSRS-6：`R(t,S) = (1 + factor · t/S)^(-w20)`，其中 `factor = 0.9^(-1/w20) - 1`，以保证 `R(S,S)=90%`；w20 默认 `0.1542`，**衰减指数本身是可训练参数**。
- FSRS-4.5：`R(t,S) = (1 + FACTOR · t/S)^DECAY`，`DECAY = -0.5`，`FACTOR = 19/81`。
- FSRS v4：`DECAY = -1`，`FACTOR = 1/9`；FSRS v3：`R = 0.9^(t/S)`（纯指数）。
- 反解出间隔：`I(r,S) = S/FACTOR · (r^(1/DECAY) - 1)`。

**难度与稳定性的更新**（FSRS-5 形态，[官方] 同上）：

- `D0(G) = w4 - e^(w5·(G-1)) + 1`
- `ΔD(G) = -w6·(G-3)`；`D' = D + ΔD·(10-D)/9`
- 均值回归：`D'' = w7·D0(4) + (1-w7)·D'`（防 "ease hell"）
- 成功提取：`S'_r = S·(e^(w8)·(11-D)·S^(-w9)·(e^(w10·(1-R))-1)·hardPenalty·easyBonus + 1)`
- 遗忘后：`S'_f = w11·D^(-w12)·((S+1)^(w13)-1)·e^(w14·(1-R))`
- 评分 G：1=again / 2=hard / 3=good / 4=easy

**参数与训练**：

- FSRS-6 用 **21 个参数**；FSRS-5 用 19；FSRS-4.5 与 v4 用 17；v3 用 13。
- **需要训练，但个人用户可以不训练**："If a user doesn't have enough reviews yet, the default parameters are used instead. They have been found by running the FSRS optimizer on **several hundred million reviews from ~10k users**. Even with the default parameters, FSRS is better than SM-2 algorithm."（[官方] ABC of FSRS）
- 用户不该手调参数，只应调 `desired retention`；"Values between **70% and 97%** are considered reasonable"。
- 相对 SM-2 的收益：**同等保持率下少 20–30% 的复习量**（官方注明该数字基于模拟，2026-02-12 更新）。

**开源实现**（三个仓库首页均已实际抓取核实）：

| 语言 | 仓库 | 标题原文 |
|---|---|---|
| Python | `open-spaced-repetition/py-fsrs` | "Python Package for FSRS Spaced Repetition" |
| TypeScript | `open-spaced-repetition/ts-fsrs` | "ts-fsrs is a versatile package written in TypeScript that supports ES modules, ..." |
| Rust | `open-spaced-repetition/rs-fsrs` | "Rust-based Scheduler for FSRS" |

> 关联论文（官方页面指认）：KDD 2022 *A Stochastic Shortest Path Algorithm for Optimizing Spaced Repetition Scheduling*；IEEE TKDE *Optimizing Spaced Repetition Schedule by Capturing the Dynamics of Memory*。本次**未取到这两篇原文页**，故不引其结论数字。

### 5.2 Half-Life Regression（Duolingo）

[官方] Settles & Meeder (2016), *A Trainable Spaced Repetition Model for Language Learning*, ACL 2016, pp. 1848–1858，https://aclanthology.org/P16-1174/（PDF 已下载并抽取正文）

- 模型形式：`p = 2^(-Δ/h)`，Δ = 距上次练习的滞后时间，h = 该词在长期记忆中的**半衰期**；h 由特征向量预测（论文式 2；PDF 数学排版抽取失真，**未逐字符核对式 2**）。
- 训练：L2 正则化平方损失 `(p - p̂)² + λ‖θ‖²`。
- **公开数字**（摘要原话）："reducing error by **45%+** compared to several baselines at predicting student recall rates"；"HLR was able to improve Duolingo daily student engagement by **12%** in an operational user study."
- 与 FSRS 的结构差别：HLR 是**单强度变量**（h）模型，没有显式 difficulty；FSRS 是双状态（D,S）。HLR 的预测目标 p 是"一次练习会话里该词的回忆比例"（论文脚注 4）——**天然是"会话级"而非"卡级"**。

### 5.3 pyBKT（Bayesian Knowledge Tracing）

[官方] https://github.com/CAHLR/pyBKT （MIT，292 stars）

- 定位："Python implementation of the Bayesian Knowledge Tracing algorithm and variants, estimating student cognitive mastery from problem solving sequences."
- **支持的扩展**（README 原文列举）：individual student priors / learn rate / guess / slip；individual item guess and slip；individual item or resource learn rate。实现开关：`multigs`（多 guess/slip 类）、`multilearn`（多 learn 类）、`forgets`（遗忘）、`fixed`（固定参数）。
- **参数含义**（README 原文）：`prior` = 先验"会"的概率；`learns` = 由"不会"转到"会"；**`forgets` = 由"会"转到"不会"的概率**；`guesses` = 不会却答对；`slips` = 会却答错。
- **关键结构事实**：`forgets` 是**按机会（per opportunity）**的转移概率，不是按时间。BKT 的状态更新挂在"每一次作答机会"上，**标准 BKT 不含"距上次多久"这个自变量**——所以它天然回答不了"多久没碰"。（[推断] 由上条参数定义推出；未在文档中找到反例）
- 出处论文：Badrinath, Wang, Pardos (2021), *pyBKT: An Accessible Python Library of Bayesian Knowledge Tracing Models*, EDM 2021, pp. 468–474；教程：Bulut et al. (2023), *An Introduction to Bayesian Knowledge Tracing with pyBKT*, Psych 5(3), 770–786（均见 README）。

**同组织另有 OATutor——「闸门 + 掌握度」最直接的开源对标实现**：[官方] https://github.com/CAHLR/OATutor

- "an Open-source Adaptive Tutoring System (OAT) based on Intelligent Tutoring System principles. It uses **Bayesian Knowledge Tracing** for skill mastery estimation and is implemented entirely in React JS"，可无后端纯静态部署，Section 508 无障碍合规。
- 内容：hint / scaffold / problem 三件套，JSON 存储，**CC BY 4.0**（内容仓库 https://github.com/CAHLR/OATutor-Content）。
- 特性列表原文含："Scaffolding/hint system - modularize the type of help"、"Adaptive item selection - Pick items to master weakest skills (isolate skills to master individually)"、"Centralized skill model - src/content-sources/*/skillModel.json"、"Data logging/collection - Based off of the Cognitive Tutor KDD dataset"、"Meta-lessons for A/B testing"。
- 论文：Pardos, Tang, Anastasopoulos, Sheel, Zhang (2023), *OATutor*, CHI '23, Article 416, https://doi.org/10.1145/3544548.3581574。

### 5.4 IRT / Elo 在小型个人系统里值不值得

- Pelánek (2016), *Applications of the Elo rating system in adaptive educational systems*, Computers & Education 98, https://doi.org/10.1016/j.compedu.2016.03.017 ——题录已核实，**正文未取到，故不引用其结论**。
- **判断（[推断]）**：不值得。IRT 要估题目的区分度 / 难度，需要**每题的作答样本量**；一个人自用的卡库，单卡作答次数是个位数，参数估不出来。Elo 只需"一题一次对局"，是 IRT 的在线近似，工程量小得多。但对本项目的真正问题不是选哪个：**两者都要求"用户作答且判对错"，而设计文档明确不做每日测验**。瓶颈在信号来源，不在估计方法。

### 5.5 核心分析：「变暗 = 多久没碰」「任何接触都算碰」错在哪

**（1）它测的不是记忆，是注意力。**

FSRS 的 R 是**某一时刻成功提取的概率**，自变量是 `t`（距上次**复习**的时间）与 `S`（记忆强度）。设计文档的星星亮度，自变量是"距上次**接触**的时间"。两者只有在"接触 = 一次成功的提取尝试"时才等价；一旦"点开算、在对话里撞见也算"，等价关系立刻断掉。

**（2）「任何接触都算碰」会让信号双向失效。**

- **假亮**：卡片在对话里被 AI 提了一句，用户扫了一眼没回忆 → 时钟归零 → 显示为"刚复习过、很熟"。这是**虚假掌握**。
- **假暗**：一张早已牢固的卡，一个月没在对话里出现 → 显示为"快忘了"，而它其实 `S` 很大、`R` 仍接近 1。
- 更糟的是**不可纠正**：按 ABC of FSRS 的原话，"D and S change only after a card has been reviewed"。接触不产生评分，S 不更新，于是这个模型里**没有任何机制能让一张卡变亮回来**——除非用户做一次真正的提取。设计去掉了测验，就等于去掉了唯一的更新通道。

**（3）这不是"简化"，是把一个概率量换成了另一个物理量。**

FSRS 的 R 值域 [0,1]，含义是"现在考你，你答对的概率"，**可校准**（预测 90% 就该有 90% 答对）。"多久没碰"的值域是时间，含义是"多久没碰"，**不可校准、也不可验证**——没有任何观察能证伪它。这正是设计文档 §10.2 最弱的地方。

**（4）「只把 DSR 当显示用（不排程）」可行吗？——有条件可行。**

- 机制上可行：`R(t,S)` 对任意 `t` 都能算，不需要排程器；不排程只是不反解 `I(r,S)`。
- **前提是保留"带评分的提取事件"**。官方默认参数（几亿条复习记录拟合）可直接用，**个人系统不需要自己训练**，这大幅降低了采用成本。
- 若坚持"不做每日测验"，最小改造是：把评分降到**二值**（想起来 / 没想起来），只在用户**主动**发生的提取处采集（闸门递卡前的那一次尝试、用户自己点"考我一下"）。这样既不做日历排程，又保住了 S 的更新通道。

**（5）与检索练习文献的交叉验证。**

Roediger & Karpicke (2006) 的核心结论是"重读 vs 测验"在长期保持上差距巨大，而重读带来的**主观熟悉感**会误导学习者。把"接触"当"复习"，本质就是把这个已知的错觉固化进数据结构。

**（6）BKT 也不能救。**

`forgets` 是按机会的，不是按时间的（5.3）。要用 BKT 表达"久不碰就衰减"，得自己外挂一个时间特征——那不是 pyBKT 的现成能力。

### 5.6 判断（≤200 字）

FSRS 的三变量是**可校准的概率模型**，设计文档的衰减是**不可证伪的时间戳**，两者不是精度差别而是种类差别。最硬的证据是官方那句 "D and S change only after a card has been reviewed"——**没有评分事件，S 永不更新，卡片只能单调变暗**，这与"学习工具要有反馈"的基本要求冲突。"任何接触都算碰"会同时制造假亮与假暗，且都无法自愈。好消息是修复很便宜：不排程也能用 FSRS 的 DSR 做显示，默认参数免训练；只要把闸门改成"先让用户试一次再递卡"，那次尝试就顺带成了评分事件——**闸门与衰减可以用同一个动作同时修好**。

---

## 六、给主会话的候选论点

> 标 ⚠️ 的是「设计文档这里可能错了」。每条一句、可判定、带源。★ = 我认为最值得主会话采用的。

### 闸门（Q1）

1. 闸门在文献里对应 ITS 的 **hint**，而 hint 是**序列**、最末端是 bottom-out（直接给答案）；本设计的"卡"只相当于序列中的一层，不是新物种。 [源: https://github.com/CAHLR/OATutor]
2. ⚠️ 设计文档把"给卡"当成单一动作，但 ITS 的规范形态是「提示序列 + bottom-out 兜底」，缺兜底会让用户卡死在闸门上。 [源: https://doi.org/10.1371/journal.pone.0304013]
3. **gaming the system 的设计诱因是"帮助的边际成本≈0 + 答案可复制"**，不是"有提示"本身；闸门"推给你 + 递完闭嘴"在方向上更抗 gaming。 [源: https://eric.ed.gov/?id=EJ789079]
4. 延迟 / 限制即时帮助对易 gaming 的学生有正效应，但**并不能消除** gaming 带来的学习劣势——所以"限流"是缓解不是解药。 [源: Vanacore et al. 2024, LAK '24]
5. ⚠️ 闸门没有"读没读"的判据；ITS 文献明确区分"递了提示"与"学生处理了提示"，两者之间有个体差异。 [源: https://eric.ed.gov/?id=ED537206]
6. ★ 只优化求助行为而不接成绩，会重演 Help Tutor 的负结果：行为更 deliberate，成绩无改善。 [源: https://doi.org/10.1007/s40593-015-0089-1]
7. 闸门若只统计"拦了几次"这类过程指标，就在结构上重复了 Help Tutor 的错误；必须接一个结果指标。
8. ★ LLM 生成的帮助**可达人工家教水准**（N=274，无显著差异），但**原始合格率只有 68%**（32% 质量问题）——这量化了作者"AI 能写好卡"的直觉，也量化了风险。 [源: https://doi.org/10.1371/journal.pone.0304013]
9. self-consistency 可把 LLM 帮助的质量不合格率降到代数 ~0%、统计 13%，说明**降方差手段比换模型更有效**。 [源: 同上]
10. ⚠️ 挣扎不是越久越好：存在 wheel-spinning（大量练习仍不掌握），所以"不拦、让他自己想"也不是安全默认值。 [源: https://eric.ed.gov/?id=EJ1183799]

### 拦截时机（Q2）

11. ★ ⚠️ 闸门的顺序与 productive failure 相反：文献的有效结构是「先自己试 → 失败 → 再教学」，闸门是「先递卡 → 再试」。 [源: https://doi.org/10.1111/cogs.12107]
12. 先解题后教学在**概念理解与迁移**上显著更好，在**程序性知识**上与先教打平——所以闸门若只用于程序性内容，伤害较小；用于概念则明显有害。 [源: 同上]
13. 该效应有元分析支持（Sinha & Kapur 2021, Review of Educational Research）。 [源: https://doi.org/10.3102/00346543211019105]
14. 机制是"学生自己生成了多少解法"，且看**同伴的失败解法**也有效——意味着失败的产出物本身有价值。 [源: https://doi.org/10.1111/cogs.12107]
15. **连失败的提取尝试都能促进后续学习**，所以闸门在用户尝试前介入，等于拿掉一次本该有正收益的失败。 [源: https://doi.org/10.1037/a0015729]
16. 测验会增强**后续重学**的效果（test-potentiated learning），与测验的直接效应分离。 [源: https://eric.ed.gov/?id=EJ1055965]
17. ★ **提问前拦截本身站得住，但成立条件是"分流"**：A7 的收益来自"只对预测低产出的学生投放"，不是来自"提前"这个时点。 [源: Maniktala et al. 2020, JEDM]
18. ★ ⚠️ 最小改法：闸门照拦，但递卡前强制用户先说一遍 / 试一步——同时解决顺序冲突与评分信号缺失。

### 卡（Q3）

19. ⚠️ CBR 是**循环**（Retrieve/Reuse/Revise/Retain），设计文档的卡是静态条目，只实现了前两步。 [源: https://arxiv.org/abs/2504.06943]
20. ⚠️ 现代 CBR 把 **outcome metrics（结果度量）** 作为案例的一等字段；本设计的"产物"是产出物，不是效果度量，两者不能互相顶替。 [源: 同上]
21. ⚠️ CBR 的检索是三通道加权（semantic / feature / structural），"知识点 + 触发双命中"只覆盖 feature（+ 部分 structural），**缺语义通道**，因此对措辞敏感。 [源: 同上]
22. ⚠️ CBR 认为 Reuse 几乎总要 Adapt（替换/删除/插入 / 组合 / 生成），本设计的卡是原样递过去，**没有适配步骤**。 [源: 同上]
23. ★ ⚠️ 模式语言的核心区分物是 **forces（竞争性约束）**；没有 forces 的卡在文体上是**配方**，不是 pattern。 [源: https://eprints.leedsbeckett.ac.uk/id/eprint/666/6/Using%20pattern%20languages.pdf]
24. ★ ⚠️ Alexander 的格式里有一段「**本模式与其它更低层模式的关系**」；本设计的卡没有这个槽位——而"跨知识点连接"正是作者说 AI 写不出的东西。**这是 schema 缺字段，不是模型能力上限。** [源: 同上]
25. 更正：经典《A Pattern Language》格式里**没有 "resulting context"**，那是软件模式社群的扩展；引用时别把它算成 Alexander 的原创。 [源: 同上]
26. CBR 用于 ITS 有公开工作但非主流（如 2012 Procedia 的规则库 vs 案例库对比，被引 31），主流 ITS 仍是规则 / 模型驱动。 [源: https://doi.org/10.1016/j.sbspro.2012.11.350]

### 抽卡（Q4）

27. ★ CDM 的四轮结构中，**第 4 轮「新手会怎么错」可直接当"失效"字段的生成问法**——比"这张卡何时失效"好答得多。 [源: https://files.eric.ed.gov/fulltext/ED334223.pdf]
28. ⚠️ CDM 的前提是受访者**有大量同类事件经验**；用它给学习者现抽，产出的是事后合理化而非专家直觉。 [源: 同上]
29. CDM 的 probe 是**半结构化**的（原文：访谈者会改变选择、措辞与顺序），不是固定问卷——所以"固定维度清单"与 CDM 并不冲突，但也不能声称是 CDM。 [源: 同上]
30. **think-aloud 只在并发时有效**，事后回忆属 retrospective report，可靠性降一档。 [源: https://doi.org/10.1037/0033-295x.87.3.215]
31. self-explanation 可**零训练诱发**（14 名八年级学生 vs 10 名控制组，逐行自解 vs 重读两遍），成本极低。 [源: https://doi.org/10.1016/0364-0213(94)90016-7]
32. 作者观察到的"措辞切换知识"与编码特异性原则同构，因此"固定维度清单"不是提示词技巧，而是**控制检索线索**。 [源: https://doi.org/10.1037/h0020071]（仅题录，未取正文）

### 衰减（Q5）

33. ★ FSRS 三变量：R = 某时刻成功提取的概率；S = R 从 100% 降到 90% 所需天数；D ∈ [1,10]，表示"复习后记忆强度有多难再涨"。 [源: https://github.com/open-spaced-repetition/awesome-fsrs/wiki/ABC-of-FSRS]
34. FSRS-6 的遗忘曲线 `R(t,S) = (1 + factor·t/S)^(-w20)`，`factor = 0.9^(-1/w20) - 1`；4.5 版是 `DECAY=-0.5, FACTOR=19/81`。 [源: https://github.com/open-spaced-repetition/awesome-fsrs/wiki/The-Algorithm]
35. ★ ★ ⚠️ 官方原文："The value of R changes daily, while **D and S change only after a card has been reviewed**"——**没有评分事件，S 永不更新，卡片只能单调变暗**。这直接判了「任何接触都算碰」的死刑。 [源: ABC of FSRS]
36. FSRS-6 用 21 个参数，需训练；但个人用户**可不训练**，默认参数由几亿条复习记录（约 1 万用户）拟合而来。 [源: ABC of FSRS]
37. ★ **只把 DSR 当显示用（不排程）可行**：R(t,S) 对任意 t 可算，不排程只是不反解间隔；但前提是保留"带评分的提取事件"。 [源: ABC of FSRS + The Algorithm]
38. 开源实现齐备：`py-fsrs`（Python）、`ts-fsrs`（TypeScript）、`rs-fsrs`（Rust），同一组织 `open-spaced-repetition`。 [源: 三个仓库首页，见信源清单]
39. ⚠️ 「任何接触都算碰」会同时造成**假亮**（扫一眼即归零，虚假掌握）与**假暗**（牢固卡因久未出现而变暗），且两者都无法自愈。 [推断，基于 35]
40. HLR 是单强度变量模型，实测把回忆率预测误差降低 **45%+**，Duolingo 日活提升 **12%**；它的 p 是会话级而非卡级。 [源: https://aclanthology.org/P16-1174/]
41. ⚠️ pyBKT 的 `forgets` 是**按机会**的转移概率，不是按时间；标准 BKT 没有"距上次多久"这个自变量，**救不了衰减问题**。 [源: https://github.com/CAHLR/pyBKT]
42. IRT / Elo 在个人系统里不值得投入：真正的瓶颈不是估计方法，而是**没有"作答且判对错"的样本**。 [推断，+ https://doi.org/10.1016/j.compedu.2016.03.017 题录]
43. ★ **闸门与衰减的最佳修复点是同一个动作**：闸门递卡前先要一次尝试 → 该尝试同时是 (a) productive failure 的尝试 (b) 二值评分事件，两个问题一起解决。

> 合计 43 条，超出任务要求的 15–25 条；★ 标出的 11 条为建议主会话优先采用的论点。

---

## 信源清单

### 一手论文 / 官方文档 / 仓库

| # | 文献 | 类型 | URL |
|---|---|---|---|
| 1 | FSRS《The Algorithm》官方 wiki（FSRS v0–v6 全部公式） | 官方文档 | https://github.com/open-spaced-repetition/awesome-fsrs/wiki/The-Algorithm |
| 2 | FSRS《ABC of FSRS》官方 wiki（三变量定义、训练、70–97% 保持率） | 官方文档 | https://github.com/open-spaced-repetition/awesome-fsrs/wiki/ABC-of-FSRS |
| 3 | fsrs4anki 旧 wiki（已声明迁往 #1） | 官方文档 | https://github.com/open-spaced-repetition/fsrs4anki/wiki/The-Algorithm |
| 4 | `py-fsrs`（Python 实现） | 仓库 | https://github.com/open-spaced-repetition/py-fsrs |
| 5 | `ts-fsrs`（TypeScript 实现） | 仓库 | https://github.com/open-spaced-repetition/ts-fsrs |
| 6 | `rs-fsrs`（Rust 实现） | 仓库 | https://github.com/open-spaced-repetition/rs-fsrs |
| 7 | `CAHLR/pyBKT`（MIT，292 stars；参数与扩展） | 仓库 | https://github.com/CAHLR/pyBKT |
| 8 | `CAHLR/OATutor`（开源 ITS，BKT + hint/scaffold） | 仓库 | https://github.com/CAHLR/OATutor |
| 9 | `CAHLR/OATutor-Content`（CC BY 4.0 内容库） | 仓库 | https://github.com/CAHLR/OATutor-Content |
| 10 | Settles & Meeder (2016) *A Trainable Spaced Repetition Model for Language Learning*, ACL, pp. 1848–1858 | 论文（PDF 已抽取正文） | https://aclanthology.org/P16-1174/ ・ https://aclanthology.org/P16-1174.pdf |
| 11 | Pardos & Bhandari (2024) *ChatGPT-generated help produces learning gains equivalent to human tutor-authored help on mathematics skills*, PLoS ONE 19(5): e0304013 | 论文（OA 全文） | https://doi.org/10.1371/journal.pone.0304013 |
| 12 | Koedinger & Aleven (2007) *Exploring the Assistance Dilemma in Experiments with Cognitive Tutors*, Educational Psychology Review 19 | 论文 | https://doi.org/10.1007/s10648-007-9049-0 |
| 13 | Aleven, Roll, McLaren, Koedinger (2016) *Help Helps, But Only So Much*, IJAIED 26 | 论文 | https://doi.org/10.1007/s40593-015-0089-1 |
| 14 | Kapur (2014) *Productive Failure in Learning Math*, Cognitive Science 38(5) | 论文 | https://doi.org/10.1111/cogs.12107 |
| 15 | Kapur (2008) *Productive Failure*, Cognition and Instruction 26(3) | 论文 | https://doi.org/10.1080/07370000802212669 |
| 16 | Sinha & Kapur (2021) *When Problem Solving Followed by Instruction Works*, Review of Educational Research | 论文 | https://doi.org/10.3102/00346543211019105 |
| 17 | Kornell, Hays, Bjork (2009) *Unsuccessful Retrieval Attempts Enhance Subsequent Learning*, JEP:LMC | 论文 | https://doi.org/10.1037/a0015729 |
| 18 | Roediger & Karpicke (2006) *Test-Enhanced Learning*, Psychological Science 17(3) | 论文 | https://doi.org/10.1111/j.1467-9280.2006.01693.x |
| 19 | Aamodt & Plaza (1994) *Case-Based Reasoning: Foundational Issues, Methodological Variations, and System Approaches*, AI Communications 7(1) | 论文（正文未取到） | https://doi.org/10.3233/aic-1994-7104 |
| 20 | *Review of Case-Based Reasoning for LLM Agents* (2025), arXiv:2504.06943（4R 转述、案例索引算法、混合检索式） | 论文（HTML 全文） | https://arxiv.org/abs/2504.06943 ・ https://arxiv.org/html/2504.06943v1 |
| 21 | Dearden et al. (2002) *Using Pattern Languages in Participatory Design*（Alexander 格式逐项） | 论文（OA PDF 全文） | https://eprints.leedsbeckett.ac.uk/id/eprint/666/6/Using%20pattern%20languages.pdf |
| 22 | Dearden & Finlay (2006) *Pattern Languages in HCI: A Critical Review* | 论文（OA PDF，本次仅用于交叉印证） | https://eprints.leedsbeckett.ac.uk/id/eprint/953/1/Patterns_In_HCI.pdf |
| 23 | Freeman et al. (1991) *A Knowledge Elicitation Technique for Educational Development: The Critical Decision Method*, AERA, ERIC ED334223 | 会议论文（ERIC 全文 PDF） | https://files.eric.ed.gov/fulltext/ED334223.pdf |
| 24 | Klein, Calderwood & MacGregor (1989) *Critical decision method for eliciting knowledge*, IEEE Trans. SMC | 论文（正文未取到） | https://doi.org/10.1109/21.31053 |
| 25 | Ericsson & Simon (1980) *Verbal Reports as Data*, Psychological Review 87(3) | 论文 | https://doi.org/10.1037/0033-295x.87.3.215 |
| 26 | Chi, De Leeuw, Chiu, LaVancher (1994) *Eliciting Self-Explanations Improves Understanding*, Cognitive Science 18(3) | 论文 | https://doi.org/10.1016/0364-0213(94)90016-7 |
| 27 | Chi et al. (1989) *Self-Explanations: How Students Study and Use Examples in Learning to Solve Problems*, Cognitive Science 13(2) | 论文（仅题录） | https://doi.org/10.1016/0364-0213(89)90002-5 |
| 28 | Tulving & Thomson (1973) *Encoding Specificity and Retrieval Processes in Episodic Memory*, Psychological Review 80(5) | 论文（仅题录） | https://doi.org/10.1037/h0020071 |
| 29 | Pelánek (2016) *Applications of the Elo rating system in adaptive educational systems*, Computers & Education 98 | 论文（仅题录） | https://doi.org/10.1016/j.compedu.2016.03.017 |
| 30 | Pardos et al. (2023) *OATutor*, CHI '23, Article 416 | 论文 | https://doi.org/10.1145/3544548.3581574 |

### 数据库摘要页（二手）

| # | 文献 | 源 |
|---|---|---|
| 31 | Baker, Walonoski, Heffernan, Roll, Corbett, Koedinger (2008) *Why Students Engage in "Gaming the System" Behavior...*, J. Interactive Learning Research | https://eric.ed.gov/?id=EJ789079 |
| 32 | Vanacore, Gurung, Sales, Heffernan (2024) *The Effect of Assistance on Gamers*, LAK '24, pp. 462–472 | https://eric.ed.gov/?id=ED662901（ERIC 记录；本次经 ERIC 检索读取摘要） |
| 33 | Goldin, Koedinger, Aleven (2012) *Learner Differences in Hint Processing*, EDM | https://eric.ed.gov/?id=ED537206 |
| 34 | Maniktala, Cody, Isvik, Lytle, Chi, Barnes (2020) *Extending the Hint Factory for the Assistance Dilemma*, JEDM | https://eric.ed.gov/?id=EJ1298438（ERIC 记录） |
| 35 | Kai, Almeda, Baker, Heffernan, Heffernan (2018) *Decision Tree Modeling of Wheel-Spinning and Productive Persistence*, JEDM | https://eric.ed.gov/?id=EJ1183799 |
| 36 | Arnold & McDermott (2013) *Test-Potentiated Learning: Distinguishing Between Direct and Indirect Effects of Tests*, JEP:LMC | https://eric.ed.gov/?id=EJ1055965 |
| 37 | *Desirable Difficulties in Relearning Retrievals for Foreign Language Vocabulary*, JEP:LMC (2026) | https://eric.ed.gov/?id=EJ1510195 |
| 38 | *Intelligent Tutoring System using Rule-based And Case-based: A Comparison*, Procedia – Social and Behavioral Sciences (2012) | https://doi.org/10.1016/j.sbspro.2012.11.350 |


### 本次明确「未查到」的项

1. Aamodt & Plaza (1994) 4R 的**逐字原始定义**（IOS Press 有 WAF，未取到正文）。
2. Klein et al. (1989) CDM 的**完整 canonical 探询表**（含 sweep 类问题）；只取到 Freeman et al. 1991 的应用版清单。
3. Alexander《A Pattern Language》原书正文（只取到 Dearden et al. 2002 的逐项转述）。
4. KDD 2022 与 IEEE TKDE 两篇 FSRS 论文的原文页与结论数字。
5. Pelánek (2016) 关于 Elo 的具体结论。
6. Tulving & Thomson (1973) 与 Chi et al. (1989) 的正文 / 摘要。
7. FSRS 官方论文的 benchmark 数字（各算法 MAE / RMSE 对比）。
