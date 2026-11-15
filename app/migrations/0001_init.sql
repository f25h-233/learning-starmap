-- learning-starmap · 初始 schema（0001）
--
-- 约定
--   * 主键统一 INTEGER PRIMARY KEY（rowid 别名）
--   * 时间列统一 TEXT，UTC ISO-8601，例：2026-11-15T03:40:04Z
--   * 多值列（tags / slug 列表）用 JSON 文本，SQLite 不解析
--   * 枚举一律小写英文；中文含义写在本文件的注释里
--   * 触发器列名用 trigger_text 而不是 trigger（TRIGGER 是 SQL 关键字）
--
-- 分阶段说明：带【二版】注释的表/列第一版不实现，但 schema 先占位，
-- 避免后面做闸门/测验时改表结构动到已有数据。

-- ══════════════════════════════════════════════════════════════════
-- 学科
-- ══════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS subject (
  id          INTEGER PRIMARY KEY,
  slug        TEXT NOT NULL,                       -- 'math' / 'python'
  name        TEXT NOT NULL,                       -- '高等数学'
  description TEXT,
  status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  created_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_subject_slug ON subject(slug);

-- ══════════════════════════════════════════════════════════════════
-- 节点（知识点）：单一父子链 + 两种跨层边（见 node_edge）
-- ══════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS node (
  id          INTEGER PRIMARY KEY,
  subject_id  INTEGER NOT NULL REFERENCES subject(id) ON DELETE CASCADE,
  parent_id   INTEGER REFERENCES node(id) ON DELETE RESTRICT,
  slug        TEXT NOT NULL,                       -- 稳定标识：'math.calculus1.lhopital'
  title       TEXT NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'leaf'
              CHECK (kind IN ('chapter','section','leaf','inbox')),
  summary     TEXT,
  depth       INTEGER NOT NULL DEFAULT 0,
  path        TEXT NOT NULL DEFAULT '',            -- 物化路径 '/1/7/23/'，查子树用
  sort_order  INTEGER NOT NULL DEFAULT 0,
  status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','retired')),
  origin      TEXT NOT NULL DEFAULT 'skeleton'
              CHECK (origin IN ('skeleton','material','manual','inbox')),
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_node_subject_slug ON node(subject_id, slug);
CREATE INDEX IF NOT EXISTS ix_node_parent       ON node(parent_id, sort_order);
CREATE INDEX IF NOT EXISTS ix_node_subject_kind ON node(subject_id, kind, status);
CREATE INDEX IF NOT EXISTS ix_node_path         ON node(path);

-- 别名表：换树时按「稳定 slug + 别名」做 ID 映射，不按语义相似度（设计 §8.1）
CREATE TABLE IF NOT EXISTS node_alias (
  id         INTEGER PRIMARY KEY,
  node_id    INTEGER NOT NULL REFERENCES node(id) ON DELETE CASCADE,
  alias      TEXT NOT NULL,                        -- 原样保留，供人看
  norm       TEXT NOT NULL,                        -- 归一化：小写/去空白/全角转半角
  lang       TEXT,                                 -- zh | en | formula | NULL
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_node_alias_node_norm ON node_alias(node_id, norm);
CREATE INDEX IF NOT EXISTS ix_node_alias_norm ON node_alias(norm);

-- 节点间边。kind：
--   precedes  先修：src 是 dst 的前置（跨课程也允许）
--   isPartOf  属于：1EdTech CASE 的 associationType 原名
--   isChildOf 层级从属：CASE 原名（父子链之外的显式从属用）
--   vertical  跨层竖直边：同一块元知识在不同粒度上的上↔下（设计 §6.3）
--             约定 src = 更抽象的一侧，dst = 更具体的一侧
CREATE TABLE IF NOT EXISTS node_edge (
  id         INTEGER PRIMARY KEY,
  src_id     INTEGER NOT NULL REFERENCES node(id) ON DELETE CASCADE,
  dst_id     INTEGER NOT NULL REFERENCES node(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL
             CHECK (kind IN ('precedes','isPartOf','isChildOf','vertical')),
  origin     TEXT NOT NULL DEFAULT 'auto' CHECK (origin IN ('auto','lived','manual')),
  weight     REAL NOT NULL DEFAULT 1.0,
  note       TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (src_id, dst_id, kind)
);
CREATE INDEX IF NOT EXISTS ix_node_edge_dst ON node_edge(dst_id, kind);
CREATE INDEX IF NOT EXISTS ix_node_edge_src ON node_edge(src_id, kind);

-- ══════════════════════════════════════════════════════════════════
-- 材料（设计 §8.0：树的质量几乎完全由材料决定）
-- ══════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS material (
  id          INTEGER PRIMARY KEY,
  subject_id  INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  kind        TEXT NOT NULL DEFAULT 'other'
              CHECK (kind IN ('program','syllabus','textbook','course_index','notes','other')),
  title       TEXT NOT NULL,
  filename    TEXT,                                -- data/materials/ 下的相对名
  mime        TEXT,
  size_bytes  INTEGER,
  sha256      TEXT,
  status      TEXT NOT NULL DEFAULT 'pending'
              CHECK (status IN ('pending','parsed','failed')),
  parse_note  TEXT,
  text_path   TEXT,                                -- 解析出的纯文本（相对 data/materials/）
  text_chars  INTEGER,
  created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_material_subject ON material(subject_id, kind);

-- 节点出处：这个节点是从哪份材料哪一处来的（可追溯，换材料时可复核）
CREATE TABLE IF NOT EXISTS node_source (
  id          INTEGER PRIMARY KEY,
  node_id     INTEGER NOT NULL REFERENCES node(id) ON DELETE CASCADE,
  material_id INTEGER REFERENCES material(id) ON DELETE SET NULL,
  locator     TEXT,                                -- '第 3 章' / 'p.87' / '书签层级 2'
  created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_node_source_node ON node_source(node_id);

-- 树的一次构建/替换。换树时卡片按 slug 重挂，对不上的进 node_remap 等人确认
CREATE TABLE IF NOT EXISTS tree_build (
  id             INTEGER PRIMARY KEY,
  subject_id     INTEGER NOT NULL REFERENCES subject(id) ON DELETE CASCADE,
  status         TEXT NOT NULL DEFAULT 'running'
                 CHECK (status IN ('running','done','failed')),
  mode           TEXT NOT NULL DEFAULT 'skeleton'
                 CHECK (mode IN ('skeleton','material')),
  model          TEXT,
  material_ids   TEXT,                             -- JSON 数组
  prompt_version TEXT,
  node_count     INTEGER,
  raw_response   TEXT,
  error          TEXT,
  created_at     TEXT NOT NULL,
  finished_at    TEXT
);
CREATE INDEX IF NOT EXISTS ix_tree_build_subject ON tree_build(subject_id, created_at);

CREATE TABLE IF NOT EXISTS node_remap (
  id           INTEGER PRIMARY KEY,
  tree_build_id INTEGER NOT NULL REFERENCES tree_build(id) ON DELETE CASCADE,
  from_node_id INTEGER REFERENCES node(id) ON DELETE SET NULL,
  to_node_id   INTEGER REFERENCES node(id) ON DELETE SET NULL,
  method       TEXT NOT NULL CHECK (method IN ('slug','alias','semantic','manual')),
  confidence   REAL,
  confirmed    INTEGER NOT NULL DEFAULT 0,          -- 0 = 待人工确认（不许静默挂）
  created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_node_remap_build ON node_remap(tree_build_id, confirmed);

-- ══════════════════════════════════════════════════════════════════
-- 会话与消息（会话是原文，题目是索引）
-- ══════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS session (
  id         INTEGER PRIMARY KEY,
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  title      TEXT,
  source     TEXT NOT NULL DEFAULT 'chat' CHECK (source IN ('chat','import')),
  model      TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  archived   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_session_subject ON session(subject_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS message (
  id         INTEGER PRIMARY KEY,
  session_id INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
  seq        INTEGER NOT NULL,
  role       TEXT NOT NULL CHECK (role IN ('system','user','assistant','tool')),
  content    TEXT,
  parts_json TEXT,                                 -- 多模态：[{"type":"image","path":"..."}]
  model      TEXT,
  tokens_in  INTEGER,
  tokens_out INTEGER,
  meta_json  TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (session_id, seq)
);
CREATE INDEX IF NOT EXISTS ix_message_session ON message(session_id, seq);

-- 题目：从会话里抽出来的瘦对象（题干 / 卡在哪 / 怎么过去的 / 回指哪一轮）
-- rating = Elo 难度分（设计 §10.3），第一版就要有
CREATE TABLE IF NOT EXISTS problem (
  id                INTEGER PRIMARY KEY,
  subject_id        INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  node_id           INTEGER REFERENCES node(id) ON DELETE SET NULL,
  session_id        INTEGER REFERENCES session(id) ON DELETE SET NULL,
  anchor_message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  stem              TEXT NOT NULL,
  stuck             TEXT,
  breakthrough      TEXT,
  origin            TEXT NOT NULL DEFAULT 'session'
                    CHECK (origin IN ('session','quiz','manual')),
  image_path        TEXT,
  rating            REAL NOT NULL DEFAULT 1200,
  created_at        TEXT NOT NULL,
  updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_problem_node ON problem(node_id, created_at);

-- ══════════════════════════════════════════════════════════════════
-- 卡：第三类实体（既不属于图谱也不属于会话，设计 §12）
-- ══════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS card (
  id        INTEGER PRIMARY KEY,
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,

  card_type TEXT NOT NULL CHECK (card_type IN ('move','understand')),
  title     TEXT NOT NULL,                         -- 条目名：动词短语或条件句

  -- 招式卡
  trigger_text TEXT,                               -- 触发：眼睛看到的东西
  action    TEXT,                                  -- 动作：能照着做
  product   TEXT,                                  -- 产物：做完之后的形状
  layer     TEXT CHECK (layer IN ('upper','middle','lower')),  -- 上/中/下三档粒度
  failure   TEXT,                                  -- 失效：什么情况下不灵

  -- 理解卡
  intuition TEXT,                                  -- 直觉
  lineage   TEXT,                                  -- 出身：从哪推出来的
  boundary  TEXT,                                  -- 边界：跟最像的方法差在哪

  -- 两型共用
  forces            TEXT,                          -- 为什么难 / 哪些约束在拉扯（模式语言）
  resulting_context TEXT,                          -- 用了之后进入什么处境（模式语言）
  tags              TEXT NOT NULL DEFAULT '[]',    -- JSON 数组
  source_kind       TEXT NOT NULL DEFAULT 'borrowed'
                    CHECK (source_kind IN ('self','borrowed')),  -- 自发 / 借外物

  -- 生命周期
  status        TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft','active','deprecated','deleted')),
  outcome       TEXT,                              -- CBR 的 Retain：套到新题上的结果
  version       INTEGER NOT NULL DEFAULT 1,
  superseded_by INTEGER REFERENCES card(id) ON DELETE SET NULL,

  -- FSRS 状态（只显示不排程；S 和 D 只在有评分的提取事件后变）
  fsrs_stability  REAL,
  fsrs_difficulty REAL,
  last_extract_at TEXT,
  reps            INTEGER NOT NULL DEFAULT 0,
  lapses          INTEGER NOT NULL DEFAULT 0,

  -- 溯源
  session_id INTEGER REFERENCES session(id) ON DELETE SET NULL,
  message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  problem_id INTEGER REFERENCES problem(id) ON DELETE SET NULL,
  model      TEXT,

  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_card_status  ON card(status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_card_subject ON card(subject_id, status);
CREATE INDEX IF NOT EXISTS ix_card_session ON card(session_id, created_at);

-- 卡 ↔ 节点（多对多）。role=primary 的那一条就是「这张卡挂在树上的哪个位置」
CREATE TABLE IF NOT EXISTS card_node (
  id         INTEGER PRIMARY KEY,
  card_id    INTEGER NOT NULL REFERENCES card(id) ON DELETE CASCADE,
  node_id    INTEGER NOT NULL REFERENCES node(id) ON DELETE CASCADE,
  role       TEXT NOT NULL DEFAULT 'primary' CHECK (role IN ('primary','related')),
  origin     TEXT NOT NULL DEFAULT 'ai' CHECK (origin IN ('ai','user')),
  confidence REAL,
  created_at TEXT NOT NULL,
  UNIQUE (card_id, node_id)
);
CREATE INDEX IF NOT EXISTS ix_card_node_node ON card_node(node_id, role);
CREATE INDEX IF NOT EXISTS ix_card_node_card ON card_node(card_id, role);

-- 卡 ↔ 卡。kind：
--   related      相关
--   refines      新卡细化/取代旧卡（配合 superseded_by）
--   contrasts    易混对照
--   derived_from 由某张卡演化出来
--   vertical     跨层竖直边：src = 更抽象，dst = 更具体（设计 §6.3）
CREATE TABLE IF NOT EXISTS card_edge (
  id         INTEGER PRIMARY KEY,
  src_id     INTEGER NOT NULL REFERENCES card(id) ON DELETE CASCADE,
  dst_id     INTEGER NOT NULL REFERENCES card(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL
             CHECK (kind IN ('related','refines','contrasts','derived_from','vertical')),
  origin     TEXT NOT NULL DEFAULT 'ai' CHECK (origin IN ('ai','user')),
  note       TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (src_id, dst_id, kind)
);
CREATE INDEX IF NOT EXISTS ix_card_edge_dst ON card_edge(dst_id, kind);

-- ══════════════════════════════════════════════════════════════════
-- 证据（会话管证据）：只有带评分的提取事件才更新 S/D
-- ══════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS evidence (
  id         INTEGER PRIMARY KEY,
  kind       TEXT NOT NULL
             CHECK (kind IN ('gate_attempt','gate_open','quiz_answer','manual_mark','session_turn')),
  card_id    INTEGER REFERENCES card(id) ON DELETE CASCADE,
  problem_id INTEGER REFERENCES problem(id) ON DELETE SET NULL,
  session_id INTEGER REFERENCES session(id) ON DELETE SET NULL,
  message_id INTEGER REFERENCES message(id) ON DELETE SET NULL,
  grade      REAL,                                 -- 0..1；NULL = 没有评分（不算提取）
  grade_kind TEXT NOT NULL DEFAULT 'none'
             CHECK (grade_kind IN ('binary','partial','disputed','none')),
  detail     TEXT,
  source     TEXT NOT NULL DEFAULT 'system' CHECK (source IN ('ai','user','system')),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_evidence_card ON evidence(card_id, created_at);

-- ══════════════════════════════════════════════════════════════════
-- 【二版】测验与判分
-- ══════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS quiz (
  id          INTEGER PRIMARY KEY,
  subject_id  INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  title       TEXT,
  mode        TEXT NOT NULL DEFAULT 'review' CHECK (mode IN ('review','practice')),
  status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','done')),
  created_at  TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS quiz_item (
  id          INTEGER PRIMARY KEY,
  quiz_id     INTEGER NOT NULL REFERENCES quiz(id) ON DELETE CASCADE,
  problem_id  INTEGER REFERENCES problem(id) ON DELETE SET NULL,
  card_id     INTEGER REFERENCES card(id) ON DELETE SET NULL,
  node_id     INTEGER REFERENCES node(id) ON DELETE SET NULL,
  ord         INTEGER NOT NULL DEFAULT 0,
  rating      REAL NOT NULL DEFAULT 1200,          -- Elo，决定「由易到难」
  status      TEXT NOT NULL DEFAULT 'pending'
              CHECK (status IN ('pending','answered','judged','disputed')),
  answer_text TEXT,
  answer_image TEXT,
  grade       REAL,
  judged_json TEXT,
  created_at  TEXT NOT NULL,
  answered_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_quiz_item_quiz ON quiz_item(quiz_id, ord);

-- 【二版】闸门决策日志：调阈值时没有它就等于盲调
CREATE TABLE IF NOT EXISTS gate_log (
  id                INTEGER PRIMARY KEY,
  session_id        INTEGER REFERENCES session(id) ON DELETE CASCADE,
  message_id        INTEGER REFERENCES message(id) ON DELETE SET NULL,
  problem_id        INTEGER REFERENCES problem(id) ON DELETE SET NULL,
  matched_card_ids  TEXT,                          -- JSON 数组
  decision          TEXT CHECK (decision IN ('block','pass')),
  score             REAL,
  created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_gate_log_session ON gate_log(session_id, created_at);

-- ══════════════════════════════════════════════════════════════════
-- 检索层：可以整个重建，自己不拥有任何事实
-- ══════════════════════════════════════════════════════════════════
-- 向量空间与模型名绑定。换模型 = 新建一行 + 新表，绝不混用两个模型的向量
CREATE TABLE IF NOT EXISTS embedding_space (
  id         INTEGER PRIMARY KEY,
  model      TEXT NOT NULL,
  dim        INTEGER NOT NULL,
  table_name TEXT NOT NULL,                        -- vec_1 / vec_2 ...
  status     TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','retired')),
  created_at TEXT NOT NULL,
  UNIQUE (model, dim)
);

CREATE TABLE IF NOT EXISTS app_config (
  key        TEXT PRIMARY KEY,
  value      TEXT,
  updated_at TEXT NOT NULL
);

-- 每一次 LLM 调用的账本（排查、复盘、算钱都靠它）
CREATE TABLE IF NOT EXISTS llm_call (
  id            INTEGER PRIMARY KEY,
  task          TEXT NOT NULL,
  provider      TEXT,
  model         TEXT,
  status        TEXT NOT NULL CHECK (status IN ('ok','error')),
  error         TEXT,
  tokens_in     INTEGER,
  tokens_out    INTEGER,
  latency_ms    INTEGER,
  session_id    INTEGER,
  request_json  TEXT,
  response_text TEXT,
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_llm_call_task ON llm_call(task, created_at DESC);
