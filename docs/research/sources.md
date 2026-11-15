# 源档（本课题采用「降级账本」：源档合并为单文件，校验脚本未跑）

> 说明：kaoju 标准要求一源一文件 + `sources.csv` + `claims.csv` + 机器校验。
> 本轮经用户裁决裁掉了红队（对象是成品与开源项目，官方一手材料为主，伪造风险低），
> 相应地把源档合并成本文件以省成本。**降级模式：未做机器校验。**

---

## [01] OATutor — Open-source Adaptive Tutoring System（CHI'23）

- URL: https://github.com/CAHLR/OATutor
- 类型: 一手 ｜ 可信度 5 ｜ access: full ｜ 日期: 2026-11-14（最后提交）
- 发现路径: `GitHub API search | OATutor | en`
- 利益标注: —

> OATutor is an Open-source Adaptive Tutoring System (OAT) based on Intelligent Tutoring System principles. It uses Bayesian Knowledge Tracing for skill mastery estimation and is implemented entirely in React JS with optional logging using Firebase.

> The system can be deployed to git-pages without the use of any backend. For LMS integration, a middleware backend is required by Learning Tools Interoperability (LTI).

> OATutor is Section 508 accessibility compliant.

> This content repository contains problems curated from OpenStax and classroom syllabus with hints and scaffolds authored by the OATutor Project.

> Our journal paper, reporting finding on learning gains and LLM-based hint generation with OATutor: https://doi.org/10.1371/journal.pone.0304013

**要点**：280 star / MIT / 1,063 commits / 2026-11-14 仍在提交。内容库含 **Calculus Volume 1**、**Pre-Calculus Essentials (UC Berkeley Math 1B)**、College Algebra，全部 JSON。同 org（CAHLR, UC Berkeley）出品 `pyBKT`。**无后端可部署**（React + git-pages）。

---

## [02] OpenTutor — 本地优先的块式自适应学习工作台

- URL: https://github.com/zijinz456/OpenTutor
- 类型: 一手（自述）｜ 可信度 4 ｜ access: full ｜ 日期: 2026-11-13
- 发现路径: `GitHub API search | ai tutor self-hosted in:name,description | en`
- 利益标注: self-reported

> The first block-based adaptive learning workspace that runs locally. Drop in a PDF. Get an AI tutor that actually adapts to how you learn.

> Grounded in learning science — FSRS spaced repetition, knowledge graphs, cognitive load detection. Upload → AI Teaches → You Practice → AI Remembers → AI Reminds → Repeat

> Knowledge Graph (LOOM) [Experimental] — Tracks concept mastery, prerequisite relationships, and weak areas. Based on LOOM.

> Semantic Review (LECTOR) [Experimental] — Extends FSRS with knowledge-graph-aware review prioritization... prioritizes prerequisites before dependents.

> Local-first with Ollama by default. Switch to OpenAI, Anthropic, DeepSeek, Gemini, Groq, vLLM, LM Studio, OpenRouter, or any OpenAI-compatible endpoint.

**要点**：175 star / MIT / FastAPI + Next.js / 有 Windows 原生启动器（不必 Docker）。架构明确含 `learning_science/`（BKT、难度选择、认知负荷）、`spaced_repetition/`（FSRS）、`search/`（BM25 + vector 混合）。
**与 design 的方向相反**：它是「材料 → 自动生成卡/测验」，正是设计文档要避免的路线；没有「会话 → 卡」，也没有闸门。
**未验证**：README 称基于 LOOM 与 LECTOR 两篇 arXiv 2025 论文；LOOM 已核实存在（见 [05]），**LECTOR 用 arXiv API 未检索到**。

---

## [03] Bloom — 基于 2-Sigma 的私人 AI 导师

- URL: https://github.com/Li-Evan/Bloom
- 类型: 一手（自述）｜ 可信度 4 ｜ access: full ｜ 日期: 2026-11-13
- 发现路径: `GitHub API search | ai tutor self-hosted in:name,description | en`
- 利益标注: self-reported

