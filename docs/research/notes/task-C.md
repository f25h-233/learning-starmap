# Task C：知识结构 —— 宏观知识树的数据模型、现成来源与形式化选择

> 调研日期：2026-11-15（本机 Windows 11 / 中国区）
> 方法：`python C:/Users/qwe13/.claude/toolkit/fetch.py` 纯 HTTP 抓取 + 本地 PyMuPDF 解析论文 PDF。**未使用 WebSearch / WebFetch**；**未调用 api.github.com**。
> 标注约定：每条事实给【源: URL】+ 信源/抓取日期 + 「官方 / 二手 / 实测」。

## 0. 本机网络可达性（先说清楚，避免把"抓不到"当成"不存在"）

| 状态 | 域名（2026-11-15 实测） |
|---|---|
| **可达** | aleks.com、1edtech.org、imsglobal.org、github.com（HTML 页）、unpkg.com、openstax.org、ocw.mit.edu、arxiv.org（含 export.arxiv.org）、cran.r-project.org、microsoft.github.io、pymupdf.readthedocs.io、docling-project.github.io、opendatalab.github.io、pslcdatashop.web.cmu.edu；icourse163.org / xuetangx.com / higher.smartedu.cn（仅拿到响应头） |
| **不可达 / 被掐** | en.wikipedia.org、zh.wikipedia.org（超时）、schema.org（超时）、www.wikidata.org（TLS 握手超时 ×3，明文亦被重置）、dbpedia.org（超时）、archive.org（超时）、rdrr.io（超时）、developers.google.com（连接重置）、api.conceptnet.io（502）、raw.githubusercontent.com（协调方告知已掐断） |

因此：**凡是依赖 Wikipedia / Wikidata / schema.org 原站的问题，本报告只能写「未查到」，不做数字推测。**

---

## 一、Q1 有没有比目录树更好的形式化：知识空间理论（KST）

### 1.1 KST 的原话定义（权威一手）

来源：Doignon & Falmagne, *Knowledge Spaces and Learning Spaces*, arXiv:1511.06757v1 [math.CO]，2015-11-20。**官方预印本（作者自发布）**，本机已下载 PDF 并本地解析。
【源: https://arxiv.org/abs/1511.06757 】【源: https://arxiv.org/pdf/1511.06757 】

| 概念 | 定义（原文/转述） | 出处（同一 PDF） |
|---|---|---|
| 知识结构 knowledge structure | Def 1：「a pair (Q, K) consisting of a nonempty set Q and a collection K of subsets of Q; we assume ∅∈K and Q∈K … The elements of Q are the items, and the elements of K are the **knowledge states**」 | §2 |
| 知识空间 knowledge space | Def 5：「a knowledge structure which is **closed under union** (∪-closed)」 | §3 |
| 良级 well-graded | 任意两状态 K、L 之间存在 h=\|K△L\| 的单点增删链 K=K₀…K_h=L（每步只差一个元素） | §3 |
| 可及/可降 accessible / downgradable | 任一非空状态 K 都存在 q 使 K\{q} 仍是状态；「A downgradable, finite knowledge space is called an **antimatroid**」 | §3 |
| **内缘 inner fringe** | Def 20：**K_I = { q ∈ K : K\{q} ∈ K }** | §6 The Fringe Theorem |
| **外缘 outer fringe** | Def 20：**K_O = { q ∈ Q\K : K∪{q} ∈ K }** | §6 |

原文对两个 fringe 的教学解释（§6，同一 PDF）：从状态 {c,g,h,i,j} 出发「only three items are learnable, which are a, b and f」，脚注写明含义是 "directly learnable **without requiring the mastery of any other item outside** {c,g,h,i,j}"；而回到该状态只能从 {c,g,h,i} 学 j。

→ **外缘 = 当前状态下"不欠任何前置、马上能学"的点集**；**内缘 = 已掌握集合里"去掉它状态依然成立"的边缘点**（通常是最新学会、最没被后续知识巩固的那批）。

### 1.2 KST 与"目录树 + 先修边"的根本差别

| 维度 | 目录树（单父子链） | KST |
|---|---|---|
| 原始对象 | 一个**划分**（每点唯一父节点） | 一个**状态集合族 K**（2^Q 的子集族） |
| 规模 | O(n) | 指数级（ALEKS 例：350 概念 → 数百万状态） |
| 树在图论里的位置 | 偏序的一个特例 | 树只是 K 的极简压缩（"部分序空间"的 Hasse 图） |
| "下一步学什么" | 需要额外规则（先序遍历？） | 由外缘**直接定义** |

关键推论：**"树 + 先修边" = 一个 DAG = 一个偏序**；该偏序导出的知识状态就是它的**序理想（order ideal / 下闭集）**。2026 年的 Exploration Space Theory 论文把这条迁移写明了：把 KST 迁移到选址推荐时，"valid user exploration states — **the order ideals of a poset**"。
【源: https://arxiv.org/abs/2603.06624 】（arXiv:2603.06624v1，2026-02-21，官方预印本）

→ 意思是：**只要你肯把图约束成 DAG，"知识空间"就自动存在，不必显式枚举**。这是把 KST 用在单用户本地系统的杠杆点。

### 1.3 ALEKS（商业产品）怎么用它

