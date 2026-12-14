# 开发与设计笔记

本文档记录 `learning-starmap` 的多模态材料处理、抽卡规则、手动划重点、引导模式协议、闸门机制及已知限制。

## 材料：文本与图片等价输入

材料支持有文字层的文档（PDF / Markdown / txt）与纯扫描件图片（状态记为 `scanned`），不做 OCR 中转，直接将页图作为原生多模态 `content part` 发给模型：

- `app/services/materials.py:material_parts()` 将材料转为 OpenAI 兼容的内容块序列。
- `services/tree.py` 将内容块与提示词拼入同一条消息建树。
- 空白页过滤：送页图前先计算墨迹占比（灰度 < 128 的像素比例），低于 `0.1%` 直接跳过；模型输出里的 `source_page` 只接受实际送过的页码。
- 树的粒度控制：当文本材料能统计出大纲条目行时，叶子总数不超过条目数；超出时在生成后压平，被压掉的标题收进上级节点别名（可在节点页通过「加子节点」手动补充）。

以扫描件教材按页码范围建树的接口示例：

```bash
curl -X POST http://127.0.0.1:8765/api/tree/build \
  -H "Content-Type: application/json" \
  -d '{"subject_id": 1, "material_ids": [1], "pages": "12-16"}'
```

## 抽卡密度与质量控制

### 1. 档位（`app_config.card_tier`）

| 档位 | 每轮上限 | 接收信号 |
|---|---|---|
| 低 | 1 张 | `error_corrected`（原做法被推翻）、`stuck_then_solved`（卡住后打通），且 `value >= 0.6` |
| 中（默认） | 2 张 | 增加 `self_derived`（自主推导）、`transferable`（可迁移） |
| 高 | 3 张 | 全部接收，适合基础较薄的新学科阶段 |

提示词只认上述四种证据信号，其余标为 `context_only`，低档直接忽略。每张卡的 `signal`、`value_score`、`value_reason` 均落库。

### 2. 去重

- 提示词中附带已有卡列表（`#id [短句柄] 完整 claim | 信号 | 来源`），让模型避开重复表述。
- 代码侧加一层字符串相似度兜底（标题阈值 `0.6` / 触发条件阈值 `0.72`）。

### 3. 元知识三道门（`app/prompts/card_extract.md`）

1. **换题测试**：换成同类另一道题是否仍成立？仅对当前题成立则不抽。
2. **操作测试**：能否写成「看到 X，就做 Y」？纯事实陈述不抽。
3. **粒度测试**：是否为另一张卡的子步骤？是则合并进同卡的 `layer`（上/中/下），不拆成碎片。

### 4. 标题规范与存量体检

- `title` 为完整 claim（条件 + 动作，15–40 字）；`short_title` 为列表扫描句柄（4–12 字，具体动作 + 可识别对象）。
- `cards.clean_short_title` 会确定性拒绝抽象动词（如分拣、处理、分析、理解、掌握、注意、技巧、方法等）、以「的/地/得/之」结尾的半截话、超过 16 字的整句，将其退回 `NULL` 并回退显示完整 `title`。
- 存量卡检查脚本：`python scripts/audit_card_quality.py`（默认 dry-run，加 `--apply` 清空不合格句柄）。

### 5. 自己悟的卡（`self`）

- 当学生明确表达「我自己发现 / 我注意到 / 我自己推出来」时，强制成卡：`source_kind='self'`、`signal='self_derived'`，原话逐字写入 `source_quote`。
- 核心想法首次由学生提出（即便后续由模型润色）也归属 `self`。
- 若常规抽卡未产出 `self` 卡，会使用 `app/prompts/self_discovery.md` 单独追问一次（记入 `self_rescued`）。
- `self` 卡不参与去重，UI 统一使用金色左边线与「我悟的」角标。

### 6. 收纳与归档周期

- 新抽出的卡默认自动进入卡库并立即可检索，24 小时内可在聊天右栏「刚收下」撤回。
- 归档后的卡仍可检索，可在「已归档」列表恢复。
- 卡库默认展示主题视图（4–5 个主题，来自「收个尾」的本场收据），可切换「全部卡」。
- 创建超过 14 天未处理的草稿在启动时自动归档；超过 30 天未打开且无复习记录的卡归入「看看睡着的」。

## 手动划重点

点击输入框左侧小笔图标可开启荧光笔选区（滚轮调节笔宽：细笔按字选，粗笔吸附整行）：

- 划出第一段后展开工具条，支持橡皮擦除、撤回、补充说明与提交。
- 基于浏览器原生选区（`caretRangeFromPoint`）获取精确字符，KaTeX 公式通过 TeX annotation 还原为 `$...$`。
- 选区内的 `<img>` 会一并收集 `src` 提交，服务端从 `/media/<name>` 读取后作为原生多模态输入送给抽卡模型（属于「只送摘要文本」规则的既定例外，因此抽卡模型需支持多模态）。
- 手动通道不做「值不值钱」过滤，仅保留去重与每轮上限。

