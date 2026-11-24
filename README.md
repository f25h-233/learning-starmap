# 学习星图 learning-starmap

本机运行的学习工具：**宏观知识树一次性生成，元知识卡只从真实学习过程里长出来。**

## 现在能干什么

第一版的验收标准是一条**垂直切片**，已经跑通（mock 测试 + 真模型端到端）：

> 上传一段材料 → 出知识树 → 聊一轮 → 从对话里抽出一张卡 → 这张卡挂到树上某个节点、并且看得见

```
材料（大纲/PDF/文本）  →  知识树（章 / 节 / 知识点，slug 稳定）
                              ↕
     聊天（BYOK）  →  每轮结束 AI 判断值不值得记  →  抽成卡  →  自动收下（24 小时内可撤回）
```

还没做（按设计文档 §14 划在第一版之外）：闸门、测验与判分、衰减、导出三态、旧会话批量导入。
schema 已经给它们留好位置，不用改表。

## 怎么跑

```bash
cd D:\github\free_workspace\learning-starmap
.venv\Scripts\python.exe run.py
```

浏览器打开 <http://127.0.0.1:8765>。

### 一键启动（Windows）

双击仓库根目录的 `start.bat`，或命令行运行：

```bat
start.bat
```

它会先检查 8765 端口：

- 如果占用者是本项目的 `run.py` / `app.main`，按 PID 杀掉再启动；
- 如果端口被别的程序占着，**拒绝杀**并提示你手动处理；
- 健康检查通过后自动打开浏览器。

只想看它会做什么、不真杀不真起：`start.bat --dry-run`；不想自动开浏览器：`start.bat --no-browser`。

### 手机 / Tailscale（tailnet 内，不暴露公网）

服务只监听 `127.0.0.1`。443 根路径留给 vigil（`127.0.0.1:8787`），学习星图单独占 8443：

```bash
tailscale serve --bg 8787                  # vigil（已配可跳过）
tailscale serve --bg --https=8443 8765     # 学习星图
tailscale serve status
```

星图地址：<https://f15h.tail324373.ts.net:8443/>。手机装 Tailscale、登录同一账号后直接打开；
**不要用 `tailscale funnel`**（那会把服务暴露到公网）。手机端输入条上的 ＋ 会调用系统相册/拍照选择器，
图片先在浏览器里缩到长边 2048px（小图/截图不重编码）再上传；本场线索在手机上是右侧抽屉（聊天头卡片图标，带点状角标），也可以到「卡库 → 新卡」。
手机端是 app 逻辑：聊天页只有一条顶栏（☰ / 会话名 / 本场线索 / ＋），品牌和学科不占界面（学科进抽屉）；
输入区是一行浮起工具条（笔 / 输入 / ＋ / ↑），能用图标就不用文字；荧光笔工具条只在点笔图标后出现。

### 添加到桌面（手机当 app 用）

用 Tailscale 的 https 地址打开后，可以把它装到手机桌面，从图标打开就是全屏应用（没有地址栏）：

- **Android / Chrome / 华为浏览器**：浏览器菜单里找「添加到主屏幕」或「安装应用」。聊天页点左上 ☰ 打开抽屉，底部有一个「添加到桌面」按钮；其他页（树/卡库/材料/搜索）右上角也有一个。
- **iPhone / Safari**：点底部「分享」按钮 → 往下翻 → 「添加到主屏幕」。

前提是走 https（Tailscale 那条链就是）。用局域网 http 打开时 Chrome 会拒绝安装，按钮点了会给出提示。
图标在 `static/icons/`，改图形后跑 `scripts/make_pwa_icons.py` 重新生成。

第一次跑会自动建库、建两个学科（高等数学 / Python）。数据都在 `data/`：

```
data/
  starmap.db          一个 SQLite 文件，备份就是复制它
  materials/          上传的原始文件 + 解析出的纯文本
  images/             聊天里的图片
```

## 配置

密钥和模型都在 `config.local.toml`（已 gitignore）。三个概念：

```toml
[providers.commandcode]        # 一样 API：OpenAI 兼容的 base_url + key
kind = "openai"
base_url = "https://api.commandcode.ai/provider/v1"
api_key = "user_..."           # 也可用 api_key_env / api_key_file
# proxy = "http://127.0.0.1:7892"   # 需要本地代理时填；直连留空

[task_models]                  # 任务 → 模型；数组 = 主 + 备，按序退
chat    = ["commandcode:deepseek/deepseek-v4.1-flash", "commandcode:deepseek/deepseek-v4.1-flash-fast"]
tree    = ["commandcode:deepseek/deepseek-v4.1-flash"]
extract = ["commandcode:deepseek/deepseek-v4.1-flash"]
```