| 事实 | 原文/数值 | 源 |
|---|---|---|
| 理论基础 | 「ALEKS (Assessment and LEarning in Knowledge Spaces) refers to ALEKS' theoretical basis in mathematical cognitive science known as Knowledge Space Theory」 | 官方 [源: https://www.aleks.com/about_aleks/knowledge_space_theory]，页面 ©2026，抓取 2026-11-15 |
| 领域规模 | 「Algebra 1 is regarded as a domain of approximately **350 basic concepts**, giving rise to a structure of **millions of empirically feasible knowledge states**」 | 同上 |
| 测评成本 | 「an adaptive assessment based upon this Knowledge Structure, employing Markovian procedures, can gauge a student's knowledge state in … **approximately 25-30** [questions]」 | 同上 |
| 理论出处 | Doignon & Falmagne《Learning Spaces》(Springer 2011)，前身《Knowledge Spaces》(1999) | 同上 |

**"学习就绪度"怎么算**：ALEKS 产品层的说法（"Ready to Learn"）在官方 KST 页面上**没有**出现；`/about_aleks/how_it_works` 与 `/about_aleks/adaptive_assessment` 两个路径实测均返回 404。
【实测 2026-11-15】→ 因此「ALEKS 的 Ready to Learn = 外缘的产品化」属于**推断，未获官方原文支持**，本报告不把它当事实。

### 1.4 判断

KST 的全套机器（BLIM 参数估计、良级性检验、antimatroid 结构、马尔可夫自适应选题）对**单用户本地工具过重**：它要拟合指数级状态族，ALEKS 的"350 概念 / 数百万状态 / 25–30 题"是工业级投入，个人工具既没有标定数据也没有算力理由。但有**两个概念可以零成本搬**：
① **外缘**。若把"章→节→知识点 + 先修边"当成 DAG，外缘 = {所有先修节点都已在已掌握集合中的节点}，一次 O(V+E) 遍历即可，**不需要枚举状态空间**。这正好就是 UI 上"你现在能学这个"的高亮集合，直接兑现了设计文档里"太粗的闸门退化成'你学过这章吗'"的批评。
② **内缘** = DAG 中"已掌握子图的极大元"，可直接当"刚打通、最不牢"的复习候选。
结论：**要 KST 的词汇和两个 fringe，不要 KST 的状态族拟合。** 存储上把"已掌握"存成节点 ID 集合（bitset），而不是存"这章学过没"的粗颗粒布尔。

---

## 二、Q2 课程数据的标准格式值不值得用

### 2.1 1EdTech CASE