## 引导模式（M1.6）

聊天支持 `答疑`（`qa`）与 `专家`（`tutor`，默认）两档，通过输入框上方开关或 `POST /api/config/chat_mode {"mode": "qa" | "tutor"}` 粘性切换（`GET /api/config/chat_mode` 查询；旧接口 `GET/POST /api/config/tutor` 保留为兼容别名）：

- **答疑档**：使用 `app/prompts/chat_qa.md`，不注入状态块、不记失败、不被闸门拦截，仅写入 `gate_log(reason='qa_mode')`。切换回专家档后从原步骤继续。
- **专家档**：一次只给一步，等待反馈后再核查。

### 回复格式与 `@@TUTOR` 协议

推进步骤时固定输出六段（字段间不留空行）：

```
【当前板块】判型
【本步目标】先判型再动手
【请执行】1. 把 x=0 代进去看看
【预期结果】得到 0/0
【请反馈】文字
【合格标准】你能说出为什么不能直接代
```

核查时输出四段：`【核查结果】`（通过 / 不通过 / 无法判断）、`【原因】`、`【建议】`、`【下一步】`。

状态机不依赖 function calling，由模型在正文末尾附加一行标记（如 `@@TUTOR action=plan step=1`、`action=verify verdict=通过 evidence=user`、`action=advance`、`action=skip reason=…`、`action=back step=1`、`action=pause`、`action=resume`、`action=research query=…`）。服务端解析该行驱动状态机（`INIT → DIAGNOSE → PLAN → WAIT_FEEDBACK → VERIFY → NEXT_STEP → COMPLETE`，另有 `DEGRADED` / `PAUSED`），并在落库前剥离标记行。

- 状态块拼接在 `user` 正文最前而不放入 `system`，避免每轮变化破坏前缀缓存。
- 已知设计限制：
  1. SSE 逐字转发期间，用户可能会短暂看到 `@@TUTOR` 标记行闪过（落库前已剥离）。
  2. 状态块位于 `user` 正文最前，若用户追问「你上面写的是什么」，模型可能复述状态块内容。

## 闸门机制（M2）

当用户提问命中知识树中已有强信号卡的节点时，服务端先拦截并提示回忆，暂不直接输出讲解。

### 四层串联判据

1. 当前输入为问句
2. 提问词命中节点标题达到覆盖率阈值
3. 目标节点存在强信号卡（`error_corrected` / `stuck_then_solved`，且为 `primary` + `borrowed`）
4. 命中词中至少包含一个高信息量词（IDF ≥ 门槛，过滤「函数」等全学科泛词）

三态响应（提示文案、卡片正文、跳转链接）全部由 `app/services/gate.py` 的 `render()` / `render_card()` 直接生成，拦截路径不调用模型。点「直接看卡」将卡片落为一条 `assistant` 消息；点「我想出来了」仅记录行为，暂不评分。

### `gate_log` 诊断与档位

每轮对话都会在 `gate_log` 写入一条记录，`reason` 为封闭枚举：`no_question`、`no_node_hit`、`low_information`、`low_cover`、`ambiguous`、`node_no_strong_card`、`no_nodes`、`no_session`、`cooldown`、`has_image`、`blocked`。调参时 `low_information` 对应 IDF 门槛，`low_cover` 对应节点覆盖率。

配置接口：`GET/POST /api/config/gate`，支持 `loose`（`0.40` / IDF `1.5`）、`medium`（`0.50` / `2.0`，默认）、`tight`（`0.65` / `2.5`）。无效档位名会在 `invalid_keys` 中返回，不静默回落。

### 已知设计限制

- 召回率受限于卡库中强信号卡的密度（宁可漏拦）。
- 节点数少于约 20 的新学科，因 `idf(df=1) = ln((N+1)/1.5)` 在 `N=10` 时仅 `1.99 < 2.0`，闸门不会触发且不报错。
- 带图提问一律放行（`reason='has_image'`），`decide()` 仅检查文本。
- `gate_attempt` 在 M2 只写不读，不改变记忆强度与卡片亮度，也不写入 `grade=0`。
- M2 以工程端到端测试（`tests/m2g_08_e2e.py`）收口。

## 界面与交互细节

- **流式输出与思维链**：`POST /api/chat/{id}/stream` 走 SSE；`reasoning_content` 默认折叠在「已思考（用时 N 秒）」中并写入 `message.meta_json`。
- **图片预上传**：选中或粘贴图片后立即上传并显示进度，上传期间发送按钮置灰；图片保存在 `data/images/`，通过 `/media/<name>` 访问。
- **公式渲染**：使用本地 KaTeX（`static/vendor/katex/`），支持 `$...$`、`$$...$$`、`\(...\)`、`\[...\]`。
- **后台抽卡**：回答生成后前端轮询 `/api/sessions/{id}/cards` 增量渲染新卡。
- **短词检索兜底**：FTS5 trigram 对 3 字以下中文词不建索引，「极限」「导数」「积分」等短词自动走 `LIKE` 查询。
