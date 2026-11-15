# 任务 A：轴 1 —— 架构形态 + 成品对标

> 调研对象：本地学习工具 learning-starmap 能否寄生在现有开源聊天应用上。
> 抓取日期：2026-11-15（全部条目）。工具：`toolkit/fetch.py`（Cloudflare/JS 站用 `fetch_js.py`）。WebFetch / WebSearch / raw.githubusercontent.com 本机不可用，未使用。
> 标记：**【官方原文】**=抓到的官方文档/仓库文件原话；**【本地快照】**=主会话已落盘的 GitHub API 数据；**【未验证】**=有线索但本轮没拿到原文；**【未查到】**=本轮确实没找到。

---

## 一、六个宿主的宿主能力矩阵

| 宿主 | A. 用户消息发出前的拦截钩子 | B. 存储 / 消息唯一 ID / 深链 | C. 许可证 | D. 部署依赖 |
|---|---|---|---|---|
| **Open WebUI** | **Function → Filter**，四个方法：`inlet(body)`（**每用户轮一次，可改写 messages**）、`request(body)`（每次调模型前最后一道）、`stream(event)`、`outlet(body)`。`inlet` 抛异常**直接中止该轮**。另有 `Pipe`（注册成模型）、`Action`（消息按钮）、`Event`（系统事件，0.10.0 新增）。`inlet` 里可用 `__event_emitter__` 发 `embeds`（HTML 卡片，**落库**）、`chat:message`、`status`、`source`。[2][3][5] | SQLite `data/webui.db`。`chat` 表：`id` UUID 主键、`chat` JSON 历史、`current_message_id`、`share_id`。`chat_message` 表：`id` UUID 主键、`chat_id`、`parent_id`（分支）、`role`、`content`、`meta`。**消息有稳定 UUID**。分享深链 `/s/{share_id}`（官方）；私有会话 `/c/{chat_id}` **【未验证】**。[4] | Open WebUI License：BSD-3 三段 + **第 4 条品牌锁定**；≤50 终端用户豁免。GitHub 记 `NOASSERTION`。[1] | **Docker**（官方推荐，`ghcr.io/open-webui/open-webui`，有 `slim`/`cuda`/`ollama` tag）。无 Node 构建、无单文件发行版；非 Docker 只能源码开发模式。[6] |
| **LibreChat** | **Agent Plugins 的 command hooks**，`ai.librechat/hooks/hooks.json`。支持事件含 **`UserPromptSubmit`**、`SessionStart`、`RunStart`、`PreToolUse`、`PostToolUse`、`Stop`、`PreCompact` 等。**payload 是 Claude 兼容格式**；stdout 的 JSON 可返回决策/上下文，**exit code 2 = 阻断**；`UserPromptSubmit` 的纯文本输出会被当作附加上下文。默认关闭，需 `DEPLOYMENT_PLUGIN_HOOKS=true`。⚠️ 定位是 "agent 生命周期"，是否覆盖非 Agent 普通对话 **【未验证】**。[11][12] | **MongoDB**（`mongodb://` 连接串，需自建 Community Server）。深链 **`/c/<conversation-id>`**（官方明文），且 `/c/new?prompt=…&submit=true` **可预填并自动发送**。[13][14] | **MIT**（`Copyright (c) 2026 LibreChat`）。[8] | Docker Desktop + `docker compose up -d`，端口 3080；另有 npm 路径。必须自带 MongoDB。[15] |
| **LobeChat**（`lobehub/lobehub`） | 官方文档站**拒绝自动访问**（返回 `payment_required`），本轮**未查到**任何"发信前"钩子 API。README 层面的扩展只有 **MCP servers + Skills**，Agent = 系统角色/模型/skills/connectors/联网/记忆。[16][28] | 自托管栈 = **PostgreSQL** + Redis + RustFS + SearXNG（docker compose）；Vercel 部署也要 Postgres + S3。[16] 消息 ID / 深链 **【未验证】**。 | LobeHub Community License：**Apache-2.0 + 商用附加条款**。GitHub 记 `NOASSERTION`。[7] | **Docker Compose（推荐）**，一次起 5 个服务；或 Vercel。重。[16] |
| **Cherry Studio** | Skills + MCP servers；**未查到**"发信前"钩子。**架构上不是"本机服务端 + 浏览器访问"**：桌面端（Win/macOS/Linux）+ iOS/Android 手机 App，数据留本地、支持 WebDAV 备份。[17] | 本地存储（类型未披露，**SQLite 【未验证】**）。无服务端 DB、无 Web 深链概念。 | **AGPL-3.0**（LICENSE 661 行全文）。README 另称可购**商业豁免授权**。[10][17] | 桌面安装包 / 手机 App。**不需要 Docker，也没有服务端形态**。 |
| **Khoj** | 官方文档未记载任何"发信前"拦截 API；扩展面是斜杠命令（`/notes` `/research` `/diagram`…）与自定义 agent。[20][27] | **PostgreSQL**（docker-compose 内含 postgres；文档有 `dropdb khoj -U postgres`）。消息 ID / 深链 **【未验证】**。 | **AGPL-3.0**（GitHub 字段【本地快照】；LICENSE 原文本轮被 GitHub 限流，**【未验证】**）。[26] | **Docker Compose 或 pip** 两种；Django 服务端。[21] |
| **AnythingLLM** | README 只列 **No-code Agent builder / Custom AI Agents / Full Developer API / MCP**；**未查到**"发信前"钩子。docs 站被 Cloudflare 挡死（JS 挑战循环），本轮无法核实细节。[18][29] | 服务端为 NodeJS express；向量库 **LanceDB（默认）/ PGVector**。元数据库 **【未验证】**（推测 SQLite，未取证）。 | **MIT**（`Copyright (c) Mintplex Labs Inc.`）。[9] | **Docker** 或**桌面版**；多用户/嵌入 widget 仅 Docker 版。[18] |

