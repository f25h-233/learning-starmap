# 交付状态

- 日期：2026-11-15
- 状态：**已交付（四路代理全部完成）**
- 档位：中档偏上，红队已按用户裁决裁撤，账本降级（未跑机器校验）

## 产物

| 文件 | 内容 | 状态 |
|---|---|---|
| `research-plan.md` | P0 立案：三问、假设 H1–H3、判断轴、分工 | 完成 |
| `report.md` | 正式报告，八章论证链 | 完成 |
| `选型清单.md` | 表：抄理念 / 误伤复检 / 整体舍弃 / 直接装 / 备选 / 子系统裁决 / 宿主结论 | 完成 |
| `设计文档复检.md` | 逐节判"该改 / 该换 / 别动"，5 处必须改 + 8 处可换 + 6 处别动 | 完成 |
| `sources.md` | 源档（7 个核心源，含逐字摘录） | 完成 |
| `sources.csv` | 源表 | 完成（7 行，最后一条未补） |
| `outline.md` | 章节 → 论点映射 | **已过时**，实际结构与它不同 |
| `notes/task-A.md` | 宿主能力矩阵 / 许可证原文 / 成品对标 | 完成（26.7 KB、30 个源；NotebookLM Mind Map 与 AnythingLLM 钩子未查到） |
| `notes/task-B.md` | 学习科学：提示系统 / 拦截时机 / 衰减 / CBR 与模式语言 | 完成（449 行、38 个源、43 条论点；**CDM 探询表未查到**） |
| `notes/task-C.md` | 知识结构：KST / 课程标准 / roadmap.sh / learn-anything / RAPTOR | 完成（约 25 KB、26 个源；Wikidata 覆盖、ALEKS 官方定义、中文平台大纲未查到） |
| `notes/task-D.md` | 工程零件 P1–P8 | 完成 |
| `notes/github-meta.tsv` | 40 个仓库的 star / license / 最后提交 | 完成（实测） |
| `notes/discovery-search.tsv` | 8 个 GitHub 搜索词的前 10 名 | 完成（实测） |

## 哪些结论是主会话自己核实的（不依赖未完成的代理）

- **Open WebUI 的四个钩子**（`inlet` / `request` / `stream` / `outlet` / `toggle` / `Pipe`）：官方文档原文
- **Open WebUI 与 LobeHub 的许可证条款**：LICENSE 原文逐条读
- **PyPI 依赖与许可证**：`requires_dist` 与 license 字段实测（含对 semantic-router、MinerU 两处误判的更正）
- **LOOM 与 Irec 两篇论文**：arXiv 摘要页全文
- **ChatGPT 生成提示的 RCT**：PLoS ONE 摘要与引言
- **概念先修关系抽取子领域**：arXiv 检索结果

## 未覆盖 / 已知缺口

1. **NotebookLM Mind Map 官方说明、AnythingLLM 钩子、LobeChat 钩子**未能核实（连接超时 / Cloudflare 拦截 / 文档站返回 `payment_required`）。
2. **Claude 的 Learning 功能**：本轮只确认了 OpenAI Study Mode（2025-07-29）与 Gemini Guided Learning（2025-08-06）两家官方明写"苏格拉底式提问 + 知识检查"，Claude 侧未获官方页面佐证。
3. **认知任务分析**：CBR 的 4R 与 Alexander 模式语言字段已由 task-B 补证；**Critical Decision Method 的完整探询问题清单未查到**（B 已明确标注），报告里"用它当抽卡提问模板"的建议因此是未落地的一步。
4. **Cherry Studio / Khoj 的 LICENSE 原文**未读，只有 GitHub API 字段。
5. **Sigma.js 手机帧率、Math-Verify 边界**均未实测。

## 若要继续

优先补两件，成本都不高：
- **task-C 的知识结构轴**（决定 §7 数据模型要不要动）
- **成品对标**（决定"这个赛道有没有人已经在做同一件事"的最后一问）
