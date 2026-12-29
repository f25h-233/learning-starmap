# 学习星图 learning-starmap

本机运行的学习辅助工具：先根据教材或大纲一次性生成宏观知识树，再从真实学习对话中抽取元知识卡并挂载到对应节点。

## 当前能力

第一版垂直切片已跑通（mock 测试与真模型端到端）：

```
材料（大纲 / PDF / 扫描件 / 文本） → 知识树（章 / 节 / 知识点，slug 稳定）
                                        ↕
    对话（BYOK） → 每轮结束判断并抽卡 → 自动收下（24 小时内可撤回）
```

- 支持文本与纯扫描件图片直接输入原生多模态模型，无需提前做 OCR。
- 支持引导式教学（专家档，默认分步推进与核查）、教学档（讲透好读）与答疑档（直接答）三档位切换。
- 支持学习闸门（命中已有强信号卡的节点时先提示回忆）与手动荧光笔划重点抽卡。
- 支持从卡过的题生成变式小测（1/3/5 题）、逐要点判分、复议与撤销复议（测验不写入对话记录）。
- 记忆衰减、导出三态、旧会话批量导入尚未实现（数据库 schema 已预留字段）。

更多架构细节、抽卡规则、引导协议与已知限制见 [docs/NOTES.md](docs/NOTES.md)。

## 运行方式

### 命令行启动

```bash
cd learning-starmap
.venv\Scripts\python.exe run.py
```

启动后访问 <http://127.0.0.1:8765>。

### Windows 一键启动

双击仓库根目录的 `start.bat`，或命令行执行：

```bat
start.bat
```

`start.bat` 会先检查 8765 端口：若占用者为本项目的 `run.py` / `app.main` 则重启，若被其他进程占用则拒绝清理并提示手动处理；健康检查通过后自动打开浏览器。

常用参数：`start.bat --dry-run`（仅预览操作）、`start.bat --no-browser`（不自动打开浏览器）。

### 手机访问与 PWA（通过 Tailscale）

服务默认仅监听 `127.0.0.1`。如通过 Tailscale 在 tailnet 内访问（不要使用公开暴露的 `tailscale funnel`）：

```bash
tailscale serve --bg --https=8443 8765
tailscale serve status
```

使用生成的 `https://<your-machine>.<your-tailnet>.ts.net:8443/` 地址在手机浏览器打开后，可通过浏览器的「添加到主屏幕 / 安装应用」或页面抽屉底部的「添加到桌面」安装为全屏 PWA（仅 HTTPS 生效）。修改 `static/icons/` 图形后可运行 `scripts/make_pwa_icons.py` 重新生成图标。

### 数据目录

首次运行会自动初始化数据库及默认学科（高等数学 / Python），数据均位于 `data/`：

```
data/
  starmap.db          SQLite 数据库（备份即复制此文件）
  materials/          上传的原始材料与解析文本
  images/             对话中上传的图片
```

## 配置说明

密钥与模型路由配置在 `config.local.toml`（已加入 `.gitignore`，结构可参考 `config.example.toml`）：

```toml
[providers.commandcode]        # OpenAI 兼容的 base_url + key
kind = "openai"
base_url = "https://api.commandcode.ai/provider/v1"
api_key = "user_..."           # 也支持 api_key_env / api_key_file
# proxy = "http://127.0.0.1:7892"

[task_models]                  # 任务 -> 模型列表（主 + 备，按序回退）
chat    = ["commandcode:deepseek/deepseek-v4.1-flash", "commandcode:deepseek/deepseek-v4.1-flash-fast"]
tree    = ["commandcode:deepseek/deepseek-v4.1-flash"]
extract = ["commandcode:deepseek/deepseek-v4.1-flash"]
```

代码中不硬编码模型名，只要提供标准 OpenAI 兼容 `/chat/completions` 接口且支持原生多模态输入即可接入。

### 输出长度与截断提示（`[llm]`）

思考 token 与正文共用任务的输出上限：

```toml
[llm]
chat = 32000
# extract = 16000
```

若配置 `chat = 0`（不传 `max_tokens`），部分兼容端点会回落到较小的默认上限（如 4096 或 8192）。当输出达到上限被截断时，界面会显示琥珀色截断提示，同时写入 `message.meta_json` 与 `llm_call` 账本（`status='truncated'`）。

### 向量检索（可选）

安装 [Ollama](https://ollama.com/) 后拉取嵌入模型：

```bash
ollama pull qwen3-embedding:0.6b
```

当 `/api/health` 中 `embed.available` 为 `true` 时，检索会从纯关键词（FTS5 trigram + `LIKE` 兜底）自动升级为「关键词 + 向量」双路 RRF（`sqlite-vec`）。未安装 Ollama 时会自动退化为纯关键词检索，不报错。

安装后可在「材料」页点击「重建嵌入索引」（或调用 `POST /api/embed/reindex`）为存量数据建立向量索引；更换嵌入模型后必须重新全量重建索引。

## 目录结构

```
app/
  main.py            FastAPI 页面与 JSON API
  config.py          provider / 任务路由 / 降级配置
  db.py              数据库连接、迁移与时间处理
  store.py           SQL 数据访问
  llm.py             OpenAI 兼容调用与 JSON 修复重试
  embed.py           Ollama 嵌入与 sqlite-vec
  prompts/           提示词模板（.md）
  migrations/        0001 表结构 / 0002 检索
  services/          materials / tree / chat / cards / search / gate
templates/ static/   服务端渲染页面与静态资源
tests/
  smoke_slice.py     垂直切片冒烟测试（mock，不联网）
  live_slice.py      真模型端到端测试
docs/
  NOTES.md           开发与设计笔记
  superpowers/specs/ 设计文档与字段级 schema
```

## 测试

```bash
.venv\Scripts\python.exe tests\smoke_slice.py   # mock，几秒完成
.venv\Scripts\python.exe tests\live_slice.py    # 真模型端到端，会消耗少量额度
```