### 表外结构性判断

1. **只有两家的钩子能做到"回答之前拦下来"**：Open WebUI 的 `Filter.inlet` 和 LibreChat 的 `UserPromptSubmit`。其余四家文档层面都只有"工具调用"（MCP/Skills），工具是**模型主动调用**，不是"用户发信时被动触发"，做不出"先递卡再回答"。[2][3][11][12]
2. **只有四家是"本机服务端 + 浏览器访问"的形态**：Open WebUI、LibreChat、Khoj、AnythingLLM。Cherry Studio 是客户端 App（手机装 App，不是手机开浏览器）；LobeChat 虽可 Web 访问但部署要 5 个服务。
3. **"跳到某会话第 N 轮"的可行性差异大**：Open WebUI 有 `chat_message.id` + `parent_id` 的分支树，能精确定位单条消息；LibreChat 有 `/c/<conversation-id>?prompt=…&submit=true` 这种**能把问题直接送进输入框并自动发送**的官方深链，但**消息级锚点【未验证】**。
4. **⚠️ 修正任务描述里的一条前提**：Open WebUI **当前官方文档里已经没有 "Pipelines" 了**——`docs.openwebui.com` 的 sitemap（35 KB，覆盖全站）里 `pipeline` 出现次数为 **0**，扩展面已收敛为 **Functions 四类（Pipe / Filter / Action / Event）+ Tools/MCP**。做方案时不要再把 Pipelines 当作可用层。[2][30]

---

## 二、许可证原文要点

### 2.1 Open WebUI —— `NOASSERTION` 的真实含义【官方原文】

来源：https://github.com/open-webui/open-webui/blob/main/LICENSE （抓取日 2026-11-15，51 行 / 2.75 KB）

**不是标准 BSD-3，是「BSD-3 三段 + 第 4 条品牌锁定」的自制许可证**，落款 `Copyright (c) 2023- Open WebUI Inc. [Created by Timothy Jaeryang Baek]`。前三条与 BSD-3-Clause 一致。

第 4 条原文（关键）：

> Notwithstanding any other provision of this License, and as a material condition of the rights granted herein, licensees are strictly prohibited from altering, removing, obscuring, or replacing any "Open WebUI" branding, including but not limited to the name, logo, or any visual, textual, or symbolic identifiers that distinguish the software and its interfaces, in any deployment or distribution, except in the following circumstances: (i) deployments or distributions where the total number of end users (defined as individual natural persons with direct access to the application) does not exceed fifty (50) within any rolling thirty (30) day period; (ii) the licensee has obtained specific prior written permission from the copyright holder; or (iii) where the licensee has obtained a duly executed enterprise license expressly permitting such modification.

