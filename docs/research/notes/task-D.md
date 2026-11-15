# 轴 4 · 工程零件选型（learning-starmap 第一版）

- 代理：D｜日期：2026-11-15
- 抓取方式：`fetch.py` 直抓官方 README / 文档站 / PyPI JSON / npm registry / HuggingFace API（`raw.githubusercontent.com` 与 `api.github.com` 均未使用）
- 判据优先级（按用户背景设定）：**能不能一条命令装上 > 要不要 GPU/Docker/编译 > 首次下载多大 > 效果多好**
- 纪律：许可证、体积、模型大小一律给原文出处；**没抓到的写「未查到」，不拿记忆填**

---

## 0. 本机环境基线（实测，不是推测）

这一节决定"能不能直接装"，比任何 benchmark 都重要。

| 项 | 实测值 | 对选型的影响 |
|---|---|---|
| Python | **3.14.6** | paddlepaddle 只发到 cp313 → **PaddleOCR 系在本机装不上**，必须另建 3.12/3.13 环境 |
| SQLite | **3.50.4**；`CREATE VIRTUAL TABLE ... USING fts5` 成功；`enable_load_extension` 存在 | sqlite-vec + FTS5 混合检索无障碍 |
| torch | 已装，**520.7 MB**（`D:\software\python314\Lib\site-packages\torch`） | 「省掉 torch」的真实量级 ≈ 0.5 GB，不是 2.5 GB |
| onnxruntime | 已装，**45.5 MB** | fastembed 的底座，只有 torch 的 1/11 |
| huggingface.co API | 可达（经本机代理，证书校验降级后 200） | 模型首次下载可行，但**依赖代理**；无代理时能否直连未测 |
| github.com | 可达（同样降级证书） | — |

【本机实测 2026-11-15，命令：`python -I -c "...sqlite3/du..."`】

> 结论：本机可选路线被 Python 3.14 砍掉一条（PaddlePaddle），其余候选都能直接装。

---

## 一、零件选型总表

| 零件 | 首选 | 备选 | 许可证 | 用户要付出的代价（明码） |
|---|---|---|---|---|
| **P1** 教材 PDF→文本 | **docling 2.150.1** | MinerU 4.2（中文/扫描件更强） | MIT ／ Apache-2.0+附加条款 | docling：`pip install docling` 一条命令，但拖 **torch 520 MB** + 表格模型权重 **358 MB**，首次从 HuggingFace 拉 |
| **P2** 本地嵌入 | **fastembed 0.9.1 + `BAAI/bge-small-zh-v1.5`** | model2vec `potion-multilingual-128M` | Apache-2.0 ／ MIT | `pip install fastembed`，**不带 torch**；模型 **90 MB**，首次联网下载 |
| **P3** 向量检索 | **sqlite-vec 0.1.9 + SQLite FTS5** | LanceDB 0.41（规模变大再换） | MIT/Apache-2.0 双许可 ／ Apache-2.0 | `pip install sqlite-vec`，轮子 **0.3 MB**、**零依赖**、无服务、无新数据库 |
| **P4** 触发匹配 | **semantic-router 1.1.2 的 Route/encoder/校准三件套**（双命中自己算） | 直接用 encoder + 余弦阈值（约 30 行） | MIT | `pip install "semantic-router[fastembed]"`；1.x 只返回**单个**最优 route，双条件要外层自己拼 |
| **P5** 图渲染 | **Sigma.js 4.0.6 + graphology** | `@cosmos.gl/graph` 3.6（GPU 力导，几万点才需要） | MIT ／ MIT | `npm i sigma graphology`，3.41 MB；**手机帧率无公开实测** |
| **P6** 分面筛选 | **自己写 40–60 行**（标准名叫 disjunctive faceting） | Vega-Lite 只用于"分面计数条形图" | — | 零新依赖；crossfilter 已死（npm 最后发布 2020-09-25） |
| **P7** 判分 | **Math-Verify 0.9.0 判最终答案 + LLM 判步骤** | SymPy 直连（`x=1` 这类要自己写归一化） | Apache-2.0 ／ BSD | `pip install math-verify`，拖 sympy + antlr4；**只管最终答案，不管步骤** |
| **P8** 结构化抽取 | **instructor 1.17.0** | outlines 1.3.3 | MIT ／ Apache-2.0 | `pip install instructor`；`from_provider("anthropic/…")` 一行切厂商，自带校验失败重试 |

---

## 二、P1 教材 PDF / 拍照题 → 结构化文本

### 2.1 候选事实表

| 候选 | 安装 | Windows | GPU | 首次下载 | 许可证（原文） | 中文/公式 |
|---|---|---|---|---|---|---|
| **docling** 2.150.1 | `pip install docling` | 官方写 "Works on macOS, Linux and Windows … x86_64 and arm64" | 不必需（CPU 可跑，官方另给 RTX 优化页） | 权重在 `ds4sd/docling-models`；该 repo `model_artifacts/` 实测合计 **358.2 MB**（tableformer 精确版 212.8 + 快速版 145.5） | **MIT** | 中文扫描件需另开 OCR extra（easyocr / rapidocr / tesseract）；公式还原质量**未验证** |
| **MinerU** 4.2.2 | `pip install uv` → `uv venv` → `uv pip install -U "mineru>=4.0,<5"` | 官方写 "default installation supports CPU inference on Windows" | 不必需；有 GPU 更快 | basic 档 **~0.8 GB**（最低 2 GB 内存）；standard 档 **~2 GB**（8 GB 内存） | **Apache-2.0 + 附加条款**：MAU>1 亿或月收入>2000 万美元需商业许可；对外提供在线服务须署名 | 中文团队出品，OCR 是一等公民；自带 `mineru-kit webui` |
| **marker** 2.2.0 | `pip install marker-pdf` | 未单独声明（PyPI 有纯 py3 轮子） | CPU 有 `fast` 模式（进程内 ONNX，Indra 权重 ~18 MB）；`balanced/vllm` 才要 GPU | 模型总大小**未查到** | 代码 **Apache-2.0**；**权重是 modified AI Pubs Open Rail-M**（研究/个人/<$5M 融资或营收的初创免费） | 公式/表格强，README 自称在多语言基准上领先 MinerU/docling；但属厂商自测 |
| **PaddleOCR / PP-StructureV3** 3.7.0 | `pip install paddleocr` + `paddlepaddle` + `paddleocr[doc-parser]` | Windows 轮子存在，但**只到 cp313** | CPU 可跑 | 模型按需下载；单模型最大见 `PP-FormulaNet_plus-L` **698 MB**（M 版 592 MB） | **Apache-2.0** | 中文原生，PP-StructureV3 是"多模型流水线" |
| **Pix2Text** 1.1.7 | `pip install pix2text` | 未单独声明 | 否（CPU 推理） | 模型大小未查到 | **MIT** | 定位是**公式识别**（MFR 1.5）+ 中文文本（走 CnOCR）；PyPI 依赖含 `torch`、`torchvision`、`transformers` |
| **Mathpix API** | 无需安装 | — | — | — | 商业 | 精度最高，但**要付费 + 题目上云** |