> In 1984, educational psychologist Benjamin Bloom discovered that students receiving one-on-one tutoring scored 2 standard deviations (+2σ) above the classroom average — jumping to the top 2% . Bloom called this the "2 Sigma Problem": the effect is proven, but personal tutors don't scale.

> It generates a structured syllabus, delivers lessons one at a time, reads your annotations and feedback, then tailors the next lesson to your exact understanding level — just like a real tutor would.

> Knowledge map — every course is placed on a shared tree of knowledge (a frozen snapshot of Wikipedia's Vital Articles), with the topics you actually read and neighbouring directions to explore

> The web app is a self-hosted, single-user tutor: no accounts, no billing. You bring an API key for any OpenAI-compatible model; everything you create stays in your own database.

**要点**：305 star / MIT / Next.js + FastAPI / SQLite / 无登录（localhost）。
**最关键的一条设计**：不做"让 LLM 凭空生成知识树"，而是拿 **Wikipedia Vital Articles 的冻结快照**当共享树——"用现成的策展层级替代生成式层级"。
双形态：Claude Code skill（CLI）+ 自托管 Web。`PDF_READING_MODEL` 用视觉模型把 PDF 每页转可重排 Markdown。

---

## [04] MathMaster Edu / Math_Tutor_RAG — 视觉大模型 + RAG 的智能错题本

- URL: https://github.com/lii-lii321/Math_Tutor_RAG
- 类型: 一手（自述）｜ 可信度 3 ｜ access: full ｜ 日期: 2026-11-03
- 发现路径: `GitHub API search | spaced repetition llm in:name,description | zh`
- 利益标注: self-reported

> MathMaster Edu 是一个把「拍照录题 → AI 结构化解析 → 数学验证 → 向量检索 → 掌握度画像 → 间隔重复复习」串成完整闭环的智能错题本

> 技术上最有分量的三件事：混合检索管线（关键词 + 向量双路 → RRF 融合 → 可选重排）、SymPy 数学答案验证（verified/failed/uncertain 三态显式区分，不给 AI 错答案放行）、教学干预闭环（诊断 → 练习 → 独立作答 → 延迟复测，复测通过才计入掌握归档）

> 掌握度引擎（复习日志时间加权评估），每日计划自动组合「SM-2 到期优先 + 薄弱知识点加固」

> 知识图谱 标签共现力导向图，节点颜色=掌握度（薄弱红/不稳固琥珀/已掌握蓝），薄弱知识群一键直达错题本

**要点**：14 star / MIT / Streamlit + FastAPI / SQLite + ChromaDB / PWA / 464 个 pytest。
**「错题本」那一半的完整中文实现**。判分设计值得抄：**SymPy 三态 + 「不给 AI 错答案放行」**，比设计文档 §10.1 更保守也更可证伪。它的**延迟复测才归档**比设计文档「测验作答即掌握」多一道。

---

## [05] LOOM: Personalized Learning Informed by Daily LLM Conversations

- URL: https://arxiv.org/abs/2511.21037 （AAAI 2026 PerFM Workshop，录用）
- 类型: 学术 ｜ 可信度 5 ｜ access: full ｜ 日期: 2025-11-26
- 作者: Justin Cui, Kevin Pu, Tovi Grossman
- 发现路径: `arXiv API | abs:"learner" AND abs:"memory graph" AND abs:"concept" | en`
- 利益标注: —

> Prior work privileges either continuity (maintaining a plan across sessions) or initiative (reacting to the moment), not both, leaving learners to navigate the trade-off between recency and trajectory-immediate relevance versus cumulative, goal-aligned progress.

> We present LOOM, an agentic pipeline that infers evolving learner needs from recent LLM conversations and a dynamic learner memory graph, then assembles coherent learning materials personalized to the learner's current needs, priorities, and understanding.

> These materials link adjacent concepts and surface gaps as tightly scoped modules that cumulatively advance broader goals.

> In a formative study with ten participants, users reported that LOOM's generated lessons felt relevant to their recent activities and helped them recognize knowledge gaps, though they also highlighted needs for greater consistency and control.

**要点**：与本设计最接近的学术工作。**它把核心张力命名为 continuity vs initiative**——设计文档用「树一次性生成 + 卡从会话长出来」来解这个张力。10 人实测的负面结论很关键：**用户要更多"一致性"与"控制权"**。

---

## [06] Irec: Just-in-Time Insight Recall（情境触发的旧洞见召回）

- URL: https://arxiv.org/abs/2506.20156
- 类型: 学术 ｜ 可信度 5 ｜ access: full ｜ 日期: 2025-06-25
- 作者: Xuefei Hou, Xizhao Tan ｜ CC BY 4.0
- 发现路径: `arXiv API | abs:"spaced repetition" AND abs:"knowledge graph" | en`
- 利益标注: —

> Spaced Repetition Systems (SRS) use de-contextualized review, overlooking the role of context, while Personal Knowledge Management (PKM) tools require high manual maintenance.

> this paper introduces "Insight Recall," a novel paradigm that conceptualizes the context-triggered retrieval of personal past insights as a metacognitive scaffold to promote SRL. We formalize this paradigm using the Just-in-Time Adaptive Intervention (JITAI) framework

> At its core, Irec uses a dynamic knowledge graph of the user's learning history. When a user faces a new problem, a hybrid retrieval engine recalls relevant personal "insights." Subsequently, a large language model (LLM) performs a deep similarity assessment to filter and present the most relevant scaffold in a just-in-time manner.

> We also propose an optional "Guided Inquiry" module, where users can engage in a Socratic dialogue with an expert LLM, using the current problem and recalled insights as context.

**要点**：**「闸门」最精确的既有形式化** = JITAI 框架 + 两段式召回（混合检索粗召 → LLM 深度相似度精筛）。设计文档的「双命中、语义相似度不作主依据」是它的更粗版本。
**与设计文档的直接冲突**：Irec 召回后接**苏格拉底式对话**，设计文档是**递完卡 AI 闭嘴**。此分歧需由 ITS 提示系统实证裁决。
它对 SRS（去情境化）与 PKM（手工维护成本高）的批评，与设计文档的反目标几乎逐条对应。

---

## [07] ChatGPT-generated help produces learning gains equivalent to human tutor-authored help on mathematics skills（PLoS ONE 2024）

- URL: https://doi.org/10.1371/journal.pone.0304013
- 类型: 学术（随机对照试验）｜ 可信度 5 ｜ access: full ｜ 日期: 2024-05-24
- 作者: Zachary A. Pardos, Shreya Bhandari（UC Berkeley）｜ CC BY 4.0
- 发现路径: 从 [01] OATutor README 顺链 | en
- 利益标注: —

> In this paper, we conduct an efficacy evaluation of ChatGPT-generated help using a 3 x 4 study design (N = 274) to compare the learning gains of ChatGPT to human tutor-authored help across four mathematics problem subject areas.

> We find that only the ChatGPT condition produces statistically significant learning gains compared to a no-help control, with no statistically significant differences in gains or time-on-task observed between learners receiving ChatGPT vs human tutor help.

> Notably, ChatGPT-generated help failed quality checks on 32% of problems. This was, however, reducible to nearly 0% for algebra problems and 13% for statistics problems after applying self-consistency, a "hallucination" mitigation technique for Large Language Models.

> Authoring hints and transcribing one mathematics problem in simpler computer tutoring environments take between 11 and 25 minutes per problem.

**要点（对本设计最重要的四条）**：
1. **"AI 生成的提示够用"被随机对照试验证实**（N=274，四个数学科目，ChatGPT vs 人类导师 vs 无帮助）。设计文档 §8.3 的小样本直观结论与之同向，但这条有一手 RCT 背书。
2. **裸用会翻车：32% 的质量检查不合格**。这直接给"卡从会话里自动长出来"敲警钟。
3. **修法现成：自一致性（self-consistency）**——多次采样取众数，代数学科降到近 0%，统计学科降到 13%。**设计文档里没有这一条**，这是本次调研能直接补进 §8.3 的具体改进。
4. 人工写一道题的提示要 11–25 分钟，写满一本教材要一个全职员工一年 → 人工策展不可行，AI 生成是唯一路径，但必须带质量控制。