**判定**：
- 改代码本身**不被禁止**（前三条是宽松 BSD 式授权，允许源码/二进制再分发）。
- 被禁止的是**去掉/遮挡/替换 "Open WebUI" 品牌标识**（名称、logo、界面上任何视觉/文字/符号标识）。
- **豁免线：任意滚动 30 天内终端用户 ≤ 50 人**。个人自用/家庭/小团队落在豁免内 → 做插件给自己用不受影响；分发"换皮社区版"会踩线。
- 另注：`Materials governed by prior licenses retain those original license terms, as specified in LICENSE_HISTORY.` —— 历史版本（0.x）是 BSD-3，旧代码可按旧条款用。
- 另有 CLA（贡献者协议），对使用者无影响，对"fork 后闭源商业化"有影响。

### 2.2 LobeChat (lobehub/lobehub) —— `NOASSERTION` 的真实含义【官方原文】

来源：https://github.com/lobehub/lobehub/blob/main/LICENSE （抓取日 2026-11-15，24 行 / 1.09 KB）

文件名 `LobeHub Community License`，落款 `Copyright (c) 2024/06/17 - current LobeHub LLC. All rights reserved.`

原文（全文仅 12 行）：

> From 1.0, LobeChat is licensed under the LobeHub Community License, based on Apache License 2.0 with the following additional conditions:
> 1. The commercial usage of LobeChat:
>    a. LobeChat may be utilized commercially, including as a frontend and backend service without modifying the source code.
>    b. a commercial license must be obtained from the producer if you want to develop and distribute a derivative work based on LobeChat. Please contact hello@lobehub.com by email to inquire about licensing matters.
> 2. As a contributor, you should agree that:
>    a. The producer can adjust the open-source agreement to be more strict or relaxed as deemed necessary.
>    b. Your contributed code may be used for commercial purposes, including but not limited to its cloud edition.
> Apart from the specific conditions mentioned above, all other rights and restrictions follow the Apache License 2.0.

**判定**：
- **原样商用（不改源码，作前后端服务用）→ 明确允许**（1.a）。
- **基于它开发并分发衍生作品 → 必须先拿商业许可**（1.b）。措辞宽（"develop and distribute"），fork 改着自己用有解释空间，对外发布则踩线。
- 2.a 允许厂商**单方面收紧/放宽协议** → 长期依赖它是法律不确定性，不是禁止。
- 其余按 Apache-2.0（含专利授权）。

### 2.3 Cherry Studio —— AGPL-3.0【官方原文】

来源：https://github.com/CherryHQ/cherry-studio/blob/main/LICENSE （抓取日 2026-11-15，661 行 / 33.7 KB）
全文为标准 **GNU AFFERO GENERAL PUBLIC LICENSE Version 3, 19 November 2007**，无附加条款。
README 另写明：`Edition for commercial purposes is permitted, subject to full compliance with the terms and conditions of the AGPL-3.0`，且**可另购商业授权以豁免 AGPL-3.0**。[17]

### 2.4 AnythingLLM —— MIT【官方原文】

来源：https://github.com/Mintplex-Labs/anything-llm/blob/master/LICENSE （抓取日 2026-11-15）
标准 MIT 全文，`Copyright (c) Mintplex Labs Inc.`。无附加条款。

### 2.5 LibreChat —— MIT【官方原文】

来源：https://github.com/LibreChat-AI/LibreChat/blob/main/LICENSE （抓取日 2026-11-15）
标准 MIT 全文，`Copyright (c) 2026 LibreChat`。无附加条款。
注意：仓库现已由 `danny-avila/LibreChat` 重定向到 `LibreChat-AI/LibreChat`，版权行已改为组织名。

### 2.6 Khoj —— AGPL-3.0（原文未取证）

GitHub API 字段 `AGPL-3.0`【本地快照 notes/github-meta.tsv，主会话 2026-11-14 抓取】。LICENSE 原文本轮两次被 GitHub abuse 限流，**【未验证】**。

> AGPL-3.0 一般后果（法律常识，非抓取结论）：把修改版作为网络服务提供给他人，须以 AGPL 提供对应源码。个人本机自用不触发分发义务。