| 项 | 内容 | 源 |
|---|---|---|
| 是什么 | 「Competencies & Academic Standards Exchange (CASE)：A framework for **digitally transmitting learning standards and competencies** to ensure alignment of digital content」 | 官方 [源: https://www.1edtech.org/standards/case]，抓取 2026-11-15 |
| 数据模型（类） | **CFDocument**（一份标准文件）、**CFItem**（一条 competency 陈述）、**CFAssociation**（项与项之间的有向关系）、CFConcept、CFItemType、CFPackage、CFRubric、CFAssociationGrouping | 官方规范 CASE 1.1 Information Model [源: https://www.imsglobal.org/sites/default/files/spec/case/v1p1/information_model/caseservicev1p1_infomodelv1p0.html] |
| **关系枚举** | associationType ∈ { **isChildOf, isPeerOf, isPartOf, exactMatchOf, precedes, isRelatedTo, replacedBy, exemplar, hasSkillLevel, isTranslationOf** }（可扩展枚举，"Changed in CASE 1.1"） | 同上 |
| CFItem 字段 | fullStatement、alternativeLabel、abbreviatedStatement、**humanCodingScheme**（如 CCSS 编码）、conceptKeywords、CFItemType、listEnumeration、subject、notes | 同上 |

**最值钱的是 `precedes`**：CASE 把「层级」（isChildOf / isPartOf）和「先后」（precedes）**分开建模**，正好对应本项目"父子链"与"先修边"两种边；`exactMatchOf` 还能当跨教材去重锚点。

### 2.2 Schema.org 够不够用

> schema.org 原站本机不可达（超时）。以下取自 **schema-dts**（对 schema.org 词汇表的 TypeScript 声明镜像），标注为**二手**，属性名与注释逐条可核。

【源: https://unpkg.com/schema-dts@latest/dist/schema.d.ts 】（抓取 2026-11-15；文件约 999 KB）

| 类 | 与"树"相关的属性 | 说明 |
|---|---|---|
| **Course**（extends CreativeWork + LearningResource） | courseCode、**coursePrerequisites**（可指向 AlignmentObject / Course / Text，「Requirements may be a **pre-requisite competency**, referenced using AlignmentObject」）、hasCourseInstance、**syllabusSections**（→ Syllabus）、numberOfCredits、educationalCredentialAwarded | 先修**只到课程级** |
| **CourseInstance**（extends Event） | courseMode、courseSchedule、courseWorkload、instructor | 开课实例，无知识点 |
| **LearningResource** | **teaches**、assesses、**competencyRequired**、educationalAlignment、educationalLevel、educationalUse、learningResourceType | 条目级能力语义在这里 |
| **CreativeWork**（实测 116 个属性） | **hasPart / isPartOf / position**、about、text、educationalAlignment、teaches | 靠 hasPart+position **能**表达任意深度嵌套与顺序 |
| **AlignmentObject** | alignmentType、educationalFramework、targetName、targetUrl、targetDescription | 指向外部标准条目的"指针" |

结论性判断：Schema.org **能表达形状**（hasPart/isPartOf 嵌套 + position 排序），也**有先修语义**（coursePrerequisites / competencyRequired），但**没有"教学编排"语义**（谁先教、为什么先教），也**没有"章 / 节 / 知识点"的类型区分**（只能用 CFItemType 或自定义 @type 补）。

### 2.3 ASN（Achievement Standards Network）还活着吗

| 实测 | 结果 | 源 |
|---|---|---|
| https://asn.jesandco.org/ | **404 Not Found**（LiteSpeed 默认 404 页，1249 字节） | 实测 2026-11-15 |
| https://asn.jesandco.org/resources | **404 Not Found** | 实测 2026-11-15 |
| https://asn.desire2learn.com/ | 有响应头（CloudFront），内容未验证 | 实测 2026-11-15 |

→ 原 ASN 服务已下线；1EdTech 现行标准列表里出现的是 CASE，未见 ASN。【源: https://www.1edtech.org/standards/case】

### 2.4 Wikidata 当概念 ID 来源（本机无法验证）

| 实测 | 结果 |
|---|---|
| `www.wikidata.org/w/api.php?action=wbsearchentities&search=洛必达法则&language=zh` | TLS 握手超时 |
| 同上 search=derivative（en） | TLS 握手超时 |
| 明文 http 重试 | `WinError 10054`（连接被重置） |
| 替代品 api.conceptnet.io（zh/洛必达法则） | **502 Bad Gateway** |

→ **覆盖率：未查到。** 本机拿不到任何 Wikidata 数据，拒绝给"大概多少"的数字。方法上只提醒一条：中文工科术语（"管壳式换热器""汽蚀余量""等焓节流"）在通用知识图谱里天然稀疏，即便可达也需要先抽样实测再决定是否当锚点。

### 2.5 判断

对单用户本地工具：**CASE 借词汇、Schema.org 借形状、ASN 无视、Wikidata 暂缓**。
- CASE 的 associationType 枚举（isChildOf / isPartOf / precedes / exactMatchOf / replacedBy）与本项目的边类型几乎一一对应，**直接抄这套字符串当内部 schema 的枚举值**，代价为零，将来若要导入外部课程标准也不用改模型。它的服务端（REST binding）完全不必接。
- Schema.org 的 hasPart/isPartOf/position 足够表达"章→节→点"，但没有教学顺序语义，别指望它替你决定谁先学；适合当**导出/互操作格式**（分享给别人、被检索），不适合当内部主模型。
- ASN 已 404，别再花时间。Wikidata 本机不可达、覆盖率无法验证；即便可达，它更适合当**可选外键（QID）**而非唯一去重锚点。起步建议：教材术语表 + 归一化字符串 + 人工别名表，QID 有空再补。

---

## 三、Q3 有没有现成的"宏观知识树"可以直接拿

### 3.1 roadmap.sh

| 项 | 事实 | 源 |
|---|---|---|
| 仓库 | github.com/nilbuild/developer-roadmap，页面显示 **371,996 star**（抓取时） | 实测 [源: https://github.com/nilbuild/developer-roadmap]，2026-11-15 |
| 许可证字段 | GitHub 侧显示 **NOASSERTION**（"Other"） | 同上 |
| 许可证原文 | 「Everything including text and images in this project are protected by the copyright laws. **You are allowed to use this material for personal use but are not allowed to use it for any other purpose** including publishing the images, the project files or the content in the images in any form … you must get prior consent」 | 官方 [源: https://github.com/nilbuild/developer-roadmap/blob/master/license] |
| 顶层结构 | `.github / code_of_conduct.md / contributing.md / license / package.json / pnpm-lock.yaml / pnpm-workspace.yaml / readme.md / **roadmaps/** / scripts/ / tsconfig.json` | 实测仓库页与 tree 页 |
| roadmaps/ 内容 | 抓到的方向目录**至少 60 个**：frontend、backend、computer-science、ai-engineer、machine-learning、devops、cyber-security、claude-code、codex、cursor… | [源: https://github.com/nilbuild/developer-roadmap/tree/master/roadmaps] |
| 单个方向的内部 | 抽查 computer-science、frontend 两个目录，**都只有一个 `content/` 子目录**（没有 .json、没有 .md 概览） | 实测 tree 页 |
| 节点文件 | `roadmaps/<slug>/content/<label>@<nodeId>.md`，例：`content/2-3-4-trees@IaPd_zuLbiOCwoSHQLoIG.md`；正文 = 一段描述 + "Visit the following resources to learn more:" 资源列表，资源带 `@article@` / `@video@` 前缀；**不含父子关系、不含坐标** | 实测 [源: https://github.com/nilbuild/developer-roadmap/blob/master/roadmaps/computer-science/content/2-3-4-trees@IaPd_zuLbiOCwoSHQLoIG.md] |
| **图结构在哪** | 官方脚本说明：「Scripts that keep the `roadmaps/` content in this repository and the **roadmap.sh database** in sync」；`sync-repo-to-database.ts` 解析 md 并 POST 到 `/v1-sync-official-roadmap-topics`；`sync-content-to-repo.ts` 反向从 DB 拉内容写成 md | 官方 [源: https://github.com/nilbuild/developer-roadmap/blob/master/scripts/readme.md] |
| 站点页 | https://roadmap.sh/computer-science 为 Next.js 页面（356 KB），HTML 里**没有** nodes/edges 数据，图由站点 API 提供 | 实测 2026-11-15 |

**结论：仓库里没有树。** 节点/边的权威副本在 roadmap.sh 的数据库（编辑器后端），仓库只是**节点文案镜像**；加上许可证只允许个人使用、禁止再分发，**不能**把它的数据搬进任何要发布的学习工具。

### 3.2 learn-anything

| 项 | 事实 | 源 |
|---|---|---|
| 现仓库 | github.com/gendotnew/ai，**16,870 star** | 实测 [源: https://github.com/gendotnew/ai]，2026-11-15 |
| 许可证 | 仓库页**无 license 信息**（= 无许可证 = 默认保留所有权利） | 同上 |
| 文件 | 只有 3 个：`.gitignore`、`readme.md`、`soon.ts` | 同上 |
| readme 全文要点 | 「# [linsa.io](https://linsa.io) The idea behind the project is simple. Store any kind of digital content in a way that only you have access to it (end to end encryption)… **Currently the author of this project does not have time to develop this in public** but at some point this will be open source」 | [源: https://github.com/gendotnew/ai/blob/main/readme.md] |

**结论：learn-anything 作为"知识图谱"已经不存在。** 现在是一个指向 linsa.io 的空壳预告仓，且**无许可证**意味着历史上那份图谱数据也不能合法复用。

### 3.3 OpenStax

| 项 | 事实 | 源 |
|---|---|---|
| 书目 API 可用 | `GET https://openstax.org/apps/cms/api/v2/pages/?type=books.Book&fields=title,slug&limit=3` → `{"meta":{"total_count":129}}`，每条含 slug / title / detail_url / first_published_at | 实测 [源: https://openstax.org/apps/cms/api/v2/pages/?type=books.Book&fields=title,slug]，2026-11-15 |
| 书级详情 | `/apps/cms/api/v2/pages/867/`（Algebra 1）共 **77 个字段**，含 cnx_id、book_uuid、book_subjects、book_categories、k12book_subjects、license_name、license_url、pdf_url、webview_link、description… 但**没有任何章节/目录字段**（唯一带 content 的键都是营销文案：content_warning_text / bookstore_content / errata_content） | 实测 [源: https://openstax.org/apps/cms/api/v2/pages/867/] |
| 章节接口 | `?type=books.Chapter` → `{"message":"type doesn't exist"}`；`?child_of=867` → `total_count: 0`；书详情页 HTML（12 KB）为 JS 渲染，无章节链接 | 实测 2026-11-15 |
| 许可 | Algebra 1 的 license_name=`Creative Commons Attribution-NonCommercial-ShareAlike License`、license_version=`4.0`、license_url=cc by-nc-sa/4.0；书还带 pdf_url / webview_link | 实测 [源: https://openstax.org/apps/cms/api/v2/pages/867/] |
| 结论 | **有书目清单，没找到章节级机器可读接口**（未穷举其 CMS 的 type 名，标「未查到」） | — |

### 3.4 MIT OCW

| 项 | 事实 | 源 |
|---|---|---|
| 每门课确实有 data.json | `/courses/18-01sc-single-variable-calculus-fall-2010/data.json` 返回 JSON，**23 个字段**：course_description、course_title、department_numbers、extra_course_numbers、instructors、learning_resource_types、level、topics、term、year、site_uid、primary_course_number… | 实测 [源: https://ocw.mit.edu/courses/18-01sc-single-variable-calculus-fall-2010/data.json] |
| 有没有章节 | **没有**，全是课程级元数据 | 同上 |
| 页面 | 课程页 90 KB SSR HTML，导航链接形如 `/courses/<slug>/pages/syllabus/`；页面标注许可 **CC BY-NC-SA 4.0** | 实测 [源: https://ocw.mit.edu/courses/18-01sc-single-variable-calculus-fall-2010/] |
| 结论 | 章节层级只能抓 HTML 导航或解包课程 ZIP，**无官方"课程→章节"JSON** | — |

### 3.5 中文源

| 平台 | 实测结果 | 源 |
|---|---|---|
| 中国大学 MOOC（icourse163.org） | 首页 200、71 KB HTML（有 SSR 片段）；课程大纲页需登录/JS。**能否批量取大纲：未验证** | 实测 [源: https://www.icourse163.org/] |
| 学堂在线（xuetangx.com） | 有响应头（200），内容未验证 | 实测 |
| 国家高等教育智慧教育平台（higher.smartedu.cn） | 有响应头（200），内容未验证 | 实测 |
| 开放的概念图/知识图谱数据集 | **未查到**（无搜索引擎可用）；旁证：KDD Cup 2010 EDM 数据集仍在（Algebra I 题目数据），但**下载需登录**，是否含 skill 层级未核实 | [源: https://pslcdatashop.web.cmu.edu/KDDCup/downloads.jsp]，实测 2026-11-15 |
| 旁证：KST 有现成工具链 | R 包 `pks`「Probabilistic Knowledge Structures」，版本 **0.8-0**，发布 **2026-09-16**，GPL(≥2)，做 BLIM/SLM 拟合 | 官方 [源: https://cran.r-project.org/web/packages/pks/index.html]，抓取 2026-11-15 |

### 3.6 判断

**没有一个能直接省掉"让 LLM 凭空生成树"这一步。**
- roadmap.sh：树不在仓库、许可证禁止搬运。它真正的可借用价值是**结构范式**——节点=主题、节点带 description+资源、**文案与图分离**（md 存内容、库存拓扑）。
- learn-anything：已死且无证可依，直接划掉。
- OpenStax / MIT OCW：都只给**课程级元数据**，章节结构要自己从 HTML/PDF 挖；作为"材料源"合格，作为"现成树"不合格。二者许可都允许教学使用（OCW 是 CC BY-NC-SA 4.0，OpenStax 书目里 license_name=`Creative Commons Attribution-NonCommercial-ShareAlike License` v4.0），但都不是树。
- 中文平台反爬更严，且本机未验证可批量。
→ 现实路线仍是设计文档那条：**以培养方案/课程大纲/教材目录为骨架**，LLM 只做格式转换、分块、去重。唯一能"省一步"的地方不在这些平台，而在**教材 PDF 自带的书签目录**（见第五节）：比 LLM 生成更可信、更便宜。

---

## 四、Q4 自动层级构建：RAPTOR / GraphRAG 适不适用

### 4.1 RAPTOR 建的是什么树

| 事实 | 原文 | 源 |
|---|---|---|
| 机制 | 「We introduce … recursively **embedding, clustering, and summarizing** chunks of text, constructing a **tree with differing levels of summarization** from the bottom up」 | arXiv:2401.18059，2024-01-31，官方预印本 [源: https://arxiv.org/abs/2401.18059] |
| 用途 | 「At inference time … retrieves from this tree, integrating information across lengthy documents at different levels of abstraction」 | 同上 |
| 边语义 | 「是……的摘要 / 属于同一聚类」；聚类依据 = 向量相似度 | 推断（由上句机制推出，原文未直说边语义） |

### 4.2 Microsoft GraphRAG 的层级按什么分

| 事实 | 原文 | 源 |
|---|---|---|
| 建图 | 文本单元 → 抽实体/关系 → 图；Community = 「Once the graph of entities and relationships is built, we perform **hierarchical community detection** on them to create a clustering structure」 | 官方文档 [源: https://microsoft.github.io/graphrag/index/default_dataflow/]，抓取 2026-11-15 |
| 层级算法 | 「we generate a hierarchy of entity communities using the **Hierarchical Leiden Algorithm**. This method will apply a **recursive community-clustering** to our graph **until we reach a community-size threshold**」 | 同上 |
| 上层内容 | Community Report：「The contents of each community are summarized into a generated report」 | 同上 |

→ 层级 = **模块度/连边密度**驱动的社区树，切分层数由"社区大小阈值"决定，与"教学单元"无关。

### 4.3 关键判断

**拿教材喂 RAPTOR/GraphRAG，出来的树不能直接当课程树。** 因为三种拓扑不是一回事：

| 拓扑 | 谁决定 | 方向性 | 度量 |
|---|---|---|---|
| 课程树（教学编排序） | 人（教材作者/培养方案） | 有向：第 3 章在第 4 章之前 | 无（是约定） |
| RAPTOR 摘要树 | 向量相似度聚类 | 无向、可交换 | 余弦距离 |
| GraphRAG 社区树 | 图的连边密度（Leiden 模块度） | 无向 | 模块度/社区规模 |

把教材灌进去，得到的是"这本书讲了哪些话题、话题怎么抱团"的地图，**恰恰丢掉"先极限后导数""先精馏后吸收"这个唯一要命的信息**——而这正是设计文档里"跨课程先修边"要的东西。它们能体面胜任的只有两件事：
① 给已有树的节点**补描述、生成"这个概念在书里哪几段"的索引**（摘要层天然对齐"粗/细两种粒度"）；
② 发现"两个知识点总是一起出现/语义很近"→ 作为**先修边的候选**交人裁决。
旁证：2026 年有论文专门拿 KST 的"可允许状态 + 即时下一步"当参考集去**评测** LLM 的下一步推荐（arXiv:2611.13667，2026-11-10），另有论文检验 LLM 是否具备连贯知识结构（arXiv:2609.05245，2026-09-04）——说明"机器能否正确推先修"本身是开放问题，不能拿聚类结果冒充。
【源: https://arxiv.org/abs/2611.13667 】【源: https://arxiv.org/abs/2609.05245 】

**判断（约200字）**：RAPTOR 与 GraphRAG 都是**为检索服务的索引结构**，不是**为教学服务的课程结构**。前者按语义相似度自底向上聚成摘要树，后者按连边密度递归切社区，两者都没有"先后"这个概念——而课程树的全部价值就在先后。硬用会得到一棵"看起来像大纲"的树，但父子关系是"讲法相似"而不是"学完才能学"，用它做闸门会比没有树更糟（错误的前置会永久锁死节点）。正确用法是降级为**辅助**：补节点描述、给节点定位原文段落、生成先修边候选。若要自动生成边，必须用 KST 式的参考集验证（可允许状态/外缘），而不是相似度。

---

## 五、Q5 教材 PDF 的目录结构能不能稳定拿到

### 5.1 最轻的办法：PDF 自带书签（outline）

| 事实 | 原文/实测 | 源 |
|---|---|---|
| API | `Document.get_toc(simple=True)`：「Creates a table of contents (TOC) out of the document's **outline chain**」 | 官方 [源: https://pymupdf.readthedocs.io/en/latest/document.html]，抓取 2026-11-15 |
| 返回格式 | 「a list of lists. Each entry has the form **[lvl, title, page, dest]**」；`lvl` 为正整数，「The first entry is always 1. Entries in a row are either **equal, increase by 1, or decrease by any number**」；`page` 为 1-based，无目标则 **-1**；`dest` 仅当 `simple=False` 时给出（kind/file/page/to/zoom/xref/color/bold/italic/collapse/nameddest） | 同上 |
| 写回 | `set_toc()` 接受同一格式 `[lvl, title, page[, dest]]`；`lvl` 必须 1 开头、且最多比前一项大 1 | 同上 |
| **本机实测** | PyMuPDF **1.28.2**（Python 3.14 / win32）解析 arXiv:1511.06757（51 页）→ `get_toc()` 返回 **12 条**：10 条 1 级（第 1–10 章）+ 2 条 2 级（10.1 / 10.2），层级正确 | 本地实测 2026-11-15 |

→ 一条命令拿层级，成本≈0。**这是最该先试的路径。**

### 5.2 解析器路线：MinerU / docling

| 工具 | 可核实的事实 | 源 |
|---|---|---|
| MinerU（4.1） | 输出含 `middle_json`；`RenderFormat` 有 MARKDOWN / HTML / LATEX / DOCX / EPUB / PDF / **STRUCTURED_CONTENT** / **CONTENT_LIST**（`list[dict]`）/ **CONTENT_LIST_V2**（按页分组的 `list[list[dict]]`）；文档在讲标题排版时明确区分 "chapter type/level" 与 "local hierarchy" | 官方 [源: https://opendatalab.github.io/MinerU/reference/output_files/]，抓取 2026-11-15 |
| MinerU 的层级字段名 | **未核实**（`text_level` 之类的具体 key 未在本机抓到的页面出现，不做断言） | — |
| docling | 文档站有独立条目 **"PDF heading levels"**，说明其支持给 PDF 标题赋层级 | 官方 [源: https://docling-project.github.io/docling/]；该条目正文页本机只取到导航，正文未抓到 |

### 5.3 坑（按危害排序）

1. **扫描版没有 outline**：无书签时 `get_toc()` 直接返回空列表，只能 OCR + 版面/字号推断层级。
2. **目录页是图片**：中文教材常见整页扫描的"目录"，文字层为空；同时书的 outline 往往也缺失，`get_toc()` 救不了。
3. **页码偏移**：目录印 "1-1 / 正文第 1 页"，PDF 实际页码 +N，需要建偏移映射；`[lvl,title,page]` 的 page 只在 outline 存在时才可信。
4. **层级跳变**：`get_toc()` 明确允许 lvl "decrease by any number"，直接按 lvl 建树会因为跳级产生孤儿节点，必须自己补父链。
5. **双栏/公式/图表**：解析器阅读顺序错乱会把"节标题"混进正文，或把表标题当层级。
6. **多版本漂移**：同一教材不同版次章节编号会变，节点 ID 不能用章节号，要用"名称 + 上下文"的稳定语义键。

### 5.4 判断

**先 `get_toc()`，再考虑解析器。** 有书签的电子版教材（出版社 PDF、多数影印/重排版）一条 API 就能拿到 (level, title, page)，本机实测 51 页论文的 12 条层级完全正确，成本接近零。**只有 `get_toc()` 返回空**（扫描版/无书签）时才上 MinerU 或 docling 做版面识别 + 标题层级，而且必须人工抽检——它们给的是"这行像标题"的概率，不是"这是第 2 章第 3 节"的事实。
落地建议：把 TOC 抽取写成**三级降级**——① PDF outline；② 解析器标题层级；③ 目录页 OCR + 正则（`第[一二三…\d]+章`）。每一级都记录**来源与置信度**，因为设计文档说"猜错要重挂全部卡片"，那么"这条层级从哪来"必须成为数据的一部分，才能做局部重挂而不是全量重算。

---

## 六、给主会话的候选论点

1. **外缘/内缘是本项目最便宜的高价值概念**：外缘 K_O={q∉K : K∪{q}∈K}、内缘 K_I={q∈K : K\{q}∈K}（Doignon & Falmagne, Def 20）[源: https://arxiv.org/abs/1511.06757 ]。
2. **在 DAG 上外缘不需要状态族**：树+先修边=偏序，状态=序理想，外缘={先修全满足的节点}，O(V+E) 可算 [源: https://arxiv.org/abs/2603.06624 ]。
3. **KST 的状态族（指数级）不要实现**：ALEKS 的 Algebra 1 = 约 350 个基本概念 → 数百万可行状态，用 25–30 题定位；个人工具没有这个数据量 [源: https://www.aleks.com/about_aleks/knowledge_space_theory ]。
4. **CASE 的关系枚举正好覆盖本项目两种边**：isChildOf / isPartOf 表层级、**precedes** 表先后、exactMatchOf 表跨教材同义——直接抄枚举名当内部 schema [源: https://www.imsglobal.org/sites/default/files/spec/case/v1p1/information_model/caseservicev1p1_infomodelv1p0.html ]。
5. **Schema.org 够表达形状、不够表达教学**：Course 有 coursePrerequisites（可指 Course/AlignmentObject/Text）、LearningResource 有 teaches/competencyRequired、CreativeWork 有 hasPart/isPartOf/position，但没有"章/节/点"类型与教学序语义 [源: https://unpkg.com/schema-dts@latest/dist/schema.d.ts ]（二手镜像）。
6. **ASN 已死**：asn.jesandco.org 根路径与 /resources 均 404（LiteSpeed），CASE 是继任 [实测 2026-11-15]。
7. **Wikidata 覆盖率未查到**：本机对 www.wikidata.org 三次尝试均握手超时/连接重置，ConceptNet 亦 502；不给任何覆盖率数字 [实测 2026-11-15]。
8. **roadmap.sh 的树不在仓库里**：仓库只镜像 `roadmaps/<slug>/content/<label>@<nodeId>.md`（描述+资源链接），图在 roadmap.sh 数据库，官方脚本双向同步 [源: https://github.com/nilbuild/developer-roadmap/blob/master/scripts/readme.md ]。
9. **roadmap.sh 许可证不可搬运**：NOASSERTION；原文允许 "personal use"、禁止其他任何用途包括发布内容，需事先同意 [源: https://github.com/nilbuild/developer-roadmap/blob/master/license ]。
10. **learn-anything 已不是知识图谱**：仓库只剩 3 个文件，readme 改指 linsa.io 并称作者无暇公开开发；无许可证（默认保留所有权利）[源: https://github.com/gendotnew/ai/blob/main/readme.md ]。
11. **OpenStax 有书目 API、无章节 API**：CMS 返回 129 本书（title/slug/detail_url），书详情无章节字段，`books.Chapter` 类型不存在、`child_of` 为空 [实测 2026-11-15]。
12. **MIT OCW 的 data.json 只有课程级元数据**（实测 23 个字段，含 instructors/level/topics/term/learning_resource_types），章节要靠 HTML 导航或课程 ZIP [实测 2026-11-15]。
13. **RAPTOR 的树是"摘要聚类树"**：递归 embedding / clustering / summarizing，自底向上，服务检索 [源: https://arxiv.org/abs/2401.18059 ]。
14. **GraphRAG 的层级是 Leiden 社区树**：递归社区聚类到"社区大小阈值"，产出 Community Report [源: https://microsoft.github.io/graphrag/index/default_dataflow/ ]。
15. **两者都不能直接当课程树**：教学编排序（有向、人定）≠ 语义相似聚类（无向、可交换）≠ 共现社区密度（无向）；喂教材只会得到话题地图，丢掉"第 3 章在第 4 章之前"。
16. **RAPTOR/GraphRAG 的正确用法是补边候选**：用"总一起出现/高相似"生成先修边候选交人裁决——与作者实测"叶子能生成、边不能生成"互相印证。
17. **`PDF.get_toc()` 是拿章节层级的最便宜路径**：返回 `[lvl,title,page,dest]`，首条 lvl 恒为 1、行内只能相等/+1/任意下降，page 无目标为 -1；本机 PyMuPDF 1.28.2 实测 51 页论文取到 12 条正确层级 [源: https://pymupdf.readthedocs.io/en/latest/document.html ]。
18. **解析器只该当兜底**：MinerU 4.1 输出 middle_json / CONTENT_LIST(V1/V2) / STRUCTURED_CONTENT，docling 有 "PDF heading levels" 专章；但两者表示层级的具体字段名**未核实** [源: https://opendatalab.github.io/MinerU/reference/output_files/ ；https://docling-project.github.io/docling/ ]。
19. **"层级来源"必须进数据模型**：每个节点带 source（outline / parser / OCR-regex）与置信度，才能支撑"猜错时局部重挂"而非全量重算。
20. **LLM 推先修本身是开放问题**：2026 年两篇 arXiv 论文分别以 KST 参考集评测 LLM 下一步推荐（arXiv:2611.13667，2026-11-10）、检验 LLM 是否具备连贯知识结构（arXiv:2609.05245，2026-09-04）[源: https://arxiv.org/abs/2611.13667 ；https://arxiv.org/abs/2609.05245 ]。

---

## 信源清单

| # | 标题 | URL | 类型 | 日期 |
|---|---|---|---|---|
| 1 | Doignon & Falmagne, *Knowledge Spaces and Learning Spaces*（Def 1/5/20：知识结构、∪-闭、内缘、外缘） | https://arxiv.org/abs/1511.06757 ；PDF https://arxiv.org/pdf/1511.06757 | 官方预印本（本地 PyMuPDF 解析） | 2015-11-20 |
| 2 | *Exploration Space Theory*（KST → 偏序的序理想） | https://arxiv.org/abs/2603.06624 | 官方预印本 | 2026-02-21 |
| 3 | *Benchmarking LLM Next-Step Recommendations with KST* | https://arxiv.org/abs/2611.13667 | 官方预印本 | 2026-11-10 |
| 4 | *Do LLMs Exhibit Coherent Knowledge Structures … KST* | https://arxiv.org/abs/2609.05245 | 官方预印本 | 2026-09-04 |
| 5 | ALEKS — Knowledge Space Theory | https://www.aleks.com/about_aleks/knowledge_space_theory | 官方 | 页面 ©2026，抓 2026-11-15 |
| 6 | 1EdTech — CASE 标准页 | https://www.1edtech.org/standards/case | 官方 | 抓 2026-11-15 |
| 7 | CASE 1.1 Information Model（CFItem/CFAssociation/associationType 枚举） | https://www.imsglobal.org/sites/default/files/spec/case/v1p1/information_model/caseservicev1p1_infomodelv1p0.html | 官方规范 | 抓 2026-11-15 |
| 8 | schema-dts（Schema.org 词汇的 TS 声明镜像） | https://unpkg.com/schema-dts@latest/dist/schema.d.ts | **二手**（原站不可达） | 抓 2026-11-15 |
| 9 | ASN 根路径 / /resources | https://asn.jesandco.org/ ；https://asn.jesandco.org/resources | 实测 404 | 2026-11-15 |
| 10 | roadmap.sh 仓库 | https://github.com/nilbuild/developer-roadmap | 实测（371,996 star，NOASSERTION） | 2026-11-15 |
| 11 | roadmap.sh 许可证原文 | https://github.com/nilbuild/developer-roadmap/blob/master/license | 官方 | 2026-11-15 |
| 12 | roadmap.sh 内容同步脚本说明 | https://github.com/nilbuild/developer-roadmap/blob/master/scripts/readme.md | 官方 | 2026-11-15 |
| 13 | roadmap.sh 节点 md 样例 | https://github.com/nilbuild/developer-roadmap/blob/master/roadmaps/computer-science/content/2-3-4-trees@IaPd_zuLbiOCwoSHQLoIG.md | 实测 | 2026-11-15 |
| 14 | learn-anything（gendotnew/ai）readme | https://github.com/gendotnew/ai/blob/main/readme.md | 实测（无许可证） | 2026-11-15 |
| 15 | OpenStax CMS 书目 API | https://openstax.org/apps/cms/api/v2/pages/?type=books.Book&fields=title,slug | 实测（129 本） | 2026-11-15 |
| 16 | OpenStax 书详情（Algebra 1） | https://openstax.org/apps/cms/api/v2/pages/867/ | 实测 | 2026-11-15 |
| 17 | MIT OCW 课程 data.json | https://ocw.mit.edu/courses/18-01sc-single-variable-calculus-fall-2010/data.json | 实测 | 2026-11-15 |
| 18 | MIT OCW 课程页 | https://ocw.mit.edu/courses/18-01sc-single-variable-calculus-fall-2010/ | 实测（CC BY-NC-SA 4.0） | 2026-11-15 |
| 19 | KDD Cup 2010 EDM 数据集 | https://pslcdatashop.web.cmu.edu/KDDCup/downloads.jsp | 实测（下载需登录） | 2026-11-15 |
| 20 | R 包 pks（Probabilistic Knowledge Structures） | https://cran.r-project.org/web/packages/pks/index.html | 官方（v0.8-0, GPL） | 2026-09-16 |
| 21 | RAPTOR 论文 | https://arxiv.org/abs/2401.18059 | 官方预印本 | 2024-01-31 |
| 22 | Microsoft GraphRAG 默认数据流（Leiden 层级社区） | https://microsoft.github.io/graphrag/index/default_dataflow/ | 官方文档 | 抓 2026-11-15 |
| 23 | PyMuPDF `Document.get_toc()` | https://pymupdf.readthedocs.io/en/latest/document.html | 官方文档 + 本地实测（1.28.2） | 抓 2026-11-15 |
| 24 | MinerU 输出格式 | https://opendatalab.github.io/MinerU/reference/output_files/ | 官方文档 | 抓 2026-11-15 |
| 25 | docling 文档站（含 "PDF heading levels" 条目） | https://docling-project.github.io/docling/ | 官方文档 | 抓 2026-11-15 |
| 26 | ConceptNet API（502 Bad Gateway） | https://api.conceptnet.io/c/zh/洛必达法则 | 实测失败 | 2026-11-15 |

### 本报告明确「未查到 / 未验证」的项
- Wikidata 对中文工科概念的覆盖率（域名不可达）——**无任何数字**。
- ALEKS 官方对 "Ready to Learn / 学习就绪度" 的定义原文（相关路径 404）；"=外缘"为**推断**。
- OpenStax 章节级接口（未穷举 CMS type 名）。
- 中国大学 MOOC / 学堂在线 / 国家智慧教育平台的大纲能否批量抓取（仅验证到域名可达）。
- MinerU / docling 输出中表示标题层级的具体字段名。
- 中文高数/线代/工程类开放概念图数据集（无搜索引擎可用，未定位到可下载来源）。
- roadmap.sh 是否有公开 API 暴露 nodes/edges（站点页未内嵌图数据，API 路径未找到）。