**没有 `vision` 这一档**：2026 年的主流模型本来就是原生多模态，图片和文本是同一种输入，
直接放进 `messages` 的 content 里即可，不需要再挑一个「视觉模型」。

要换厂商就加一个 `[providers.xxx]`，再把 `[task_models]` 指过去。**代码里没有任何模型字面量**，
也没有写死某家协议——只要它是 OpenAI 兼容的 `/chat/completions` 就能用。

## 嵌入（可选；装好后检索升级为双路）

本机装 [Ollama](https://ollama.com/) 后拉模型（命令行执行）：

    ollama pull qwen3-embedding:0.6b

`/api/health` 的 `embed.available` 变 true，检索自动从「只有关键词」升级为
「关键词 + 向量」双路 RRF（`sqlite-vec` + `fts5(trigram)`，同一个 `.db`）。
装不上也不影响使用：整条向量路自动退化，只走关键词，不报错。

装好后在「材料」页点一次「重建嵌入索引」（或 `POST /api/embed/reindex`），
进度在同一个地方轮询显示。之后新消息、新确认的卡、新建的树会自动增量索引。

**换嵌入模型必须重建全部向量**：向量表和模型名 + 维度绑死，混用两个模型的向量不会报错，
只会让相似度静默变成垃圾。

## 材料：文本和图片是等价的输入

材料不一定是文本。原生多模态模型对文字和图片一视同仁，所以这里**不做 OCR 中转**：

- 有文字层（PDF / Markdown / txt）→ 文本作为 content part 发过去；
- 扫描件（只有图）→ 状态记 `scanned`，**直接把页图作为 content part 发过去**。

两者走的是**同一个模型、同一个接口**。

`app/services/materials.py:material_parts()` 干的就这一件事：一份材料 → 一串
OpenAI 兼容的内容块。`services/tree.py` 把它们和提示词拼进同一条消息。

用真实教材建树（同济高数上册第八版，纯扫描件实测）：

```bash
curl -X POST http://127.0.0.1:8765/api/tree/build   -H "Content-Type: application/json"   -d '{"subject_id": 1, "material_ids": [1], "pages": "12-16"}'
```

`pages` 是「读哪几页的图」——这本书的目录在 12–16 页。不需要先把它们转成文字。

聊天同理：输入框可以「附图」或直接**粘图**，图片作为 content part 和文字一起进去。

## 抽卡密度（控量）

每轮对话都吐三张卡，等于把认知带宽全占满。现在有两道闸：

**① 档位**（聊天页左下角「抽卡密度」，存在 `app_config.card_tier`）

| 档位 | 上限 | 只收这些信号 |
|---|---|---|
| 低 | 1 张 | `error_corrected`（原做法被推翻）、`stuck_then_solved`（卡住→通了），且 value ≥ 0.6 |
| 中（默认） | 2 张 | 再加 `self_derived`（自己推的）、`transferable`（能迁移） |
| 高 | 3 张 | 全收，适合在学新东西、基础还薄的时候 |

「值钱」的定义写在提示词里：**只有这四种证据算数**，其余一律标 `context_only`，低档直接不收。
每张卡把 `signal` / `value_score` / `value_reason` 落库，卡片详情页会显示「为什么记它」。

**② 去重**

- 提示词里带上卡库已有的标题，模型自己避开「换个说法讲同一件事」；
- 代码里再加一道字符串相似度兜底（标题 0.6 / 触发 0.72）。

## 手动划重点（兜底通道）

自动抽卡漏了、或者你只想记某一句时，点输入框左边的**小笔图标**（平时只有一个图标，不占版面）：

- 光标变成荧光笔，按住拖过要记的内容 → 高亮；**划出第一段后工具条才展开**，撤回/橡皮清空后自动收起；
- **滚轮调笔宽**：细笔按字选，粗笔吸附整行（一次圈一大段）；
- 橡皮点掉某一段 / 撤回上一段 / 取消退出；可以补一句说明再「确认提交」；
- AI 按你划的部分抽卡。**手动通道不再用「值不值钱」的尺子审你**——那是你亲手挑的，
  只保留去重和每轮上限。

可靠性：文字不是靠坐标猜的——笔划驱动浏览器原生选区（`caretRangeFromPoint`），拿到的就是精确字符；
KaTeX 公式用它的 TeX annotation 还原成 `$...$`，不会把渲染后的形状读成乱码。

选区里的 `<img>`（比如消息里附的图）会单独收集 `src` 一起提交；服务端按 `/media/<name>`
找得到就作为原生多模态输入喂给抽卡模型，找不到就明确报错并说清是哪张图。
注意：选区图片会随请求发给云端模型，属于 GC2「只送摘要文本」的既定例外；因此抽卡模型需支持多模态。

## 界面

* **流式输出**：`POST /api/chat/{id}/stream` 走 SSE，回答边生成边显示（`llm.stream()`）。
* **思维链**：模型返回的 `reasoning_content` 收在可展开的「已思考（用时 N 秒）」里，默认收起，落库到 `message.meta_json`。
* **图片是一等输入**：输入框可「附图」或直接**粘图**，发送前在上方显示缩略图；
  消息里也按缩略图显示（存 `data/images/`，通过 `/media/<name>` 提供）。
* **用户消息右对齐**，助手靠左；模型名和耗时在回答末尾。
* **公式**：KaTeX 本地 vendor（`static/vendor/katex/`，1.5 MB，不走 CDN），
  `$...$` / `$$...$$` / `\(...\)` / `\[...\]` 都渲染；`**加粗**` 和行内代码也处理。
* **抽卡在后台**：答案先到，卡几秒后出现在右栏；前端轮询 `/api/sessions/{id}/cards` 增量渲染，不刷新页面。
* **中文短词能搜**：FTS5 trigram 索引不到 3 字以下的词，「极限」「导数」「积分」走 `LIKE` 兜底。

## 目录

```
app/
  main.py            FastAPI 页面 + JSON API
  config.py          provider / 任务路由 / 降级
  db.py              连接、迁移、时间
  store.py           裸 SQL 数据访问
  llm.py             OpenAI 兼容调用 + JSON 修复重试
  embed.py           Ollama 嵌入 + sqlite-vec
  prompts/           提示词（.md，可直接改）
  migrations/        0001 结构 / 0002 检索
  services/          materials / tree / chat / cards / search
templates/ static/   服务端渲染的页面
tests/
  smoke_slice.py     垂直切片冒烟（mock，不联网不花钱）
  live_slice.py      同一条线用真模型跑一遍（会花一点点钱）
docs/superpowers/specs/
  2026-11-15-learning-starmap-design.md   设计文档
  2026-11-15-schema.md                    字段级数据模型
```

## 测试

```bash
.venv\Scripts\python.exe tests\smoke_slice.py   # mock，几秒
.venv\Scripts\python.exe tests\live_slice.py    # 真模型，几十秒，花几分钱
```

## 已知的坑 / 现状

* **嵌入目前是关的**：本机没装 Ollama，检索只有关键词路。`trigram` 索引不到两个字以下的词。
* **空白页防线已经有了**（M1 第二轮）：送页图之前先测墨迹占比（灰度 <128 的像素比例），
  低于 0.1% 直接跳过；实测 p17 空白页 0.0000%、正文页 2.3–2.9%，分得很开。
  模型输出里的 `source_page` 只接受真正送过的页码，写进 `node_source`。
* **树的粒度**：材料只到大纲粒度时（文本材料数得出条目行），叶子总数不得超过条目数；
  模型硬拆时会在生成后压平，被压掉的标题收进上级节点的别名，不静默丢。
  觉得压太粗可以到节点页「加子节点」手动补。
* **闸门没有**：卡库还小，第二个月再说（设计文档 §9 末）。
* **新卡默认自动收下**（M1.5-1）：抽出来的卡直接进卡库、立刻可检索，24 小时内能在聊天右栏「刚收下」里撤回。
  「丢弃」改名为「归档」——归档的卡仍可搜索、可以在「已归档」列表里放回来。
* **卡库默认是主题视图**（M1.5-3）：先看 4–5 个主题，要看全量点「全部卡」。主题从「收个尾」的本场收据里长出来。
* **超期草稿会在启动时归档**（M1.5-5）：建了 14 天还没处理的 draft 自动归档；30 天没被打开过、也没有复习记录的卡在「看看睡着的」里。