**四家许可证横向结论**：MIT 两家（LibreChat、AnythingLLM）**没有任何改造限制**；AGPL 两家（Cherry、Khoj）**自用随便改、对外提供网络服务要开源源码**；两个 NOASSERTION 都**允许改，限制在"品牌"与"衍生分发"**——对"本机自用插件"这个目标场景，四类许可证**全部放行**。

---

## 三、成品对标

| 产品 | 上线时间 | "不直接给答案"的机制（官方原话要点） | 有没有"先提问再回答" |
|---|---|---|---|
| **ChatGPT Study Mode** | 2025-07-29【官方原文】 | "通过**逐步指导而非快速回答**"；"**苏格拉底式提问、提示和自我反思提示**，引导理解，促进主动学习，而非直接提供答案"；"**知识检查**：测验和开放式问题，结合个性化反馈以跟踪学习进展"；培养"**元认知和自我反思能力**"；"根据他们的**学习目标和技能水平**调整回答内容"。[22] | **有**，且是主机制 |
| **Gemini Guided Learning** | 2025-08-06【官方原文】 | "通过**探究性、开放式问题**激发讨论"；"**逐步拆解**问题并调整解释"；"提供**图像、图表、视频和互动测验**……聚焦过程而非答案"；底座是 **LearnLM**（为学习微调的模型族），与教育者/教学专家共建；给教师一个可发到 Google Classroom 的**专属链接**。[23] | **有** |
| **Claude 的 Learning / Learning styles** | — | **【未查到】** Claude 帮助中心没有名为 "Learning / Learning styles" 的现行条目：以 `learning styles`、`styles` 搜索均无此文；个人化功能官方只列 Instructions / Project instructions / Skills 三项。[25] 现行最接近的是 **Claude Code 的 `Learning` output style**：`In the Learning style, Claude adds the same Insight blocks as the Explanatory style`，且"**Claude 解释自己的选择，并留一小段代码让你自己写**"；内建名大小写敏感：`Proactive, Concise, Explanatory, Learning`。[24] | **部分**（只在 Claude Code，且是"留白让你写"，不是"先提问"） |
| **NotebookLM Mind Map** | — | **【未查到】**。本轮抓了 NotebookLM 产品页、学生功能页、新功能页、Gemini Notebook 合并页、以及 blog.google 全站 sitemap（1.3 MB，含全部 notebooklm 文章 URL），**没有任何一篇讲 Mind Map**；`support.google.com/notebooklm` 三种取法全部失败（直连 0 字节 / Playwright 60 秒超时并报 `ERR_CONNECTION_TIMED_OUT`）。**结论：mind map 的官方说明本轮没拿到，不写。** | 未知 |

**对标结论**：三家里两家（OpenAI、Google）都把"**先提问、后回答**"当作产品级卖点写进官方文案，而且都配了"**知识检查/测验**"闭环；Anthropic 的"学习"落点在**代码场景的留白**，不是对话式提问。四家**没有一家**做 learning-starmap 的第三件事——**"你这题以前栽过，这是旧会话那一轮的跳转"**：它们的记忆都在模型侧（个性化/记忆），没有"把旧会话当作可跳转证据递到面前"的机制。

---

## 四、给主会话的候选论点

### Q3 可行性排序（先说结论）

1. **Open WebUI — 最可行**。`Filter.inlet` 是唯一一个"每用户轮恰好一次 + 可改写 messages + 可中止该轮 + 可用 `embeds` 往消息里塞持久化 HTML 卡片"的官方钩子；SQLite + `chat_message` 的 UUID/`parent_id` 支持"跳到某轮"；许可证对自用无碍。**卡点**：只能拿 Docker 跑（无单文件版），改品牌受第 4 条限制。
2. **LibreChat — 次可行，且"深链"最强**。`UserPromptSubmit` 钩子是 Claude 兼容格式，等于把 Claude Code 的 hook 生态直接搬过来；`/c/new?prompt=…&submit=true` 是官方支持的"把问题塞进去并自动发"。**卡点**：①钩子挂在 **Agent** 生命周期上，普通对话是否触发【未验证】；②必须额外跑 MongoDB；③消息级深链【未验证】。
3. **AnythingLLM — 许可证最好（MIT），机制最不明**。Node 服务端 + Docker/Desktop 双形态，MIT 可任意改。**卡点**：官方 docs 被 Cloudflare 挡死，本轮**没能核实有没有发信前钩子**——这是"要投人力去验"的最大未知项。
4. **Khoj — 不建议**。AGPL + Django + Postgres，扩展面是斜杠命令而非中间件，等于要在别人身体里装一套新器官。
5. **LobeChat — 不建议**。许可证 1.b 明确"开发并分发衍生作品要商业许可"；部署要 5 个服务；文档站还拒绝自动访问（`payment_required`）。
6. **Cherry Studio — 形态就不对**。它是桌面 + 手机 App，不是"本机服务端 + 手机浏览器"，你要的"手机浏览器访问"它天生不提供。