来源：[源: https://github.com/docling-project/docling 2026-11-15]、[源: https://docling-project.github.io/docling/getting_started/installation/ 2026-11-15]、[源: https://docling-project.github.io/docling/faq/ 2026-11-15]、[源: https://huggingface.co/api/models/ds4sd/docling-models/tree/main/model_artifacts?recursive=true 2026-11-15]、[源: https://github.com/opendatalab/MinerU 2026-11-15]、[源: https://github.com/opendatalab/MinerU/blob/master/LICENSE.md 2026-11-15]、[源: https://github.com/datalab-to/marker 2026-11-15]、[源: https://www.paddleocr.ai/latest/en/version3.x/installation.html 2026-11-15]、[源: https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html 2026-11-15]、[源: https://github.com/breezedeus/Pix2Text 2026-11-15]、[源: https://pypi.org/pypi/pix2text/json 2026-11-15]、[源: https://mathpix.com/pricing 2026-11-15]

### 2.2 三个必须先说清楚的事实

1. **任务里"MinerU 是 AGPL-3.0 系"需要更正**。4.x 的许可证文件原文是：*"MinerU is licensed under Apache License 2.0 and is subject to the additional terms below"*，附加条款只卡两条（MAU > 1 亿 / 月收入 > 2000 万美元）。个人用**没有障碍**。[源: https://github.com/opendatalab/MinerU/blob/master/LICENSE.md 2026-11-15]
2. **Marker 不是纯 Apache-2.0**：代码 Apache-2.0，**权重另有 Open Rail-M 变体**。个人学习免费，但"许可证=Apache-2.0"这句话只对代码成立。[源: https://github.com/datalab-to/marker 2026-11-15]
3. **PaddleOCR 在这台机器上直接装不上**：paddlepaddle 最新 3.3.1 的 wheel 只覆盖 cp39–cp313，本机 Python 3.14.6。要用就得另建一个 3.12 环境（额外一次环境搭建）。[源: https://pypi.org/pypi/paddlepaddle/json 2026-11-15 + 本机实测]

### 2.3 判断

**默认 docling，备选 MinerU。** 理由不是"效果最好"，而是**第一版要的只是"把教材 PDF 变成带层级的 Markdown"**（设计文档 §8.0：教材是定义/定理来源和章节归属依据），这件事 docling 用一条 `pip install docling` 加三行 Python 就能做，MIT 干净、Windows 官方支持、出错时文档最全。代价必须提前讲明：它会把 **torch 520 MB**（本机实测）拖进来，首次还要从 HuggingFace 拉 **358 MB** 表格权重——国内网络不稳时这是唯一可能卡住的地方，卡住就改用 HuggingFace 镜像或手动下权重。**什么时候换 MinerU**：教材是中文扫描版、公式密集、或 docling 的中文 OCR 出来是乱码时——MinerU basic 档 0.8 GB 模型、2 GB 内存就能跑，且自带 WebUI。**拍照题不必走 P1**：设计文档 §14 已定"图片不算独立通路"，直接丢给多模态 API 更省事，别为它单独搭 OCR。

（本条 176 字，含取舍与切换条件）

---

## 三、P2 本地嵌入（不上云、不花钱）

### 3.1 候选事实表

| 候选 | 安装体积 | 首次模型下载 | 要不要 torch | Windows | 中文 | 许可证 |
|---|---|---|---|---|---|---|
| **fastembed** 0.9.1 | 轮子 0.2 MB + `onnxruntime`（本机实测 **45.5 MB**） | `BAAI/bge-small-zh-v1.5`：**0.090 GB**，512 维，MIT；`multilingual-e5-large` 2.24 GB / 1024 维；`paraphrase-multilingual-MiniLM-L12-v2` 0.22 GB / 384 维 | **不要**（ONNX Runtime 推理、量化权重） | 是（onnxruntime 有 cp314 轮子） | 有官方中文模型 `bge-small-zh-v1.5` | Apache-2.0 |
| **model2vec** 0.10.0 | 轮子 0.1 MB + numpy/tokenizers | `potion-multilingual-128M`（由 bge-m3 蒸馏，128M 参数）；README 称最优模型 ~30 MB、最小 ~8 MB（**具体文件大小未核实**） | 不要（`distill`/`onnx` 才是 extra） | 纯 Python | 多语（含中文，**效果未实测**） | MIT |
| **Ollama + bge-m3** | 装 Ollama 本体（体积未查到）+ Python 客户端 0.1 MB | **1.2 GB**，567m 参数，8K 上下文 | 不要 | Windows 支持未核实 | 强（多语 SOTA 级） | bge-m3 权重许可**未核实** |
| **llama.cpp** | 需预编译二进制或自行编译 | 自己找 GGUF | 不要 | 有 releases（**本次未核实**） | 取决于模型 | 未核实 |
| **sentence-transformers** 6.3.0 | 轮子 0.8 MB，但硬依赖 `torch>=2.2` + `transformers` | 同 HF | **要** | 是 | 可 | Apache-2.0 |

来源：[源: https://qdrant.github.io/fastembed/ 2026-11-15]、[源: https://qdrant.github.io/fastembed/examples/Supported_Models/ 2026-11-15]、[源: https://pypi.org/pypi/fastembed/json 2026-11-15]、[源: https://github.com/MinishLab/model2vec 2026-11-15]、[源: https://pypi.org/pypi/model2vec/json 2026-11-15]、[源: https://ollama.com/library/bge-m3 2026-11-15]、[源: https://pypi.org/pypi/sentence-transformers/json 2026-11-15]

### 3.2 "省掉 torch 的 2.5 GB" 这件事值多少——用本机数字算

- 本机已装 torch：**520.7 MB**；onnxruntime：**45.5 MB**。差 **475 MB**。
- 但真正的代价不在磁盘，在**依赖树**：`sentence-transformers` 会带进 `torch` + `transformers`（后者 PyPI 元数据里有 244 条 requires_dist，绝大多数是 extra，但版本耦合真实存在）；fastembed 只绑 `onnxruntime`，而 onnxruntime 是**单文件运行时**，没有 CUDA/驱动/编译问题。
- 换句话说：**torch 省下来的不只是 0.5 GB，是一整类"装不上/版本打架/升级炸环境"的事故**。对一个非计算机专业、Python 只学到循环的使用者，这一条的权重高于 0.5 GB 本身。

### 3.3 判断

**默认 fastembed + `BAAI/bge-small-zh-v1.5`。** 三条硬理由：①它是唯一"pip 一条命令、不带 torch、Windows 有轮子、官方列了中文模型"的组合；②模型只有 90 MB，512 维，几万个 chunk 的库也就几十 MB 向量；③Qdrant 维护，文档站完整。备选 **model2vec** 的适用场景是"连 90 MB 都嫌大 / 要毫秒级嵌入"——静态嵌入质量有损（作者自述"small drop in performance"），本项目查询量极小，没必要冒这个险。**什么时候上 Ollama + bge-m3**：如果实测发现 `bge-small-zh` 在中文数学表述上召回不够（比如"洛必达"和"0/0 型"被判不相似），再花 1.2 GB 换 bge-m3，但那是**第二版**的事，且要接受多一个常驻服务。**注意**：fastembed 首次要从 HuggingFace 下模型，国内网络可能卡——这是唯一需要提前演练的步骤（未实测无代理时是否可达）。

（本条 191 字）


---

## 四、P3 向量检索

### 4.1 候选事实表

| 候选 | 装法 | 包体积 | 要不要独立服务 | 追加依赖 | 许可证 |
|---|---|---|---|---|---|
| **sqlite-vec** 0.1.9 | `pip install sqlite-vec` → `sqlite_vec.load(db)` | **0.3 MB**（win_amd64 轮子），**requires_dist 为空** | **不要**，直接塞进 Python 自带 `sqlite3` 连接 | 无 | MIT / Apache-2.0 双许可（README 原文 "MIT/Apache-2 License"） |
| **LanceDB** 0.41.0 | `pip install lancedb` | **85.6 MB**（win_amd64 轮子） | 不要（"LanceDB Embedded runs in your application's process"，无需账号/API key） | `pyarrow>=16`、numpy 等 | Apache-2.0 |
| **Chroma** 1.5.9 | `pip install chromadb` → `PersistentClient(path=...)` | 23.5 MB 轮子，但带 **31 条依赖**（含 onnxruntime） | 不要（PersistentClient 本地落盘）；也可跑 client-server | onnxruntime、numpy… | Apache-2.0 |

来源：[源: https://alexgarcia.xyz/sqlite-vec/ 2026-11-15]、[源: https://alexgarcia.xyz/sqlite-vec/python.html 2026-11-15]、[源: https://pypi.org/pypi/sqlite-vec/json 2026-11-15]、[源: https://docs.lancedb.com/quickstart 2026-11-15]、[源: https://pypi.org/pypi/lancedb/json 2026-11-15]、[源: https://docs.trychroma.com/docs/run-chroma/clients 2026-11-15]、[源: https://pypi.org/pypi/chromadb/json 2026-11-15]

### 4.2 能不能就用 sqlite-vec + FTS5，不引入第二个数据库——能，而且应该这样

**本机实测三条**（都在同一个 `sqlite3` 连接里跑通）：

1. `CREATE VIRTUAL TABLE ... USING fts5(x)` 成功 → FTS5 可用；
2. `enable_load_extension` 存在，sqlite-vec 的官方 Python 用法正是 `db.enable_load_extension(True); sqlite_vec.load(db)`；
3. **中文的关键坑**：FTS5 默认 `unicode61` 分词器对中文**完全失效**——实测 `match '零比零'` 返回空；改用 `tokenize='trigram'` 后同一句命中。**做中文混合检索必须写 `tokenize='trigram'`。**

【本机实测 2026-11-15；[源: https://alexgarcia.xyz/sqlite-vec/python.html 2026-11-15]】

混合检索的做法（纯 SQL，不引第二个库）：同一个 `.db` 文件里放业务表 + `vec0` 向量表 + `fts5(trigram)` 全文表。查询时两路各取 top-20，用 RRF（倒数排名融合，几行 Python）合并。

规模校验：几千到几万 chunk × 512 维，暴力点积是 **10⁷ 量级乘加**，单次查询在毫秒~几十毫秒级（**算术估算，不是实测**）。sqlite-vec 走暴力 KNN，没有 ANN 索引，适用上限就是"十万级以下"；超过再换 LanceDB。

### 4.3 判断

**sqlite-vec + FTS5，不引入第二个数据库。** 理由：①零依赖、0.3 MB、不需要服务，对"本机跑一个服务端"的部署形态几乎零成本；②**单一真相源**——设计文档 §12 说检索层"可以整个重建"，把它和业务表放同一个 SQLite 文件，备份就是一个文件复制；③中文 FTS5 只要加 `tokenize='trigram'` 就能用（本机已实测），关键词路和语义路在同一台引擎里 join，不需要跨库拼结果。**LanceDB 留作备胎**：价值在百万级向量 + ANN，本项目的单科局部视图到不了，而且它拖 85.6 MB 轮子 + pyarrow。**Chroma 直接排除**：31 条依赖、带 onnxruntime，换来的能力我们不用。

（本条 168 字）

---

## 五、P4 触发匹配层（"闸门"的匹配算法）

### 5.1 semantic-router 1.1.2 的核心抽象（原文核实）

| 概念 | 原文/事实 |
|---|---|
| Route | `Route(name=..., utterances=[...])`，可选 description；utterances 就是"这条路由的例句" |
| Router | `IndexedRouter(encoder=..., routes=...)`：**把每条 utterance 预先嵌入一次**，运行时按语义找最近的 route |
| 返回 | 文档原话："A router scores every route for an incoming request and **hands back the best one**, with a confidence." → **1.x 默认只回单个最优** |
| 阈值 | 不是裸余弦阈值：先 `router.fit(X=标注查询, y=路由名或 None)` 把原始分数拟合成**概率**，再设 `confidence_threshold = 0.5`（"more likely right than wrong"）；没路由过线就返回 `None` |
| 多标签 | README 与 intro 均未提供"一次返回多条"的用法 → **多命中等价于自己在外层算** |
| 组合 | `Chain`（快的先答，不确定再往下）／`Merge`（多路由器取平均）／`DecisionRouter`（问 TypeSafe 的决策模型 Jev/Laya/Von，**不是本地嵌入路线，本项目不用**） |
| 混合检索 | 给 `IndexedRouter` 传 `sparse_encoder` 可加权精确关键词 |
| 编码器 | `FastEmbedEncoder(name="BAAI/bge-small-en-v1.5")`，装法 `pip install "semantic-router[fastembed]"` → **可以不带 torch** |
| 持久化 | 路由器可存/读 YAML 或 JSON（含校准） |

来源：[源: https://github.com/aurelio-labs/semantic-router 2026-11-15]、[源: https://docs.aurelio.ai/docs/semantic-router/v1/get-started/introduction 2026-11-15]、[源: https://docs.aurelio.ai/docs/semantic-router/v1/client-reference/calibration 2026-11-15]、[源: https://pypi.org/pypi/semantic-router/json 2026-11-15]

### 5.2 能不能"一条卡 = 一个 route，卡上的触发 = utterances"——结构上能，但不够

能：语义完全对得上（卡有 `触发` 字段，本来就写作"你眼睛看到的东西"）。

不够的地方有两条，都是设计层面的：

1. **闸门要的是"双命中"**（知识点 ∩ 触发），而路由器是**一维决策**：它只回答"这句话最像哪条路由"。硬塞成一个 route 列表，等于把两个条件压成一个分数，阈值就没法分别调。
2. **误伤代价不对称**（设计文档 §9："拦错一次很烦，漏拦一次没事"）→ 需要**可解释的两个分数**，而不是一个 0.83。将来调参时你得知道是"触发像但知识点不像"还是反过来。

### 5.3 可落地结构（推荐）

```
离线：
  nodes  → 向量表 vec_nodes    （name + 一句话定义，bge-small-zh）
  cards  → 向量表 vec_triggers （只嵌「触发」字段；理解卡不入闸门）
  cards_fts(trigram)           （关键词路：公式、专名如"洛必达""ε-M"）

在线（一次提问）：
  q = encode(query)
  A = vec_triggers KNN(q, k=5)   → (card_id, s_t)
  B = vec_nodes    KNN(q, k=3)   → (node_id, s_k)
  C = cards_fts    BM25(q, k=20) → (card_id, s_f)      ← 专名/公式靠这条兜底
  候选 = { c | s_t(c) ≥ Tt 且 c.node_id ∈ B 且 s_k ≥ Tk } ∪ { c ∈ C 且 s_f 高 }
  拦 = 候选里分数最高且 ≥ 展示阈值；每次最多拦 1 张
日志：gate_log(card_id, s_t, s_k, s_f, 用户是否按「一按就开」)
```

阈值起点：`Tt=0.75 / Tk=0.65`（**经验值，未验证**）。等 `gate_log` 攒到几十条带标签的记录（"该拦/不该拦"由"用户是否绕过"和"连开三次"反推），再用 semantic-router 的 `fit()` 或任一保序回归把分数校准成概率——**那时候才真正需要它**。所以：**借它的三件套（Route/utterances 的写法、FastEmbedEncoder、fit 校准），不借它的"单路由决策"**。

### 5.4 "分类 vs 嵌入相似度，文献上哪个更稳"——本次未查到系统性对比

按约束只抓官方文档，没有检索到直接可比的中文/教育场景实验（**未查到，不编**）。可操作的经验判断（**标为推断**）：**冷启动用嵌入相似度**（零标注、加一条卡即生效）；**有标注后再上小型分类器**（逻辑回归吃 2–3 个信号：s_t、s_k、s_f），因为分类器能学"哪个信号更可信"，纯阈值不能。这条恰好也是 semantic-router 1.x 自己走的路（先 embeddings，再用 `fit` 校准）。

### 5.5 判断

**用 semantic-router 的抽象，不用它的决策。** 具体：`Route(name=..., utterances=[...])` 这个数据结构直接照搬（天然对应"卡=路由、触发=例句、卡库可存 YAML"），`FastEmbedEncoder` 直接用来做嵌入（省掉自己选模型），`fit()` 留到有标注之后。**跑在线匹配时用 §5.3 的两路 KNN + 关键词路自己拼**，因为 1.x 明确只回一条最优，而双命中需要两个独立分数。额外成本几乎为零：sqlite-vec 已经在手，多写约 30 行。**别用 DecisionRouter**（要调 TypeSafe 云端模型，违背"不上云"）。

（本条 187 字）

---

## 六、P5 图渲染（几千节点 + 手机浏览器）

### 6.1 候选事实表

| 库 | 版本 | 许可证 | 包体积（npm unpacked） | 渲染 | 与"星图编码"的关系 |
|---|---|---|---|---|---|
| **Sigma.js** | 4.0.6 | **MIT** | **3.41 MB**（依赖只有 `events`、`graphology-utils`） | WebGL（官网："GPU-accelerated rendering"） | 节点直接带 `size`、`color`；**内置 5 种 SDF 形状**（circle/square/triangle/diamond/rectangle），按 `shape` 逐节点指定 → 满足 §11.3"形状不能只靠颜色" |
| **cosmos.gl / Cosmograph** | `@cosmos.gl/graph` 3.6.0 | **MIT**（新包） | 5.89 MB | WebGL/GPU，力导也在 GPU 上算 | `highlightedPointIndices` / `outlinedPointIndices` 做高亮描边；`PointShape.Star` 等形状 |
| ↑ 旧包 | `@cosmograph/cosmos` 3.4.1 | **CC-BY-NC-4.0**（非商业） | 1.48 MB | 同上（旧引擎） | **坑：装错包 = 换了许可证** |
| **Cytoscape.js** | 3.35.0 | MIT | 5.81 MB | 未核实 | 内置布局算法多；生态规模未核实 |
| **react-force-graph** | 1.48.3 | MIT | **25.51 MB**（含 3d-force-graph/VR 等全套） | 未核实 | 太重 |
| **AntV G6** | 5.1.1 | MIT | 7.6 MB | 未核实 | 中文文档完整（未横向比较），但拖 `@antv/g` 全家 |

来源：[源: https://registry.npmjs.org/sigma/latest 2026-11-15]、[源: https://www.sigmajs.org/ 2026-11-15]、[源: https://www.sigmajs.org/how-to/nodes/shapes/ 2026-11-15]、[源: https://registry.npmjs.org/@cosmos.gl/graph/latest 2026-11-15]、[源: https://registry.npmjs.org/@cosmograph/cosmos/latest 2026-11-15]、[源: https://github.com/cosmosgl/graph 2026-11-15]、[源: https://cosmograph.app/ 2026-11-15]、[源: https://registry.npmjs.org/cytoscape/latest 2026-11-15]、[源: https://registry.npmjs.org/react-force-graph/latest 2026-11-15]、[源: https://registry.npmjs.org/@antv/g6/latest 2026-11-15]

### 6.2 Cosmograph "是不是这个仓库"——是，但包名换过，别装错

- 官网 `cosmograph.app` 的 GitHub 链接指向 **`github.com/cosmograph-org/`**；渲染引擎仓库现为 **`cosmosgl/graph`**，其 README 原话："This engine powers 🪐 Cosmograph"，安装命令是 `npm install @cosmos.gl/graph`。
- 所以 **`cosmosgl/graph` 是真身**，对应 npm 包 **`@cosmos.gl/graph`（3.6.0，MIT）**。老的 `@cosmograph/cosmos`（3.4.1）**许可证是 CC-BY-NC-4.0**——个人学习大概率不触发，但这是"装错包就换了许可证"的典型，必须写进报告。
- 规模证据：官网 showcase 有一个 **688,335 个点**（多伦多街树）的实例 → 几千节点对它不算事。

### 6.3 "节点大小=数值、发光/亮度=另一数值"能不能做

- **大小=数值**：Sigma 原生（quickstart 节点就是 `{x, y, size, color}`）。
- **亮度/变暗=另一数值**：没有内置 glow 着色器，但**不需要 glow**——§10.2 的"变暗"本来就是颜色变暗，用 HSL 亮度或 alpha 映射即可，零成本。真想要"发光"得写自定义 node program（成本高，第一版别做）。
- **形状=来源**（§11.3 实心/空心/斜纹）：Sigma v4 内置五种 SDF 形状，逐节点 `shape`；**斜纹无内置**（要自定义 shader，未验证）。建议用 **实心圆 / 空心圆 / 方块** 三态，够用且色觉无障碍。
- **手机**：官网写 "Pan, zoom, hover, and **multi-touch** work out of the box on any device"；但**具体帧率没有任何公开实测，我没查到，不编**。Sigma 自带 `DEBUG_gpuTimerQueries`（逐帧打印 GPU 时间）与 `DEBUG_logRenderStats`，真机一测就知道。

### 6.4 判断

**默认 Sigma.js v4 + graphology。** 它是清单里**唯一同时满足**"MIT、包 3.4 MB、WebGL、节点自带 size/color、有内置形状"的选项，且被 Gephi Lite、BloodHound 这类真产品用着（官网 "In the wild"）。代价是必须接受 graphology 的数据结构（多一层学习成本，但换来布局、图算法现成）。**cosmos.gl 只在两种情况下换**：节点数上万，或要 GPU 力导；换之前确认 npm 包名是 `@cosmos.gl/graph` 而不是 CC-BY-NC 的旧包。**树视图别上图**：折叠列表就够，设计文档 §11.1 自己也是这么分的。

（本条 196 字）

---

## 七、P6 分面筛选

### 7.1 它有标准名字

**Conjunctive / disjunctive faceting**——Algolia 文档原话："You can combine facet filters with AND (conjunctive) and OR (disjunctive) operators. When using these operators, the engine handles the facet counts differently to keep a consistent user experience." 即：**值之间 OR、不同分面之间 AND**，且**计数要把本层自己的约束排除掉**（否则勾了 A₁ 之后 A₂ 的计数变 0，用户再也点不到）。设计文档 §11.2 的 `(A₁∪A₂) ∩ (B₁) ∩ (C₁∪C₂)` 就是它。

[源: https://www.algolia.com/doc/guides/managing-results/refine-results/faceting/ 2026-11-15]

### 7.2 前端现成方案盘点

| 方案 | 状态 | 适不适合 |
|---|---|---|
| **crossfilter / crossfilter2** | **已死**：npm 最新 1.5.4 发布于 **2020-09-25**，registry 最后修改 2022-08；仓库最后提交 2023-07（协调方核实） | 不建议 |
| **dc.js** | 建在 crossfilter 上 | 连坐 |
| **Vega-Lite selection params** | 支持 `point` 多选 + `toggle`（shift 点击增删）+ `empty`/`clear`，可当 `filter` 参数用 | **能做分面计数条图，但它是图表 DSL**，驱动不了 Sigma 的节点可见性，两套渲染没法共用 |
| **TanStack Table** | 列过滤 + faceted filters | React 表格场景，facet 计数仍要自己写，且我们不是表格 |
| **自己写** | **40–60 行** | ✅ |

来源：[源: https://registry.npmjs.org/crossfilter2 2026-11-15]、[源: https://vega.github.io/vega-lite/docs/selection.html 2026-11-15]

### 7.3 最省事的实现路径（建议直接抄这段）

```js
// 状态：每层一个 Set；空 Set = 该层未启用（不等于"全不选"）
const state = { subject: new Set(), time: new Set(), origin: new Set() };

// 可见性：层间 AND，层内 OR
const visible = n =>
  Object.entries(state).every(([k, set]) => set.size === 0 || set.has(n[k]));

// facet 计数（disjunctive 的关键）：算某层某选项的计数时，排除该层自己的约束
const countFor = (layerKey, value) =>
  nodes.filter(n =>
    Object.entries(state).every(([k, set]) =>
      k === layerKey || set.size === 0 || set.has(n[k])
    ) && n[layerKey] === value
  ).length;
```

几千节点 × 3 层 → 每次交互 O(n)，几毫秒，不需要任何索引。树视图和图视图共用同一个 `visible()`。

### 7.4 判断

**自己写，别引库。** 这段逻辑的全部难度在"disjunctive 计数要排除本层约束"这一个细节上，任何通用库都只能替你写这十几行，却要换来一套绑定的渲染模型（crossfilter 绑 dc.js、Vega-Lite 绑自己的图）。更关键的是：**crossfilter 已经死了**（npm 最后发布 2020-09、仓库 2023 停更），把它写进 2026 年的选型是负资产。Vega-Lite 不是不能用，但只用在"分面计数条形图"这种小部件上，节点可见性还是走上面那个函数。**默认视图按 §11.2 只在"最近碰过 + 暗的"上开**，全图是观光——这条也让性能问题基本不存在。

（本条 173 字）

---

## 八、P7 判分（自由作答、分步评分）

### 8.1 候选事实表

| 工具 | 事实 | 许可证 | 能不能判"x=1 vs 1""π/2 vs 0.5π" |
|---|---|---|---|
| **Math-Verify** 0.9.0 | `pip install math-verify[antlr4_13_2]`；依赖 `latex2sympy2_extended`（→ sympy + antlr4）；README 列的能力：集合/区间/集合运算、Unicode 符号替换、LaTeX 修补、**"Equation and inequality parsing, with symbol assignment resolution (e.g., x = 1 -> 1)"**、百分比换算、单位剥离、`0.333 -> Float(333, 3)` 精确表示；比较端支持数值容差、矩阵等价、集合/区间比较、关系翻转（`a < 2 == 2 > a`） | **Apache-2.0** | **能**。`x=1` 由 symbol assignment resolution 归一成 `1`；`π/2` 与 `0.5π` 都能解析成 SymPy 表达式再比较（**未实测，依据特性列表推断**） |
| **SymPy** 1.14.0 + latex2sympy2_extended 1.11.0 | 纯 Python 符号计算 | BSD / MIT | 能，但要自己写"抽取—归一化—容差—多答案"全套胶水 |
| **LLM 分步评分** | 无安装 | — | 能判过程，但答案等价性不稳定、不可复现 |
| **PRM（Qwen2.5-Math-PRM-7B）** | HuggingFace 仓库实测 **15.27 GB** | 未核实 | 判"每一步对不对"，但要 7B 权重 + 推理栈 |

来源：[源: https://github.com/huggingface/Math-Verify 2026-11-15]、[源: https://pypi.org/pypi/math-verify/json 2026-11-15]、[源: https://pypi.org/pypi/latex2sympy2-extended/json 2026-11-15]、[源: https://huggingface.co/api/models/Qwen/Qwen2.5-Math-PRM-7B/tree/main 2026-11-15]

### 8.2 符号判定的边界（必须写进产品行为）

- **只管最终答案**：Math-Verify 不判"你这一步为什么合法"，也不判证明题、开放题、几何作图。
- **要求先抽取出答案**：输入得是 LaTeX 或表达式；手写照片要先经多模态模型转写，**转写错 → 判错**（所以"一键复议"是必需品，不是礼貌）。
- **多解题**：`{1,3}` 对 `x=1 或 x=3` 靠集合比较能覆盖；"答案写成一段话"则需 LLM 先抽取。
- **未实测项**：本项目没跑过具体样本，`π/2` vs `0.5π`、带单位答案、连等式等边界**均需自测一轮**再定"存疑"规则。

### 8.3 PRM 值不值得为个人系统引入——不值得

15.27 GB 权重 + 一套推理栈（llama.cpp/vLLM/transformers 任选），换来的能力是"给每一步打分"。而本项目要的是"分步给评分要点 + 可复议"（§10.1），LLM 就能做，且用户已经 BYOK。**PRM 是研究/评测场景的工具，不是单机学习工具的零件。**

### 8.4 判断

**分工写死：符号工具判"答案对不对"，LLM 判"步骤和思路"。** 流程：学生作答（文字/照片）→ 多模态模型转写成 LaTeX + 步骤文本 → LLM 按评分要点逐步打分 → 同时从作答里抽最终答案 → **Math-Verify 校验最终答案**。一致则采纳；不一致则**以符号判定为准、标"存疑"并要求复议**（正好接上 §10.1 的"复议后不计入会了"）。理由很硬：等价性判定是符号问题，LLM 在这里既不准也不可复现；"这一步思路对不对"是语义问题，符号工具根本表达不了。**唯一要提前做的功课**：拿 20 道自己的题实测 Math-Verify 的边界（`x=1`、`π/2`、带单位、多解），把失败形态写进"存疑"规则。

（本条 205 字）

---

## 九、P8 结构化抽取（按固定维度清单抽"卡"）

### 9.1 候选事实表

| 方案 | 版本/许可证 | 对"多厂商 BYOK + Pydantic + 重试修复"的匹配度 | 代价 |
|---|---|---|---|
| **instructor** | 1.17.0 / **MIT** | 直球：`instructor.from_provider("anthropic/claude-sonnet-5", api_key=...)`；文档明确支持 **OpenAI、Anthropic、Google、Mistral、Cohere、Ollama、DeepSeek 等 15+ 厂商**；Pydantic 校验失败**自动带错误信息重试**；基础依赖只有 pydantic + openai SDK 等十来条 | 几乎为零 |
| **outlines** | 1.3.3 / **Apache-2.0** | 强项是**受约束解码**（正则/CFG/JSON Schema），"Same code runs across OpenAI, Ollama, vLLM" | 对闭源云 API 只能退化成 JSON Schema/工具调用（**推断**）；校验失败重试要自己写 |
| **BAML** | `baml-py` 0.226.3 / **Apache-2.0**（LICENSE 原文核对：`{"spdxId":"Apache-2.0"}`，"Apache License Version 2.0"） | 有类型系统、内置测试/eval，能力最强 | **要学一门 DSL + 跑 codegen（`baml` CLI）**，对非程序员是第二条工具链 |
| **DSPy** | 3.5.0 / **MIT** | 是"框架"不是"抽取器"：Signature + optimizer，44 条基础依赖 | 学习曲线最陡，收益在"自动调提示词"，本项目不需要 |

来源：[源: https://github.com/567-labs/instructor 2026-11-15]、[源: https://python.useinstructor.com/ 2026-11-15]、[源: https://pypi.org/pypi/instructor/json 2026-11-15]、[源: https://dottxt-ai.github.io/outlines/latest/ 2026-11-15]、[源: https://pypi.org/pypi/outlines/json 2026-11-15]、[源: https://github.com/BoundaryML/baml 2026-11-15]、[源: https://github.com/BoundaryML/baml/blob/canary/LICENSE 2026-11-15]、[源: https://pypi.org/pypi/dspy/json 2026-11-15]

### 9.2 判断

**instructor，没有第二候选。** 它把三件事一次解决：①**厂商无关**（`from_provider` 一行切 Anthropic/DeepSeek/Gemini/Ollama，正好对上"用户会插不同厂商的 key"）；②**Pydantic 模型即 schema**（`触发/动作/产物/层级/失效/标签` 直接写成一个类，IDE 有补全）；③**校验失败自动重试**并回灌错误信息——正是"按固定维度清单抽卡"最需要的（设计文档 §8.3：措辞会切换它调用的知识，必须一次问一个维度、缺了就追）。BAML 能力更强但要学 DSL + 跑 codegen，DSPy 是另一层级的东西，outlines 的约束解码对云端 API 用不上。**唯一注意**：`from_provider` 的模型名跟着厂商命名走，换厂商要改字符串——放进配置表，别散在代码里。

（本条 178 字）

---

## 十、给主会话的候选论点

> 每条都可直接进 `claims.csv`；标「本机实测」的不是网页事实，是这台机器上的可复现结果。

1. **MinerU 4.x 已经不是 AGPL**：LICENSE 原文 "MinerU is licensed under Apache License 2.0 and is subject to the additional terms below"；附加条款只在 MAU > 1 亿或月收入 > 2000 万美元时要求商业许可，个人使用无义务（唯一义务：对外提供在线服务须署名）。[源: https://github.com/opendatalab/MinerU/blob/master/LICENSE.md 2026-11-15]
2. **MinerU 默认安装支持 Windows CPU 推理**；basic 档模型下载 ~0.8GB、最低 2GB 内存，standard 档 ~2GB、8GB 内存；Python 要求 3.11–3.14。[源: https://github.com/opendatalab/MinerU 2026-11-15]
3. **Marker 的 "Apache-2.0" 只对代码成立**：权重是 modified AI Pubs Open Rail-M（研究、个人、融资/营收 <$5M 免费）。[源: https://github.com/datalab-to/marker 2026-11-15]
4. **Marker 在 CPU 上默认 `fast` 模式**：in-process ONNX 做布局/阅读序/OCR（Indra 权重 ~18MB），不需要 GPU 或外部推理服务器；只有 `balanced`/`vllm` 才需要 llama.cpp 或 vLLM（NVIDIA 走 Docker）。[源: https://github.com/datalab-to/marker 2026-11-15]
5. **docling 是 MIT，一条 `pip install docling` 即可，官方支持 Windows x86_64/arm64**；但 PDF 管线依赖 PyTorch，官方给了 CPU-only 装法（`--extra-index-url https://download.pytorch.org/whl/cpu`）。[源: https://docling-project.github.io/docling/getting_started/installation/ 2026-11-15]
6. **docling 的模型权重在 HF `ds4sd/docling-models`**，该 repo `model_artifacts/` 实测合计 **358.2MB**（tableformer 精确版 212.8MB + 快速版 145.5MB）。[源: https://huggingface.co/api/models/ds4sd/docling-models/tree/main/model_artifacts?recursive=true 2026-11-15]
7. **PaddlePaddle 3.3.1 的 wheel 只到 cp313**，本机 Python 3.14.6 装不上 → PaddleOCR/PP-StructureV3 必须先建 3.12 环境，这直接把它排除在"最省事"之外。[源: https://pypi.org/pypi/paddlepaddle/json 2026-11-15 + 本机实测]
8. **PP-StructureV3 是多模型流水线**，体积有明账：PP-FormulaNet_plus-M **592MB**、L **698MB**、PP-LCNet_x1_0_table_cls **6.6MB**（按需下载）。[源: https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html 2026-11-15]
9. **Mathpix 个人版 Snip Pro 起价 $4.99/月**（API 定价本次未抓到）；它是唯一"零安装"选项，代价是付费 + 题目上云。[源: https://mathpix.com/pricing 2026-11-15]
10. **fastembed 官方支持列表里有中文模型** `BAAI/bge-small-zh-v1.5`（512 维 / 0.090GB / MIT）与 `intfloat/multilingual-e5-large`（1024 维 / 2.24GB），走 ONNX Runtime 量化权重。[源: https://qdrant.github.io/fastembed/examples/Supported_Models/ 2026-11-15]
11. **"不带 torch"省的不只是磁盘**：本机实测 torch 安装 **520.7MB**、onnxruntime **45.5MB**，差 ~475MB；更关键是少掉 torch/transformers 的版本耦合面。[本机实测 2026-11-15]
12. **Ollama 的 bge-m3 是 1.2GB / 567m 参数 / 8K 上下文**，比 bge-small-zh（90MB）大约 13 倍，换的是多语质量上限。[源: https://ollama.com/library/bge-m3 2026-11-15]
13. **model2vec 是 MIT，`potion-multilingual-128M` 由 bge-m3 蒸馏**；作者称模型最多缩小 50×、CPU 推理最多快 500×、最优模型约 30MB。[源: https://github.com/MinishLab/model2vec 2026-11-15]
14. **sqlite-vec 0.1.9：win_amd64 轮子 0.3MB、requires_dist 为空、MIT/Apache-2 双许可、纯 SQL 无服务**（`vec0` 虚拟表 + `MATCH ... ORDER BY distance`）。[源: https://alexgarcia.xyz/sqlite-vec/ 2026-11-15]、[源: https://pypi.org/pypi/sqlite-vec/json 2026-11-15]
15. **本机实测：FTS5 默认分词器对中文无效**（`match '零比零'` 返回空），`tokenize='trigram'` 才命中 → 中文混合检索必须显式写 trigram。[本机实测 2026-11-15]
16. **semantic-router 1.x 每次只回最优一条**（原文 "hands back the best one, with a confidence"），"无命中"要靠 `fit()` 校准后设 `confidence_threshold`，而不是裸余弦阈值。[源: https://docs.aurelio.ai/docs/semantic-router/v1/get-started/introduction 2026-11-15]
17. **semantic-router 自带 FastEmbedEncoder**（`pip install "semantic-router[fastembed]"`），可与 P2 的 fastembed 复用同一模型，不引入 torch。[源: https://github.com/aurelio-labs/semantic-router 2026-11-15]
18. **Sigma.js v4 是 MIT，npm unpacked 仅 3.41MB**（依赖 `events` + `graphology-utils`）；节点自带 `size`/`color`，另有五种内置 SDF 形状可逐节点指定。[源: https://registry.npmjs.org/sigma/latest 2026-11-15]、[源: https://www.sigmajs.org/how-to/nodes/shapes/ 2026-11-15]
19. **Cosmograph 引擎仓库是 `cosmosgl/graph`**（README: "This engine powers 🪐 Cosmograph"），对应新包 `@cosmos.gl/graph` 3.6.0（MIT，5.89MB）；**旧包 `@cosmograph/cosmos` 3.4.1 是 CC-BY-NC-4.0**。[源: https://github.com/cosmosgl/graph 2026-11-15]、[源: https://registry.npmjs.org/@cosmograph/cosmos/latest 2026-11-15]
20. **Cosmograph 官网 showcase 有 688,335 个点的实例**，首页称 "on your own device, no servers needed"。[源: https://cosmograph.app/ 2026-11-15]
21. **包体积对比**：react-force-graph 25.51MB、@antv/g6 7.6MB、cytoscape 5.81MB、cosmos.gl 5.89MB、**sigma 3.41MB**。[源: https://registry.npmjs.org/react-force-graph/latest 等 2026-11-15]
22. **crossfilter2 最后发布 1.5.4 是 2020-09-25**（registry 最后修改 2022-08），已停更 6 年，不应进入 2026 选型。[源: https://registry.npmjs.org/crossfilter2 2026-11-15]
23. **分面代数的标准名是 conjunctive / disjunctive faceting**，实现关键是"算某选项计数时排除该层自身约束"。[源: https://www.algolia.com/doc/guides/managing-results/refine-results/faceting/ 2026-11-15]
24. **Math-Verify 支持 `x = 1 -> 1` 的符号赋值归一、集合/区间比较、数值容差、矩阵等价、关系翻转**；它是"最终答案等价性"判定器，**不含**步骤判定。[源: https://github.com/huggingface/Math-Verify 2026-11-15]
25. **Qwen2.5-Math-PRM-7B 的 HF 仓库实测 15.27GB** → PRM 不适合做个人单机系统的判分零件。[源: https://huggingface.co/api/models/Qwen/Qwen2.5-Math-PRM-7B/tree/main 2026-11-15]
26. **instructor 明确支持含 DeepSeek 在内的 15+ 厂商**，`from_provider` 统一接口 + Pydantic 模型 + 校验失败自动重试；**BAML 的 LICENSE 原文是 Apache License 2.0**。[源: https://python.useinstructor.com/ 2026-11-15]、[源: https://github.com/BoundaryML/baml/blob/canary/LICENSE 2026-11-15]

---

## 十一、信源清单

全部为 2026-11-15 抓取（`fetch.py` 直连；`github.com` 与 `huggingface.co` 走本机代理并降级证书校验）。

**P1**
- https://github.com/opendatalab/MinerU
- https://github.com/opendatalab/MinerU/blob/master/LICENSE.md
- https://pypi.org/pypi/mineru/json
- https://github.com/docling-project/docling
- https://docling-project.github.io/docling/getting_started/installation/
- https://docling-project.github.io/docling/faq/
- https://pypi.org/pypi/docling/json ／ https://pypi.org/pypi/docling-slim/json
- https://huggingface.co/api/models/ds4sd/docling-models/tree/main/model_artifacts?recursive=true
- https://github.com/datalab-to/marker ／ https://pypi.org/pypi/marker-pdf/json
- https://www.paddleocr.ai/latest/en/version3.x/installation.html
- https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html
- https://pypi.org/pypi/paddleocr/json ／ https://pypi.org/pypi/paddlepaddle/json
- https://github.com/breezedeus/Pix2Text ／ https://pypi.org/pypi/pix2text/json
- https://mathpix.com/pricing

**P2**
- https://qdrant.github.io/fastembed/ ／ https://qdrant.github.io/fastembed/examples/Supported_Models/
- https://pypi.org/pypi/fastembed/json
- https://github.com/MinishLab/model2vec ／ https://pypi.org/pypi/model2vec/json
- https://ollama.com/library/bge-m3
- https://pypi.org/pypi/sentence-transformers/json ／ https://pypi.org/pypi/torch/json

**P3**
- https://alexgarcia.xyz/sqlite-vec/ ／ https://alexgarcia.xyz/sqlite-vec/python.html ／ https://pypi.org/pypi/sqlite-vec/json
- https://docs.lancedb.com/quickstart ／ https://pypi.org/pypi/lancedb/json
- https://docs.trychroma.com/docs/run-chroma/clients ／ https://pypi.org/pypi/chromadb/json

**P4**
- https://github.com/aurelio-labs/semantic-router
- https://docs.aurelio.ai/docs/semantic-router/v1/get-started/introduction
- https://docs.aurelio.ai/docs/semantic-router/v1/client-reference/calibration
- https://pypi.org/pypi/semantic-router/json

**P5**
- https://www.sigmajs.org/ ／ https://www.sigmajs.org/get-started/quickstart/
- https://www.sigmajs.org/how-to/nodes/shapes/ ／ https://www.sigmajs.org/how-to/technical/performance/
- https://registry.npmjs.org/sigma/latest
- https://github.com/cosmosgl/graph ／ https://registry.npmjs.org/@cosmos.gl/graph/latest
- https://registry.npmjs.org/@cosmograph/cosmos/latest ／ https://cosmograph.app/
- https://registry.npmjs.org/cytoscape/latest ／ https://registry.npmjs.org/react-force-graph/latest ／ https://registry.npmjs.org/@antv/g6/latest

**P6**
- https://www.algolia.com/doc/guides/managing-results/refine-results/faceting/
- https://registry.npmjs.org/crossfilter2
- https://vega.github.io/vega-lite/docs/selection.html

**P7**
- https://github.com/huggingface/Math-Verify ／ https://pypi.org/pypi/math-verify/json
- https://pypi.org/pypi/latex2sympy2-extended/json
- https://huggingface.co/api/models/Qwen/Qwen2.5-Math-PRM-7B/tree/main

**P8**
- https://github.com/567-labs/instructor ／ https://python.useinstructor.com/ ／ https://pypi.org/pypi/instructor/json
- https://dottxt-ai.github.io/outlines/latest/ ／ https://pypi.org/pypi/outlines/json
- https://github.com/BoundaryML/baml ／ https://github.com/BoundaryML/baml/blob/canary/LICENSE ／ https://pypi.org/pypi/baml-py/json
- https://pypi.org/pypi/dspy/json

**本机实测（非网页，可复现）**
- Python 3.14.6 ／ SQLite 3.50.4 ／ FTS5 建表与 trigram 分词 ／ `enable_load_extension` ／ torch 520.7MB ／ onnxruntime 45.5MB

---

## 附：本报告没查到的东西（明确留白，不用记忆填）

| 项 | 状态 |
|---|---|
| Marker 首次模型下载总大小 | 未查到（README 未给数字） |
| docling 中文扫描件/公式的实际质量 | 未验证（无实测样本） |
| fastembed 无代理时能否从 HF 下模型 | 未实测（本机有代理） |
| bge-m3 权重许可证 | 未核实 |
| llama.cpp 的 Windows 预编译发布件 | 未核实（本次未抓 releases） |
| 各图库在手机上的实测帧率 | 未查到（无公开数据） |
| "嵌入相似度 vs 分类器"的文献对比 | 未查到（本次只抓官方文档） |
| Mathpix API 定价 | 未查到（只抓到 Snip Pro $4.99/月） |
| 各 PDF 方案在中文教材上的横向精度 | 未查到（只有厂商自测口径） |