### 若都不寄生，最值得抄的"壳"

| 想抄的东西 | 建议来源 | 理由 |
|---|---|---|
| **流式聊天前端** | Open WebUI（Svelte）或 LibreChat（React） | 两者的流式渲染、消息树/分支、markdown+代码块都已成熟；Open WebUI 还有 `embeds` 这种"往消息里塞任意 HTML"的现成渲染位 |
| **多模型 BYOK 抽象** | LibreChat 的 `librechat.yaml`（20+ 家 ai_endpoints 的官方配置样例） | 官方文档已把每家参数列成标准 schema，抄配置结构比抄代码快 |
| **移动端适配** | Open WebUI / LibreChat 的响应式 Web | 两者都是"手机浏览器直接开"，符合产品形态；Cherry 的移动端是原生 App，抄不来 |
| **PDF 上传/解析** | Open WebUI 的 RAG 管线（含 docling / Mistral OCR 抽取器） | 官方文档已有 docling、Mistral OCR 两条抽取路径的独立页面 |
| **"问题预填 + 自动发送"深链** | LibreChat `/c/new?prompt=…&submit=true` | 唯一一家把这个能力写成官方文档的 |

### 可判定论点（每条一句话）

1. Open WebUI 的发信前拦截钩子叫 **Filter 的 `inlet()`**，语义是"每用户轮一次、可改写 messages"。[源: https://docs.openwebui.com/features/extensibility/plugin/functions]
2. Open WebUI 除 `inlet` 外还有 **`request()`**——每次调模型前最后一道、每个 tool loop 都跑，且官方要求**必须写成幂等**。[源: https://docs.openwebui.com/features/extensibility/plugin/functions/filter]
3. Open WebUI 的 `inlet` **抛异常会直接中止该轮**，这是"拦下来"的硬手段。[源: https://docs.openwebui.com/features/extensibility/plugin/functions/filter]
4. Open WebUI 可发 **`embeds` 事件**把任意 HTML 塞进消息且**持久化到数据库**，是"招式卡"最省事的渲染位。[源: https://docs.openwebui.com/features/extensibility/plugin/development/events]
5. Open WebUI 的 `self.toggle = True` 让过滤器变成**用户在 `+` 菜单里可开关**的单会话选项——天然适配"只在需要时递卡"。[源: https://docs.openwebui.com/features/extensibility/plugin/functions/filter]
6. Open WebUI 数据在 **`data/webui.db`（SQLite）**，`chat_message.id` 是 UUID 主键、带 `parent_id` 分支树。[源: https://docs.openwebui.com/reference/database-schema]
7. Open WebUI 的 **`message` 表不是聊天消息**——它存的是 channel/thread 消息；聊天轮次在 `chat_message`。[源: https://docs.openwebui.com/reference/database-schema]
8. Open WebUI 分享深链是 **`/s/{share_id}`**；私有会话 `/c/{chat_id}` 形态**官方文档未确认**。[源: https://docs.openwebui.com/reference/database-schema]
9. Open WebUI 官方部署**只有 Docker**（ghcr 镜像，含 slim/cuda/ollama 变体），非 Docker 只能走源码开发模式。[源: https://docs.openwebui.com/getting-started/quick-start/]
10. Open WebUI 许可证第 4 条**禁止改/去/遮 "Open WebUI" 品牌**，豁免线是**任意滚动 30 天内 ≤50 名终端用户**。[源: https://github.com/open-webui/open-webui/blob/main/LICENSE]
11. LibreChat 支持 **`UserPromptSubmit`** 钩子，且 **payload 是 Claude 兼容事件格式**，exit code 2 = 阻断。[源: https://www.librechat.ai/docs/configuration/agent_plugins]
12. LibreChat 的钩子**默认关闭**，要显式设 `DEPLOYMENT_PLUGIN_HOOKS=true`；且文档把它定位在 **Agent 生命周期边界**。[源: https://www.librechat.ai/docs/configuration/agent_plugins]
13. LibreChat 支持的事件全集含 `RunStart / SessionStart / UserPromptSubmit / PreToolUse / PostToolUse / PostToolUseFailure / PostToolBatch / SubagentStart / Stop / StopFailure / PreCompact / PostCompact`，本轮**只支持 command 型 handler**。[源: https://www.librechat.ai/docs/configuration/agent_plugins]
14. LibreChat 深链是官方明文 **`/c/<conversation-id>`**，新会话可用 **`/c/new?prompt=…&submit=true` 预填并自动发送**。[源: https://www.librechat.ai/docs/features/url_query]
15. LibreChat **必须 MongoDB**（`mongodb://` 连接串），部署走 `docker compose up -d`、端口 3080。[源: https://www.librechat.ai/docs/configuration/mongodb/mongodb_community]
16. LobeChat 许可证 1.b：**基于它开发并分发衍生作品必须先取得商业许可**；原样商用则明确允许。[源: https://github.com/lobehub/lobehub/blob/main/LICENSE]
17. LobeChat 自托管一套是 **PostgreSQL + Redis + RustFS + SearXNG + agent gateway** 五个服务。[源: https://github.com/lobehub/lobehub/blob/main/README.md]
18. LobeHub 文档站对自动访问返回 **`{"error":"payment_required"}`**，本轮因此**无法核实其钩子 API**。[源: https://lobehub.com/docs]
19. Cherry Studio 是**桌面三平台 + iOS/Android App**，数据留本地并可 WebDAV 备份，**不是服务端+浏览器**形态。[源: https://github.com/CherryHQ/cherry-studio/blob/main/README.md]
20. Cherry Studio 是 **AGPL-3.0 全文**（661 行），README 另称可购商业豁免授权。[源: https://github.com/CherryHQ/cherry-studio/blob/main/LICENSE]
21. Khoj 自托管吃 **PostgreSQL**，安装是 **Docker Compose 或 pip** 两条路。[源: https://docs.khoj.dev/get-started/setup]
22. Khoj 的对话扩展面是**斜杠命令**（`/notes` `/general` `/online` `/research` `/diagram` `/code`），不是中间件钩子。[源: https://docs.khoj.dev/features/chat]
23. AnythingLLM 是 **MIT**，服务端为 NodeJS express，向量库默认 **LanceDB**、可选 PGVector。[源: https://github.com/Mintplex-Labs/anything-llm/blob/master/README.md]
24. AnythingLLM 官方 docs 站有 Cloudflare 挑战，`fetch.py` 与 `fetch_js.py` 均未拿到正文 —— 其"发信前钩子"**本轮未核实**。[源: https://docs.anythingllm.com/]
25. ChatGPT Study Mode 官方自述机制是"**苏格拉底式提问、提示和自我反思提示**"+"**知识检查（测验+开放式问题+个性化反馈）**"，上线日 **2025-07-29**。[源: https://openai.com/index/chatgpt-study-mode/]
26. Gemini Guided Learning 官方自述是"**探究性、开放式问题** + 逐步拆解 + 图像/视频/互动测验"，底座 **LearnLM**，上线日 **2025-08-06**。[源: https://blog.google/products-and-platforms/products/education/guided-learning/]
27. Claude 帮助中心**查无 "Learning styles" 条目**；现行个人化只有 Instructions / Project instructions / Skills。[源: https://support.claude.com/en/articles/10185728-understanding-claude-s-personalization-features]
28. Claude Code 有内建 **`Learning` output style**（内建名大小写敏感：`Proactive, Concise, Explanatory, Learning`），行为是"解释自己的选择 + 留一小段代码让你自己写"。[源: https://docs.claude.com/en/docs/claude-code/output-styles]
29. NotebookLM **Mind Map 的官方说明本轮未查到**（blog.google 全站 sitemap 无对应文章，`support.google.com` 连接超时）。**不许据此写任何机制描述。**
30. Open WebUI 官方文档全站 sitemap 中 **`pipeline` 出现 0 次** —— 老 "Pipelines" 层已不在现行文档里。[源: https://docs.openwebui.com/sitemap.xml]
31. 四家里没有一家提供"**旧会话第 N 轮的精确跳转**"——这正好是 learning-starmap 的差异位，而不是要抄的能力。

---

## 五、信源清单

| # | URL | 类型 | 抓取日 |
|---|---|---|---|
| 1 | https://github.com/open-webui/open-webui/blob/main/LICENSE | 官方原文 | 2026-11-15 |
| 2 | https://docs.openwebui.com/features/extensibility/plugin/functions | 官方原文 | 2026-11-15 |
| 3 | https://docs.openwebui.com/features/extensibility/plugin/functions/filter | 官方原文 | 2026-11-15 |
| 4 | https://docs.openwebui.com/reference/database-schema | 官方原文（社区贡献章节） | 2026-11-15 |
| 5 | https://docs.openwebui.com/features/extensibility/plugin/development/events | 官方原文 | 2026-11-15 |
| 6 | https://docs.openwebui.com/getting-started/quick-start/ | 官方原文 | 2026-11-15 |
| 7 | https://github.com/lobehub/lobehub/blob/main/LICENSE | 官方原文 | 2026-11-15 |
| 8 | https://github.com/LibreChat-AI/LibreChat/blob/main/LICENSE | 官方原文 | 2026-11-15 |
| 9 | https://github.com/Mintplex-Labs/anything-llm/blob/master/LICENSE | 官方原文 | 2026-11-15 |
| 10 | https://github.com/CherryHQ/cherry-studio/blob/main/LICENSE | 官方原文 | 2026-11-15 |
| 11 | https://www.librechat.ai/docs/features/agent_plugins | 官方原文 | 2026-11-15 |
| 12 | https://www.librechat.ai/docs/configuration/agent_plugins | 官方原文 | 2026-11-15 |
| 13 | https://www.librechat.ai/docs/features/url_query | 官方原文 | 2026-11-15 |
| 14 | https://www.librechat.ai/docs/configuration/mongodb/mongodb_community | 官方原文 | 2026-11-15 |
| 15 | https://www.librechat.ai/docs/quick_start/local_setup | 官方原文 | 2026-11-15 |
| 16 | https://github.com/lobehub/lobehub/blob/main/README.md | 官方原文 | 2026-11-15 |
| 17 | https://github.com/CherryHQ/cherry-studio/blob/main/README.md | 官方原文 | 2026-11-15 |
| 18 | https://github.com/Mintplex-Labs/anything-llm/blob/master/README.md | 官方原文 | 2026-11-15 |
| 19 | https://github.com/khoj-ai/khoj/blob/master/README.md | 官方原文 | 2026-11-15 |
| 20 | https://docs.khoj.dev/features/chat | 官方原文 | 2026-11-15 |
| 21 | https://docs.khoj.dev/get-started/setup | 官方原文 | 2026-11-15 |
| 22 | https://openai.com/index/chatgpt-study-mode/ | 官方原文（Playwright 取，自动本地化为中文） | 2026-11-15 |
| 23 | https://blog.google/products-and-platforms/products/education/guided-learning/ | 官方原文 | 2026-11-15 |
| 24 | https://docs.claude.com/en/docs/claude-code/output-styles | 官方原文 | 2026-11-15 |
| 25 | https://support.claude.com/en/articles/10185728-understanding-claude-s-personalization-features | 官方原文 | 2026-11-15 |
| 26 | notes/github-meta.tsv（主会话 2026-11-14 GitHub API 快照） | 本地快照 | 2026-11-14 |
| 27 | https://docs.khoj.dev/sitemap.xml | 官方原文（用于证明"没有开发者钩子章节"） | 2026-11-15 |
| 28 | https://lobehub.com/docs | **抓取失败**：`{"error":"payment_required"}` | 2026-11-15 |
| 29 | https://docs.anythingllm.com/ | **抓取失败**：Cloudflare 挑战未通过（fetch.py 与 fetch_js.py 均失败） | 2026-11-15 |
| 30 | https://docs.openwebui.com/sitemap.xml / https://blog.google/en-us/sitemap.xml | 官方 sitemap（用于"某关键词 0 命中"的存在性证明） | 2026-11-15 |
