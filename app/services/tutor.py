"""教学法引擎（M1.6）。

三件事分开住：
  * 这里（tutor.py）—— 标签常量、配置、相位状态机、文本协议、状态块渲染。
  * chat.py —— 把状态块拼进 user 消息、解析模型回复、把结果写回 message.meta_json。
  * 提示词（prompts/chat_system.md）—— 只负责「怎么说话」。

为什么状态机入口是文本协议而不是 function calling（spec §6.7.4 D1）：
我们是服务端，本来就握着编排权（能改 messages、能落库、能下一轮再注入）；
它是插件、在别人的宿主里跑，才需要宿主给工具。给自己造一个宿主是反的。
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field, replace

from .. import store

# ── 标签（GC29：一个都不许改） ────────────────────────────────────────
SIX_LABELS = ("当前板块", "本步目标", "请执行", "预期结果", "请反馈", "合格标准")
VERIFY_LABELS = ("核查结果", "原因", "建议", "下一步")

# （这里曾有一个 `KEEP_ALWAYS = ("【当前板块】", …)` 常量。`render_state` 从没读过它：
#  「永不裁」的唯一机制是**标签不在 TRIM_ORDER 里**，留一个没人消费的白名单只会骗后来人。
#  与 R36 删掉的 NEVER_TRIM 同型；2026-11-26 终审 F4 再次删除，别再把它加回来。）
#
# ⚠️ R2 裁定仍然有效：【核查结论】与提示词里的【核查结果】是**两套故意不同的名字**，不许统一。
#    前者是状态块里我们注入的一行（内容是「落盘了没有」），
#    后者是模型正文输出的四段标签（VERIFY_LABELS，GC29 固定）。

# ── 配置（GC28：非法值必须报出来，不许静默回落） ──────────────────────
# ⚠️ `tutor_enabled` 已**退役**（2026-12-04）：开关搬到 `chatmode.KEY_MODE` 的
# `chat_mode`（`qa` / `tutor`）。这里保留常量名只是为了不让历史代码 ImportError，
# `load_config` 不再读它——读到它就会又造出第二个开关。
KEY_ENABLED = "tutor_enabled"
KEY_THRESHOLD = "tutor_failure_threshold"
KEY_RESEARCH = "tutor_research_per_step"
KEY_BUDGET = "tutor_state_budget"


@dataclass(frozen=True)
class TutorConfig:
    enabled: bool = True
    failure_threshold: int = 3      # 失败到几次给【强制出口】
    research_per_step: int = 3      # 同一步最多检索几次
    state_budget: int = 600         # 状态块字符预算（spec: 300–600）


def _as_int(raw: str, default: int, low: int, high: int) -> int | None:
    text = (raw or "").strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        return None
    return value if low <= value <= high else None


def load_config(conn) -> tuple[TutorConfig, list[str]]:
    """读配置并校验。返回值第二项是**不合法的键名**（页面要把它显示出来）。

    这是从对标项目抄来的教训：它的 failureThreshold 写成 "三" 会静默回落默认值，
    页面上看不出任何异常，调阈值等于盲调。我们不许这样。
    """
    errors: list[str] = []

    # enabled 不再从 `tutor_enabled` 读（那个键已退役，见上）。这里改问 `chatmode`，
    # 让「关掉引导」的旧行为（整条教学链退回）继续成立，同时只有一个真相源。
    from . import chatmode  # 局部导入：避免 tutor ↔ chatmode 的模块级循环

    enabled = chatmode.get_mode(conn) == chatmode.MODE_TUTOR

    raw_threshold = store.get_config(conn, KEY_THRESHOLD, None)
    threshold = _as_int(raw_threshold or "", 3, 2, 9)
    if threshold is None:
        errors.append(KEY_THRESHOLD)
        threshold = 3

    raw_research = store.get_config(conn, KEY_RESEARCH, None)
    research = _as_int(raw_research or "", 3, 0, 9)
    if research is None:
        errors.append(KEY_RESEARCH)
        research = 3

    raw_budget = store.get_config(conn, KEY_BUDGET, None)
    budget = _as_int(raw_budget or "", 600, 300, 1200)
    if budget is None:
        errors.append(KEY_BUDGET)
        budget = 600

    return TutorConfig(enabled, threshold, research, budget), errors


def get_enabled(conn) -> bool:
    """引导（= 专家模式）是否开着。**薄转发**到 `chatmode`，不读第二个键。

    2026-12-04 起档位只有一个真相源：`app_config.chat_mode`（`qa` / `tutor`）。
    `KEY_ENABLED` 与 `tutor_enabled` 已退役——两个开关管同一件事，迟早打架。
    保留本函数名是为了让调用方（`build_messages` / `main.page_ctx` / 旧测试）
    不用改签名；语义没变：「这一轮走不走教学流程」。
    """
    from . import chatmode  # 局部导入：避免 tutor ↔ chatmode 的模块级循环

    return chatmode.get_mode(conn) == chatmode.MODE_TUTOR


def set_enabled(conn, value: bool) -> bool:
    """旧布尔开关的兼容入口：True → `tutor`，False → `qa`。"""
    from . import chatmode

    chatmode.set_mode(conn, chatmode.MODE_TUTOR if value else chatmode.MODE_QA)
    return bool(value)


# ── 相位（spec §6.7 M1.6-2：9 个，顺序固定） ──────────────────────────
PHASES = (
    "INIT",          # 还没摸清他在哪
    "DIAGNOSE",      # 摸底：位置 / 目标 / 前置
    "PLAN",          # 已给出计划，还没开步
    "WAIT_FEEDBACK",  # 当前这一步开着，等他回话
    "VERIFY",        # 收到「做完了」，正在核查
    "NEXT_STEP",     # 本步已通过/跳过，等下一步开
    "DEGRADED",      # 降级：无法判断，或连续漏输出标记
    "COMPLETE",      # 目标完成
    "PAUSED",        # 暂停
)

# 这些相位下允许哪些动作（GC26：判定只能落盘，所以 verify 是白名单里的动作）
PHASE_ACTIONS = {
    "INIT": {"plan", "pause"},
    "DIAGNOSE": {"plan", "pause"},
    "PLAN": {"plan", "pause"},
    "WAIT_FEEDBACK": {"plan", "verify", "skip", "back", "pause", "research"},
    "VERIFY": {"verify", "advance", "back", "pause"},
    "NEXT_STEP": {"plan", "back", "pause", "advance"},
    "DEGRADED": {"plan", "verify", "skip", "back", "pause", "research"},
    "COMPLETE": {"plan", "pause"},
    "PAUSED": {"resume"},
}


# 一次可以合法并存的推进组合：verify 之后同一轮再 advance
class PhaseError(RuntimeError):
    """动作在当前相位不合法。"""


@dataclass(frozen=True)
class Step:
    """计划里的一步。`standard` 一旦写进状态就不再改（计划受理锁）。"""

    section: str = ""
    goal: str = ""
    action: str = ""
    expected: str = ""
    feedback: str = ""
    standard: str = ""

    def dump(self) -> dict:
        return {
            "section": self.section,
            "goal": self.goal,
            "action": self.action,
            "expected": self.expected,
            "feedback": self.feedback,
            "standard": self.standard,
        }

    @classmethod
    def load(cls, raw: dict) -> "Step":
        return cls(
            section=str(raw.get("section") or ""),
            goal=str(raw.get("goal") or ""),
            action=str(raw.get("action") or ""),
            expected=str(raw.get("expected") or ""),
            feedback=str(raw.get("feedback") or ""),
            standard=str(raw.get("standard") or ""),
        )


def _safe_int(value: object, default: int = 0) -> int:
    """`int()` 的兜底版：坏值一律回默认，绝不抛。

    ⚠️ **不要叫 `_as_int`**：T1 的配置校验已占用那个名字（签名是
    `(raw, default, low, high)`），同名会把 `load_config` 整个打挂
    （`TypeError: takes from 1 to 2 positional arguments but 4 were given`）。

    `TutorState.load` 吃的是 `message.meta_json`（历史数据 + 模型时代的残留），
    一个 `"current": "第三"` 就能让整轮教学 500。状态读取必须是「读坏不炸」。
    """
    if isinstance(value, bool):          # bool 是 int 的子类，但 True 当 1 没意义
        return default
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _load_node_id(value: object) -> int | None:
    """节点 id 的兜底解析：坏值一律 None，绝不抛。

    `node_id` / `original_node_id` 都来自 `message.meta_json`（历史数据），
    被污染过一次就永久炸。

    ⚠️ 必须是 `isdecimal` 而不是 `isdigit`：`'²'.isdigit()` 是 True 而
    `int('²')` 抛 ValueError → `fold()` 崩 → 整场会话 500。
    与 `_handle_back` 的 `step`、T3-R20 的 `load`、T6-⑤a 的 `seq` 是同一类。
    """
    if isinstance(value, bool):          # bool 是 int 的子类，但 True 当 1 没意义
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


@dataclass(frozen=True)
class Action:
    name: str
    args: dict[str, str]


@dataclass
class TutorState:
    """教学内容之外，只剩「他在第几步、判过没有、退过没有」。

    这张结构就是 spec §6.7 M1.6-2 说的「状态」；它整个塞进 message.meta_json，
    下一轮读最后一条带 tutor 的消息即得（增量折叠，不重放历史）。
    """

    phase: str = "INIT"
    goal: str | None = None
    original_goal: str | None = None
    node_id: int | None = None          # 这次学的是哪个知识点（核查按节点记账）
    original_node_id: int | None = None  # 补前置期间暂存的原节点（补完切回去）
    steps: list[Step] = field(default_factory=list)
    current: int = 0                     # 0-based，指向 steps
    fails: dict[str, int] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)   # 追加式，永不改写
    persisted: int = 0                   # 前多少条 events 已经写进 evidence
    pending_no_info_at: str | None = None  # 「待认领」标记（一轮只计一次）
    missed_verifies: int = 0             # 连续多少轮该判定却漏了标记
    degraded_reason: str | None = None
    paused_phase: str | None = None
    research: dict[str, int] = field(default_factory=dict)
    watermark: int = 0                   # 折到哪条 message id
    version: int = 1

    # ── 派生量 ────────────────────────────────────────────────────
    @property
    def step(self) -> Step | None:
        if 0 <= self.current < len(self.steps):
            return self.steps[self.current]
        return None

    @property
    def step_key(self) -> str:
        step = self.step
        name = step.section if step else ""
        return f"{name}#{self.current + 1}"

    @property
    def total(self) -> int:
        return len(self.steps)

    def fail_count(self, key: str | None = None) -> int:
        return int(self.fails.get(key or self.step_key, 0))

    # ── 序列化 ────────────────────────────────────────────────────
    def dump(self) -> dict:
        return {
            "version": self.version,
            "phase": self.phase,
            "goal": self.goal,
            "original_goal": self.original_goal,
            "node_id": self.node_id,
            "original_node_id": self.original_node_id,
            "steps": [s.dump() for s in self.steps],
            "current": self.current,
            "fails": dict(self.fails),
            "events": [dict(e) for e in self.events],
            "persisted": self.persisted,
            "pending_no_info_at": self.pending_no_info_at,
            "missed_verifies": self.missed_verifies,
            "degraded_reason": self.degraded_reason,
            "paused_phase": self.paused_phase,
            "research": dict(self.research),
            "watermark": self.watermark,
        }

    @classmethod
    def load(cls, raw: dict | None) -> "TutorState":
        if not raw:
            return cls()
        state = cls()
        state.version = _safe_int(raw.get("version"), 1) or 1
        phase = str(raw.get("phase") or "INIT")
        state.phase = phase if phase in PHASES else "INIT"
        state.goal = raw.get("goal") or None
        state.original_goal = raw.get("original_goal") or None
        state.node_id = _load_node_id(raw.get("node_id"))
        state.original_node_id = _load_node_id(raw.get("original_node_id"))
        state.steps = [Step.load(s) for s in raw.get("steps") or [] if isinstance(s, dict)]
        state.current = max(0, min(_safe_int(raw.get("current"), 0), max(0, len(state.steps) - 1)))
        state.fails = {
            str(k): _safe_int(v, 0)
            for k, v in (raw.get("fails") or {}).items() if isinstance(v, (int, str))
        } if isinstance(raw.get("fails"), dict) else {}
        state.events = [dict(e) for e in raw.get("events") or [] if isinstance(e, dict)] \
            if isinstance(raw.get("events"), list) else []
        state.persisted = _safe_int(raw.get("persisted"), 0)
        state.pending_no_info_at = raw.get("pending_no_info_at") or None
        state.missed_verifies = _safe_int(raw.get("missed_verifies"), 0)
        state.degraded_reason = raw.get("degraded_reason") or None
        state.paused_phase = raw.get("paused_phase") or None
        state.research = {
            str(k): _safe_int(v, 0)
            for k, v in (raw.get("research") or {}).items() if isinstance(v, (int, str))
        } if isinstance(raw.get("research"), dict) else {}
        state.watermark = _safe_int(raw.get("watermark"), 0)
        return state


# ── 文本协议（GC25：不加 function calling） ───────────────────────────
MARKER = "@@TUTOR"
# 这些键的值允许带空格，但必须是该行的最后一个键
REST_KEYS = ("reason", "query")
_PLAIN_KV = re.compile(r"([A-Za-z_][\w]*)=(\"[^\"]*\"|\S*)")


def _unquote(value: str) -> str:
    text = (value or "").strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1].strip()
    return text


def _marker_body(line: str) -> str | None:
    """`@@TUTOR` 之后必须是空格/等号/行尾——`@@TUTORX` 不是标记。

    没有这道词界检查，正文里任何以 `@@TUTOR` 开头的词都会被当成协议行。
    返回标记之后的正文；不是标记行返回 None。
    """
    body = (line or "").strip()
    if not body.startswith(MARKER):
        return None
    rest = body[len(MARKER):]
    if rest and not rest[0].isspace() and rest[0] != "=":
        return None
    return rest.strip()


def _parse_marker_line(line: str) -> Action | None:
    """解析一行 `@@TUTOR action=... k=v ...`。

    只认三种值形态：单 token、双引号包起来的、以及位于行尾的 REST_KEYS。
    解析不出 action 就返回 None——**漏标记不是错误，是本步未核查**（GC26）。
    """
    body = _marker_body(line)
    if body is None:
        return None

    rest_key = ""
    rest_value = ""
    for key in REST_KEYS:
        index = body.find(f"{key}=")
        if index >= 0:
            rest_key = key
            rest_value = _unquote(body[index + len(key) + 1:])
            body = body[:index].rstrip()
            break  # 只认第一个 REST_KEYS 命中，且约定它必须最后

    args: dict[str, str] = {}
    for match in _PLAIN_KV.finditer(body):
        args[match.group(1)] = _unquote(match.group(2))

    name = (args.pop("action", "") or "").strip().lower()
    if not name:
        return None
    # 只补**命中的那一个** REST_KEYS：两个都补会把 reason 的一段原话也塞给 query。
    if rest_key and rest_key not in args:
        args[rest_key] = rest_value
    return Action(name=name, args=args)


def parse_actions(text: str) -> list[Action]:
    """抽出所有标记行。**只认整行以 @@TUTOR 开头的**——正文里提到这个词不算。"""
    out: list[Action] = []
    for line in (text or "").splitlines():
        action = _parse_marker_line(line)
        if action is not None:
            out.append(action)
    return out


def _is_marker_line(line: str) -> bool:
    """真标记行 = 能解析出 Action 的那一行。

    **不是「以 @@TUTOR 开头」**：正文里的说明句（`@@TUTOR 是给用户看的说明`）
    也以它开头，但它没有 action=，是内容，不能剥、也不能算标记。
    """
    return _parse_marker_line(line) is not None


def split_markers(text: str) -> tuple[str, list[Action]]:
    """把标记行从正文里剥掉，返回 (给用户看的正文, 动作列表)。

    标记是给状态机的，不该让用户看见（GC26 的另一半：正文写不算、
    标记行也不该污染阅读）。**只剥真标记**（能解析出 Action 的），
    解析不出来的当正文留着。
    """
    kept: list[str] = []
    actions: list[Action] = []
    for line in (text or "").splitlines():
        action = _parse_marker_line(line)
        if action is not None:
            actions.append(action)
            continue
        kept.append(line)
    return "\n".join(kept).rstrip(), actions


_LABEL_RE = re.compile("【(" + "|".join(SIX_LABELS) + "|" + "|".join(VERIFY_LABELS) + ")】")


def _parse_labeled(text: str) -> dict[str, str]:
    """按【标签】切段。同一个标签出现多次时取**最后一次**（模型常先写草稿再定稿）。

    `@@TUTOR` 标记行先剔掉：`apply_actions` 拿到的是**模型原文**（含标记），
    而六段 / 四段都属于正文。不剔的话末段会把标记行一起吃进去——
    【合格标准】一旦带着 `@@TUTOR action=plan ...` 被冻结（计划受理锁），
    后面每一轮都对不上，核查也就永远过不了。
    同样只剔**真标记**：解析不出 Action 的说明句是内容，留在正文里。
    """
    body = "\n".join(
        line for line in (text or "").splitlines()
        if not _is_marker_line(line)
    )
    found: dict[str, str] = {}
    matches = list(_LABEL_RE.finditer(body))
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        value = body[match.end():end].strip()
        found[match.group(1)] = value
    return found


def parse_step_block(text: str) -> dict | None:
    """从正文抽六段。缺【合格标准】或【请执行】→ None（计划不受理）。

    【请反馈】允许缺省（默认「文字 / 贴代码 / 贴报错 / 截图」）。
    """
    found = _parse_labeled(text)
    action = found.get("请执行", "").strip()
    standard = found.get("合格标准", "").strip()
    if not action or not standard:
        return None
    return {
        "section": found.get("当前板块", "").strip() or "当前",
        "goal": found.get("本步目标", "").strip(),
        "action": action,
        "expected": found.get("预期结果", "").strip(),
        "feedback": found.get("请反馈", "").strip() or "文字 / 贴代码 / 贴报错 / 截图",
        "standard": standard,
    }


def parse_verify_block(text: str) -> dict | None:
    """从正文抽核查四段。缺【核查结果】→ None（判定不受理，GC26）。"""
    found = _parse_labeled(text)
    verdict = found.get("核查结果", "").strip()
    if not verdict:
        return None
    return {
        "verdict": verdict,
        "reason": found.get("原因", "").strip(),
        "advice": found.get("建议", "").strip(),
        "next": found.get("下一步", "").strip(),
    }


# 归一化后的**完整**取值，不是子串。认不出来的一律「无法判断」——绝不默认通过。
# 中文的否定式「通过」**只写一份**（_FAIL_PHRASES），由它派生 VERDICT_FAIL：
# 两处各抄一遍的话，删掉其中一处会被另一处掩盖，测试就测不出「这一条真的在起作用」。
_FAIL_PHRASES = ("不通过", "未通过", "没通过", "无法通过", "并非通过")
VERDICT_PASS = frozenset({"通过", "pass", "ok", "✓"})
VERDICT_FAIL = frozenset({*_FAIL_PHRASES, "fail", "failed", "✗"})
VERDICT_UNCLEAR = frozenset({"无法判断", "无法判定", "不确定", "unknown", "unsure", "n/a"})
# 句子里带这些词 → 不是干净的裁决词，直接进「无法判断」
_VERDICT_NOISE = ("也许", "大概", "可能", "应该", "好像", "似乎")
# 否定词：出现任意一个，这句就不可能是在说「通过」。
# 只列三个最稳的——「非」不进列表（「非常好，通过了」是真通过，误伤它会把正常回合降级）。
_VERDICT_NEGATORS = ("不", "没", "未")


def norm_verdict(raw: str) -> str:
    """把模型给的裁决词归一成三种之一。

    **精确匹配，不是子串匹配**——`"通过" in "没通过"` 会把「没通过」判成通过，
    那是整台机器最不能犯的错（spec 反复写「绝不假装通过」）。
    认不出来的一律「无法判断」：默认拒绝比默认通过安全一个量级。
    """
    text = (raw or "").strip().strip("。.．!！,， ").lower()
    if not text:
        return "无法判断"
    if text in VERDICT_PASS:
        return "通过"
    if text in VERDICT_FAIL:
        return "不通过"
    if text in VERDICT_UNCLEAR:
        return "无法判断"
    # 「通过（但第三节不确定）」这类带补充说明的：只在**明确无否定词**时才算通过
    if any(noise in text for noise in _VERDICT_NOISE):
        return "无法判断"
    # 否定分支必须先判：`"这一步无法通过"` 里没有 不/没/未（是「无法」），
    # 先判通过就会把它判通过。
    if any(word in text for word in _FAIL_PHRASES):
        return "不通过"
    if "通过" in text and not any(neg in text for neg in _VERDICT_NEGATORS):
        return "通过"
    return "无法判断"


# ── 折叠：读最后一条带 meta.tutor 的消息（O(1)，不重放历史） ─────────


def fold(conn, session_id: int) -> TutorState:
    """取这一场最新的教学状态。

    实现在 `store.latest_tutor_meta`（T2 加，见那边的代码）：它按 id 倒序
    取第一条 `meta_json LIKE '%"tutor"%'` 的 assistant 消息。没有就返回初始态。
    """
    row = store.latest_tutor_meta(conn, session_id)
    if row is None:
        return TutorState()
    state = TutorState.load(row.get("tutor"))
    state.watermark = int(row.get("message_id") or 0)
    return state


def assert_phase(state: TutorState, action: str) -> None:
    """动作在当前相位不合法就抛。**每个动作进来第一件事**（不对标项目的 assertPhase）。"""
    allowed = PHASE_ACTIONS.get(state.phase, set())
    if action not in allowed:
        raise PhaseError(f"相位 {state.phase} 不接受动作 {action}")


def _append(state: TutorState, kind: str, **fields) -> None:
    event = {"kind": kind, "at": fields.pop("at", None) or ""}
    event.update(fields)
    state.events.append(event)


def last_back_index(state: TutorState) -> int:
    for index in range(len(state.events) - 1, -1, -1):
        if state.events[index].get("kind") == "back":
            return index
    return -1


def effective_events(state: TutorState) -> list[dict]:
    """回退之前的【核查结论】【跳过记录】一律作废（spec M1.6-7 / DSH B5）。

    只按事件顺序切：最后一次 back 之后的事件才算数。回退只**追加** backs，
    不改写历史——历史仍然读得到，只是不参与判定。
    """
    return state.events[last_back_index(state) + 1:]


def verdict_for(state: TutorState, key: str | None = None) -> dict | None:
    key = key or state.step_key
    for event in reversed(effective_events(state)):
        if event.get("kind") == "verify" and event.get("step") == key:
            return event
    return None


def skipped(state: TutorState, key: str | None = None) -> dict | None:
    key = key or state.step_key
    for event in reversed(effective_events(state)):
        if event.get("kind") == "skip" and event.get("step") == key:
            return event
    return None


# ── 动作执行（纯函数：不碰库，落库在 persist） ────────────────────────


def apply_actions(
    state: TutorState,
    actions: list[Action],
    *,
    text: str,
    user_text: str,
    has_images: bool,
    seq: int,
    prereq: dict | None = None,
    cfg: TutorConfig | None = None,
) -> tuple[TutorState, list[str]]:
    """把这一轮的动作作用到状态上，返回 (新状态, 给用户看的提示)。

    `seq` = 这一轮**用户消息**的 id。核查闸门用它判「有没有引用新证据」。
    `prereq` = `prereq_gap()` 的结果（T8）；有前置缺口时 plan 会被改写成两步。
    """
    cfg = cfg or TutorConfig()
    state = copy.deepcopy(state)
    notes: list[str] = []

    # GC26 的机械实现：正文声称了核查结果、却没有 verify 标记 → 本步未核查。
    claims = parse_verify_block(text) is not None
    has_verify = any(a.name == "verify" for a in actions)
    if claims and not has_verify and state.phase in ("WAIT_FEEDBACK", "VERIFY", "NEXT_STEP", "DEGRADED"):
        state.missed_verifies += 1
        notes.append("正文里写了核查结果，但没有落盘——状态机不认，本步不推进。")
        _maybe_degrade(state, notes)

    for action in actions:
        try:
            assert_phase(state, action.name)
        except PhaseError as exc:
            notes.append(str(exc))
            continue
        handler = _HANDLERS.get(action.name)
        if handler is None:
            notes.append(f"未知动作：{action.name}")
            continue
        handler(state, action, text=text, user_text=user_text, has_images=has_images,
                seq=seq, prereq=prereq, cfg=cfg, notes=notes)

    return state, notes


def _handle_pause(state, action, *, notes, seq, **_kw) -> None:
    """暂停**不作废任何证据**（spec M1.6-7）：`paused_phase` 记住原相位，
    `resume` 原样回去。若暂停也作废，它就成了绕过核查的入口（回退才是那个「重做」）。

    零信息失败也不需要这里单独拦：`note_user_turn` 只对
    `WAIT_FEEDBACK` / `DEGRADED` 计失败，暂停后说的「今天到这」不进任何计数。
    """
    if state.phase == "PAUSED":
        notes.append("已经在暂停中")
        return
    state.paused_phase = state.phase
    state.phase = "PAUSED"
    _append(state, "pause", seq=seq)
    notes.append("已暂停。说「继续」就接着走。")


def _handle_resume(state, action, *, notes, seq, **_kw) -> None:
    if state.phase != "PAUSED":
        notes.append("当前没有暂停")
        return
    resumed = state.paused_phase or "WAIT_FEEDBACK"
    state.phase = resumed if resumed in PHASES else "WAIT_FEEDBACK"
    state.paused_phase = None
    _append(state, "resume", seq=seq)
    notes.append("已经从暂停处接着走。")


def _handle_plan(state, action, *, text, seq, prereq, notes, **_kw) -> None:
    block = parse_step_block(text)
    if block is None:
        notes.append("这一步缺【请执行】或【合格标准】，计划没受理。")
        return

    raw_step = (action.args.get("step") or "").strip()
    target = state.current
    # ⚠️ `isdecimal` 而不是 `isdigit`：`'²'.isdigit()` 是 True 而 `int('²')` 抛
    #    ValueError → 整轮 500。`step` 来自模型正文（`@@TUTOR action=plan step=…`）。
    if raw_step.isdecimal():
        requested = max(1, int(raw_step)) - 1
        if requested >= len(state.steps):
            target = len(state.steps)         # 超出已有计划 → 追加为新的一步
        else:
            target = requested

    step = Step(**block)
    # **板块变了、且旧步已经判过（或跳过过）**，才是新的一步。
    #
    # 反例（R38-缺陷 2）：verify 不通过 → plan step=1 把【当前板块】换成 B →
    # 旧实现就地改写 steps[0]，于是 ①板块成了 B 而【合格标准】还锁着 A 的（自相矛盾的步）、
    # ②`A#1` 的核查历史成了孤儿、③同序号换板块还能沿用旧 seq 判重。
    #
    # ⚠️ 但**只看字符串变了就 append 会步膨胀**（复审回归 2）：模型轻微改写板块名
    #    （换元 → 换元法）或漏写【当前板块】（`parse_step_block` 默认「当前」）时，
    #    每次 plan 都开新步 → 实测 2 步变 3 步，而且**标准不再锁**。
    #    判据改成「**有没有核查历史**」而不是「字符串像不像」——
    #    判过/跳过的步才谈得上「这是一个新阶段」；还没判过就只是改了个措辞。
    judged = False
    if target < len(state.steps):
        # ⚠️ 查**要被改写的那一步**（`steps[target]`）的历史，不是 `state.step_key`
        #    （那是 `state.current` 的）。模型显式给 `step=2` 而当前在第 1 步时，
        #    两者是不同的步——用 step_key 会拿错步的历史来判断（复审给的片段用的是
        #    `state.step_key`，只在 target == current 时等价）。
        target_key = f"{state.steps[target].section}#{target + 1}"
        judged = (verdict_for(state, target_key) is not None
                  or skipped(state, target_key) is not None)
    if target < len(state.steps) and state.steps[target].section != step.section and judged:
        target = len(state.steps)          # 追加为新的一步
    # F1：**plan 也是推进**。往前跳时，`current` 到 `target-1` 的每一步都必须有
    # 「通过 / 不通过 / 无法判断」或「跳过」记录。否则模型用 `plan step=N` 就能跳过核查，
    # 而且会把 `missed_verifies` 清零让降级机制失效——「不核查不推进」的承诺被打穿（GC26）。
    # ⚠️ 检查范围含 `state.current` 本身：`plan step=2` 而计划里只有第 1 步时
    #    （target = len(steps) = 1），跳过的正是**当前这一步**。
    if target > state.current:
        blocked = [
            f"{state.steps[i].section}#{i + 1}"
            for i in range(state.current, min(target, len(state.steps)))
            if verdict_for(state, f"{state.steps[i].section}#{i + 1}") is None
            and skipped(state, f"{state.steps[i].section}#{i + 1}") is None
        ]
        if blocked:
            notes.append(f"上一步还没核查（{'、'.join(blocked)}），不能直接跳到第 {target + 1} 步。")
            return
    if target < len(state.steps):
        # 计划受理锁：同一步的【合格标准】只认第一次写进来的那一份。
        frozen = state.steps[target]
        if frozen.standard and frozen.standard != step.standard:
            notes.append("合格标准已锁定，仍按最初那一份核查。")
            step = replace(step, standard=frozen.standard)
        state.steps[target] = step
    else:
        state.steps.append(step)

    state.current = min(target, len(state.steps) - 1)
    goal = (action.args.get("goal") or "").strip()
    # F3：别把 `goal` 写成 == `original_goal`——那会让 `restore_goal` 的
    # 「目标已恢复」守卫（`state.goal != state.original_goal`）**永假**，补完前置不恢复。
    # 模型每轮把同一个 goal 重述一遍就会踩（`goal=学会第一换元法` 而 `original_goal` 正是它）。
    # 补前置期间只有**真的换了目标**才写：「用户回到了原目标」该走恢复路径，不是覆盖。
    if goal and goal != state.goal and goal != state.original_goal:
        state.goal = goal
    _append(state, "plan", seq=seq, step=state.step_key)
    state.phase = "WAIT_FEEDBACK"
    # 走到这里只有两种情况：①没往前跳（原地重报 / 往后）；②往前跳了，但沿途每一步
    # 都已有 verdict 或 skip（上面已校验）。所以这里清零不是「漂移也能清」。
    state.missed_verifies = 0

    if prereq:
        # 前置分支：目标临时改成「补前置」，核查随后记到前置节点上（T8 的 apply_prereq）。
        apply_prereq(state, prereq, seq=seq)
        notes.append(f"这个目标依赖前置「{prereq['title']}」，先去把它补上；补完自动回到原目标。")


def _handle_advance(state, action, *, seq, notes, **_kw) -> None:
    key = state.step_key
    verdict = verdict_for(state, key)
    ok = bool(verdict and norm_verdict(verdict.get("verdict", "")) == "通过") or bool(skipped(state, key))
    if not ok:
        notes.append("上一步还没有「通过」或「跳过」记录，不能推进。")
        return

    if state.current + 1 >= len(state.steps):
        state.phase = "COMPLETE"
        _append(state, "complete", seq=seq)
        notes.append("目标完成。")
        # 前置补完就自动回到原目标（spec M1.6-8）：`advance` 是唯一能把相位推到
        # COMPLETE 的动作，所以恢复必须挂在这里——否则 `restore_goal` 一次都不会被调用，
        # "补完自动恢复"只是 docstring 里的一句话。它自己带 origin 守卫，
        # 不会把 `retarget` 存下的原目标也一起恢复（那是手动换回来的）。
        restore_goal(state)
        return
    state.current += 1
    state.phase = "NEXT_STEP"
    _append(state, "advance", seq=seq, step=state.step_key)


def _handle_skip(state, action, *, seq, notes, **_kw) -> None:
    reason = (action.args.get("reason") or "").strip()
    if not reason:
        notes.append("跳过必须说出口：缺 reason。")
        return
    key = state.step_key
    _append(state, "skip", seq=seq, step=key, reason=reason)
    state.phase = "NEXT_STEP"
    notes.append(f"已跳过这一步（{reason}）。")


def _step_index(key: str) -> int:
    """`换元#2` → 1（0-based）。用于按步清理失败计数。

    认不出序号的 key（`换元` / `换元#` / `换元#二`）一律 -1：
    `_handle_back` 的清理条件是 `>= target`，而 target 恒为非负，
    所以坏 key 永远不会被误清——**宁可少清，不可错清**。
    """
    try:
        return int(str(key).rsplit("#", 1)[1]) - 1
    except (IndexError, ValueError):
        return -1


def _handle_back(state, action, *, seq, notes, **_kw) -> None:
    """只能往回退。**回退之前的核查证据 / 核查结论 / 跳过记录全部作废。**

    作废的实现在 `effective_events`（只取最后一次 back 之后的事件），这里只负责
    挪指针 + 追加一条 back——**历史 events 一个字都不改写**，仍然读得到。
    """
    raw = (action.args.get("step") or "").strip()
    # ⚠️ 必须是 `isdecimal` 而不是 `isdigit`：`'²'.isdigit()` 是 True 而 `int('²')` 抛
    #    `ValueError` → 整轮 500。`step` 来自模型正文（`@@TUTOR action=back step=…`），
    #    模型吐一个上标数字就能把整轮打挂。与 T3-R20 / T6-⑤a 是同一类坏输入。
    if raw.isdecimal():
        target = int(raw) - 1
    else:
        target = state.current - 1
    if target < 0:
        notes.append("已经在第 1 步，退不回去了。")
        return
    if target >= state.current:
        notes.append("只能往回退，不能往前跳。")
        return

    state.current = target
    state.phase = "WAIT_FEEDBACK"
    # 退到的那一步和它之后所有步的失败计数一并清掉——回退是重做，不是失忆，
    # 但也不能让「重做」还背着旧的失败次数直接触发强制出口。
    # ⚠️ 只清 `>= target`：**目标步之前的一律保留**。写成「全清」会让用户
    #    靠回退洗掉阈值；写成「只清目标步」会让第 3 步的失败跟着重做一起算。
    for key in [k for k in state.fails if _step_index(k) >= target]:
        state.fails.pop(key, None)
    # 检索配额同理（T7-C2 / R44）：**回退是重做，不是失忆**。
    # 不清的话，退回去重做时会发现「这一步的检索次数已经用完了」——
    # 而重做本来就是因为他没做对，恰恰最需要重新查资料。
    # ⚠️ 与上面 `fails` 的清理**同一条判据 `>= target`**：目标步之前的一律保留
    #    （写成全清，反复回退就成了无限检索；写成只清目标步，后面几步重做时仍撞上限）。
    #    坏 key（`_step_index` 返回 -1）不会被误清——`>= target` 而 target 恒非负。
    for key in [k for k in state.research if _step_index(k) >= target]:
        state.research.pop(key, None)
    _append(state, "back", seq=seq, to=target + 1)
    notes.append(f"已回到第 {target + 1} 步；这一步之后（含回退前）的核查结论与跳过记录都作废，要重新核。")


# 裁决的保守序：数值越大越保守。**无法判断最保守，通过最激进。**
# 正文与标记打架时取数值大的那个——这道闸存在的意义就是「不许假装通过」。
_VERDICT_RANK = {"通过": 0, "不通过": 1, "无法判断": 2}


def _more_conservative(*verdicts: str) -> str:
    """返回更保守的那个裁决。认不出来的按「无法判断」（最保守）算。"""
    return max(verdicts, key=lambda v: _VERDICT_RANK.get(v, 2)) if verdicts else "无法判断"


def _handle_verify(state, action, *, text, user_text, has_images, seq, notes, **_kw) -> None:
    """落盘一次核查结论。**四条硬前置全在这里**（spec M1.6-5 / DSH B3）。

    这四条是「不许假装通过」的物理实现。对标项目的实测：
    5 个会话里应该核查的只核查了 1 次——所以这道闸必须硬。

    **顺序就是优先级**，改动顺序等于改产品语义：
      1. 正文没有【核查结果】段 → 不受理（连落盘都没有，谈不上判断）
      2. `evidence=none` → 只能「无法判断」（这一步本来就没有可核查的东西）
      3. 声称完成（`claims_done`）+ 没图 → 不能「通过」（他说做完了，但什么都没拿出来）
      4a. 一条用户消息只落一次判定（同一轮里第二份判定不认）
      4b. 同一步重复核查 → 必须引用**更新的**证据（`seq` 更大）

    另：**正文与标记打架时取更保守的那个**（无法判断 > 不通过 > 通过），
    在进入上面 2/3/4 之前就把 verdict 定下来。

    **前置 3 的判据是 `claims_done`（声称完成），不是 `is_no_info`（零信息求助）。**
    两个判据对应两件事，**不许合并**：
      `is_no_info`  = 零信息**求助**（不行 / 不会 / 没反应）→ 计入失败计数（M1.6-6）
      `claims_done` = **声称完成**（做完了 / 好了 / 搞定了）→ 只是「他没贴东西」，不计失败
    合并会让「做完了」被错记成一次**失败**——他没说失败，他说自己做成了。
    （历史：本函数曾用 `is_no_info` 当判据，而它不含「做完了」，于是这道闸在
    真实对话里从不响；见 task-6-report.md §8。）

    **裁决冲突取保守**：正文与标记打架时取「无法判断 > 不通过 > 通过」里更保守的一侧。

    **`evidence` 白名单**：只有 `user` / `none` 合法，**缺省与乱写一律 `none`**——
    「说通过却没说依据」就是没依据，不是「有用户工质」。
    """
    block = parse_verify_block(text)
    if block is None:
        # 硬前置 1：标记说要核查，正文却没有【核查结果】段
        notes.append("正文里没有【核查结果】，这次判定不落盘，本步不算核查。")
        state.missed_verifies += 1
        _maybe_degrade(state, notes)
        return

    # 正文与标记打架 → **取更保守的那个**（无法判断 > 不通过 > 通过）。
    # 这道闸存在的意义就是「不许假装通过」；两边打架时相信更悲观的那一侧。
    # ⚠️ 标记**没给** verdict 不算「打架」：`norm_verdict("")` 是「无法判断」，
    #    若拿它参与比较，所有「verdict 只写在正文里」的正常回合都会被降级。
    block_verdict = norm_verdict(block["verdict"])
    marker_raw = (action.args.get("verdict") or "").strip()
    marker_verdict = norm_verdict(marker_raw)
    if marker_raw and marker_verdict != block_verdict:
        notes.append("正文与标记的裁决不一致，按更保守的那个判。")
        verdict = _more_conservative(block_verdict, marker_verdict)
    else:
        verdict = block_verdict

    # evidence 白名单：**只有 user / none 合法，缺省与乱写一律 none**。
    # 旧实现是 `or "user"` —— 模型漏写 evidence 就等于「有用户工质」，前置 2 永远不触发。
    # 「模型说通过但没说依据」就是**没依据**，不是「有用户工质」。
    evidence = (action.args.get("evidence") or "").strip().lower()
    if evidence not in ("user", "none"):
        evidence = "none"
    key = state.step_key

    # 硬前置 2：证据来源是 none → 这一步本来就没有可核查的东西。
    # spec 说「判通过/不通过都拒」，所以「不通过」也一并改判。
    # **为什么改判之后不记失败**（不是漏写）：`evidence=none` 意味着这一步**根本没有可核查
    # 的对象**，判「不通过」等于说「你没做对」——那是替一个没被检查过的步骤记账。
    # spec A2「宁可漏判不可误伤」：多问一句的代价是模型再问一句；错记一次失败的代价是
    # 阈值提前到达、用户被推去「跳过 / 换目标」。改判为「无法判断」后自然走 DEGRADED，不记失败。
    if evidence == "none" and verdict != "无法判断":
        notes.append("本步没有可核查的证据（evidence=none），只能判「无法判断」。")
        verdict = "无法判断"

    # 硬前置 3：他说做完了，但这一轮什么都没贴。
    # ⚠️ 判据是 `claims_done`（声称完成）而**不是** `is_no_info`（零信息求助）——
    #    后者不含「做完了」，用它会漏掉最常见的场景（学生打完「做完了」就点了发送）。
    #    两个判据对应两件事，谁合并谁就把「做完了」错记成一次失败（见 CLAIM_DONE 段注释）。
    #    带图不算「什么都没贴」：`has_images` 由调用方给（`note_user_turn` 的坑二同理）。
    if verdict == "通过" and not has_images and claims_done(user_text):
        notes.append("他只说了「做完了」而没贴任何东西，不能判通过。先要东西。")
        verdict = "无法判断"

    # 硬前置 4a：**一条用户消息只落一次判定**。
    # `seq` 是本轮**用户消息的 id**——同一条 user 消息不可能承载两份「新证据」。
    # 挡的是「一轮里模型先判不通过、再 plan 换板块、又判通过」这种一次吸入多条
    # 判定的形态（R38-缺陷 2 的实测场景）：换板块后新步没有旧结论，逐 step 的规则
    # 挡不住它，但「同一条 user 消息」这个更粗的粒度挡得住。
    #
    # ⚠️ **扫全部 `state.events`，不走 `effective_events`**（复审回归 3）：
    #    这是一条**物理约束**（同一条 user 消息只有一份内容），与「回退作废旧结论」无关。
    #    走 effective_events 的话，`verify 不通过 → back → verify 通过` 用同一个 seq
    #    能落两份——回退把前一条切掉了，可它明明属于同一条用户消息。
    #
    # ⚠️ 也不能用「全局最后一条 verify 的 seq」代替 4b 的逐 step 比较：
    #    回退后重判第 1 步时，全局最后一条是第 2 步的（seq 更大），会把它误拒——⑤b 钉住。
    same_turn = [e for e in state.events
                 if e.get("kind") == "verify" and _safe_int(e.get("seq"), 0) == seq]
    if same_turn:
        notes.append("一条消息里只能落一次判定，这一轮的第二次不认。")
        return

    # 硬前置 4b：同一步重复核查必须引用**更新的**证据（`seq` 更大）。
    # `prev` 走 `effective_events`：回退之后的旧结论已作废 → 返回 None → 允许重判
    # （回退本来就是为了「重新核」）。所以这条闸不能绕过 `back`，也不会被 `back` 卡死。
    # ⚠️ `_safe_int` 而不是裸 `int()`：`events` 来自 message.meta_json（历史数据），
    #    一个 `"seq": "第三"` 就会让每次核查 500（T3-R20 为同一原因加的兜底）。
    # ⚠️ 是 `<` 而不是 `<=`：`seq == prev.seq`（同一 step、同一轮）已被 4a 100% 拦住，
    #    等号分支**不可达**。实测把 `<=` 改成 `<` 全绿（rc=0 FAIL=0）——那是死守卫，
    #    按本项目政策删掉，而不是留着当「纵深防御」（同一层检查的重复不是第二层）。
    prev = verdict_for(state, key)
    if prev is not None and seq < _safe_int(prev.get("seq"), 0):
        notes.append("同一步重复核查必须基于这一轮新给的东西，不能凭记忆重判。")
        return

    _append(state, "verify", seq=seq, step=key, verdict=verdict,
            evidence=evidence, reason=block["reason"][:400],
            # F2：记下**判的那一刻**在哪一步 / 哪个节点。`persist` 读的是这条事件而不是
            # 最终 `state.node_id`——同一批里 `advance` 会触发 `restore_goal` 把节点切回
            # 原节点，用最终值会让前置步的「通过」记到原节点上，前置节点永远攒不到「判过」，
            # R66 修的假缺口就从侧门回来了。
            node_id=state.node_id)
    state.missed_verifies = 0

    if verdict == "无法判断":
        state.phase = "DEGRADED"
        state.degraded_reason = "无法判断"
        notes.append("这一步没法直接判断，下一轮换成提问或让你自检。")
    elif verdict == "通过":
        state.phase = "VERIFY"
        notes.append("本步通过。")
    else:
        state.phase = "WAIT_FEEDBACK"
        state.fails[key] = state.fail_count(key) + 1
        notes.append("本步没过。")


def _maybe_degrade(state: TutorState, notes: list[str]) -> None:
    """连续两轮该判定却漏标记 → 降级为只讲解不核查，并如实告知（spec §6.7.6 风险表）。"""
    if state.missed_verifies >= 2 and state.phase != "DEGRADED":
        state.phase = "DEGRADED"
        state.degraded_reason = "漏标记"
        notes.append("连续两轮没有落盘判定，已降级为只讲解、不核查。修好后说一声恢复。")


_HANDLERS = {
    "plan": _handle_plan,
    "advance": _handle_advance,
    "skip": _handle_skip,
    "back": _handle_back,
    "verify": _handle_verify,
    "pause": _handle_pause,
    "resume": _handle_resume,
}


# ── 脱敏与检索预算（spec M1.6-9） ───────────────────────────────────
#
# `redact()` 是**发出去之前的最后一道门**：检索词要出本机，收据要进页面/导出。
# 口径是「宁多勿少」——多换掉一个想换回来的东西，成本是搜索差一点；
# 少换掉一个本地路径或 key，成本是它跟着请求离开这台机器。
#
# ⚠️ 边界（**不用 `\b`**，见下面的 `_LEFT` / `_RIGHT`）：
#
# `\b` 是 **Unicode 词界**，而中文字符在 Python 3 的 `re` 里算 word char。
# 所以 `key是sk-…别外传` 里 `sk-` 左右两边都是「词字符」——**没有词界**，
# 整条漏脱。而中文对话里**不加空格**才是常态（学生贴报错、贴配置都不会先敲空格）：
#
#   'key是sk-abcdefghijklmnopqrstuvwxyz123456别外传'      → 旧实现 hits=0  ← 完全漏脱
#   '我的key sk-abcdefghijklmnopqrstuvwxyz123456 别外传'  → 旧实现 hits=1  ← 有空格才对
#
# 脱敏是「发出去之前的最后一道门」，**中文场景完全失效**等于这道门不存在。
# 改用 **ASCII 侧环视**：只看紧邻的是不是 ASCII 词字符，中文/空格/标点/行首行尾一律放行。
_LEFT = r"(?<![A-Za-z0-9_])"     # 前面不是 ASCII 词字符（中文/空格/行首都满足）
_RIGHT = r"(?![A-Za-z0-9_])"     # 后面不是 ASCII 词字符

# ⚠️ 仍然已知、**未修**的边界（见 task-9-report.md §6）：
#   1. JSON 转义的双反斜杠路径（`C:\\\\Users\\\\x`）只切掉前半段，尾部仍泄漏；
#   2. 带空格的 Windows 路径（`C:\Program Files\a.py`）只脱到空格为止。
#   两条要改路径正则的**中间**模式（不是边界），会改变误伤面，留给 T12 裁。

REDACT_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    # Windows 路径：C:\Users\x\a.py
    (re.compile(r"[A-Za-z]:\\(?:[^\\\s\"'<>|，。、；：,;:@]+\\)*[^\\\s\"'<>|，。、；：,;:@]*"), "[路径]"),
    # UNC：\\server\share
    (re.compile(r"\\\\[^\s\"'<>|\\，。、；：,;:/@]+(?:\\[^\s\"'<>|\\，。、；：,;:/@]+)+"), "[路径]"),
    # 附件 id（32 位以上 hex）
    (re.compile(_LEFT + r"[0-9a-f]{32,}" + _RIGHT), "[附件]"),
    # OpenAI 风格 key
    (re.compile(_LEFT + r"sk-[A-Za-z0-9_-]{20,}" + _RIGHT), "[密钥]"),
    # GitHub token
    (re.compile(_LEFT + r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}" + _RIGHT), "[密钥]"),
    # AWS access key
    (re.compile(_LEFT + r"AKIA[0-9A-Z]{16}" + _RIGHT), "[密钥]"),
    # Slack token
    (re.compile(_LEFT + r"xox[baprs]-[A-Za-z0-9-]{10,}" + _RIGHT), "[密钥]"),
    # 邮箱。⚠️ 尾部**不能**用 `[^\s@<>"']`：那是「非空白」的贪婪匹配，
    # `邮箱someone@example.com发我` 会把「发我」一起吞成 `[邮箱]`——脱敏误伤正文，
    # 而正文是给学生看的。域名只认 ASCII 字母数字与点，TLD 至少两位字母。
    (re.compile(_LEFT + r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}" + _RIGHT), "[邮箱]"),
    # 私钥块标记
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "[私钥]"),
)


def redact(text: str) -> tuple[str, int]:
    """把高置信度的敏感串换掉，返回 (脱敏后, 替换次数)。

    8 条 + 私钥标记 = 覆盖实际会漏的那几类。真发出去之前过一遍。

    返回**计数**而不是布尔：调用方要把它记进事件（「这次出境换了 N 处」），
    收据页也要显示（T10 的「脱敏 N 处」）。第 9 条（私钥）与第 8 条（邮箱）
    都是替换成同一个标签的「一类」，所以标签只有五种。
    """
    out = text or ""
    count = 0
    for pattern, replacement in REDACT_PATTERNS:
        out, hits = pattern.subn(replacement, out)
        count += hits
    return out, count


def research_budget_left(state: TutorState, cfg: TutorConfig) -> int:
    """本步还剩几次检索。**不会返回负数**（用超了也钳到 0）。"""
    used = state.research.get(state.step_key, 0)
    return max(0, int(cfg.research_per_step) - used)


def _handle_research(state, action, *, seq, cfg, notes, **_kw) -> None:
    """检索记账。**第 N+1 次在联网之前就拒绝**（否则拒绝也白烧一次请求）。

    M1.6 不接真实搜索：接口与预算先立稳，模型自己知道的就答、不确定就说不确定。

    三件事的顺序**就是语义**，改顺序等于改产品：
      1. 没有检索词 → 直接打回（不耗预算：这不是一次检索，是一次漏参数）
      2. 预算用完 → 直接打回（**在 `redact()` 之前**——拒绝必须是零成本的，
         否则真接上搜索之后，被拒的那次也已经在准备阶段付过钱了）
      3. 记账 → 脱敏 → 落事件

    **先脱敏再截断**（`redact` 在 `[:120]` 之前）：反过来的话，跨过 120 边界的
    key 会被切成半截再交给正则，正则就认不出来了——半截 key 照样出境。

    **失败不自动降级**（spec B12 / v0.3.1）：这里没有一行代码碰 `phase` /
    `fails` / `degraded_reason`。检索失败只该记一条；要不要把整步判成
    「无法判断」是**核查**的事，一次无关检索失败不许替用户把整步旁路掉。
    """
    query = (action.args.get("query") or "").strip()
    if not query:
        notes.append("检索要给检索词。")
        return
    key = state.step_key
    used = state.research.get(key, 0)
    if used >= cfg.research_per_step:
        notes.append(f"本步检索已用完（{used}/{cfg.research_per_step}），请用已知信息或让他自己核实。")
        return
    state.research[key] = used + 1
    clean, hits = redact(query)
    _append(state, "research", seq=seq, step=key, query=clean[:120], redacted=hits)
    notes.append("本版本没有联网检索能力：先按已知答，不确定就直说不确定，并给出可核对的办法。")


# **必须注册**（R44）：`PHASE_ACTIONS` 里放行了 `research`，但 `_HANDLERS.get()`
# 返回 None 时 `apply_actions` 只往 notes 里塞一句「未知动作」——动作被**静默丢弃**，
# 预算计数、事件、提示全都不发生。相位门放行 + 没有 handler = 功能在测试层面不存在
# （T7 第五段测到的拒绝来自相位门，不是这里）。
_HANDLERS["research"] = _handle_research


# ── 零信息反馈判据（spec M1.6-6；纯 Python，零模型调用） ──────────────

NO_INFO_EXACT = frozenset({
    "不行", "不行啊", "还是不行", "仍然不行", "还是不行啊",
    "不对", "还是不对", "不好", "还是不好",
    "没好", "还是没好", "没反应", "没变化", "没变", "没用", "没有",
    "没成功", "不成功", "失败", "还是失败", "不行不行",
    "不会", "不会做", "看不懂", "不知道", "不清楚",
    "找不到", "没找到", "还是不会", "不会写", "做不出来", "推不出来",
})
NO_INFO_PREFIX = (
    "不行", "不对", "不好", "还是不行", "还是不对", "还是没好",
    "没反应", "没成功", "不会",
)
NO_INFO_PUNCT = "。，、！？!?,.;；:：…~～ \t\r\n　\"'“”‘’()（）[]【】"


def normalize_reply(text: str) -> str:
    """去空白 + 常见标点。不改大小写——中文没有大小写。"""
    return (text or "").strip().strip(NO_INFO_PUNCT).replace(" ", "").replace("\t", "")


def is_no_info(text: str) -> bool:
    """「这句话里有没有可核对的信息」。

    坑一：长回复一律不算——长回复里通常有现象可核对。
    坑三的载体（一轮只计一次）不在这里，在 `note_user_turn`。
    坑二（带附件不算）也不在这里：它需要知道这一轮有没有图，只有调用方知道。
    """
    norm = normalize_reply(text)
    if norm == "":
        return True
    if len(norm) > 12:
        return False
    if norm in NO_INFO_EXACT:
        return True
    return any(norm.startswith(prefix) and len(norm) <= 8 for prefix in NO_INFO_PREFIX)


# ── 「声称完成」判据（M1.6-5 硬前置 3 的专用判据） ────────────────────
#
# 与 `is_no_info` 是**两件事**：
#   is_no_info     = 「零信息**求助**」（不行 / 不会 / 没反应）→ 计入失败计数（M1.6-6）
#   claims_done    = 「**声称完成**」（做完了 / 好了 / 搞定了）→ 只是「他没贴东西」，不计失败
# 混用会让「做完了」被记成一次失败，那是错的：他没说自己失败，他说自己做成了。
#
# 为什么必须拆（2026-11-25 实测）：`is_no_info("做完了")` 是 False——它的词表是
# **求助**词，而 spec M1.6-5 行 3 说的是**申报完成**。旧实现拿前者当后者用，
# 于是「学生打完『做完了』就点发送」这个**最常见的反馈**永远进不了前置 3，
# spec 写死的那道闸在真实对话里从不响。
# 完成语素：出现在**句尾**才算「声称完成」的候选
_DONE_MARKERS = (
    "做完了", "做完了啊", "完成了", "好了", "好啦", "搞定", "搞定了", "搞定啦",
    "弄好了", "弄完了", "完事了", "写完了", "算出来了", "做出来了", "看完了",
    "看好了", "改好了", "修好了", "做好了", "对了", "行了", "可以了",
)
# ⚠️ **裸「好」故意不在表里**：它更常是「好，我这就去做」（答应开始），不是「我做完了」。
#    放进来会把「好」判成声称完成（而且「你好」剥完剩「你」也是 filler → 误判 True）。
#    要判「做完了」有「好了 / 好啦 / 做好了」，不需要裸「好」。
# 按长度降序试：必须先试长的。否则「做好了」先命中「好了」、剩下孤零零一个
# 「做」被判成「带内容」→ 漏判（R38 给的片段正是栽在这里，实测 '做好了' → False）。
_DONE_MARKERS_BY_LEN = tuple(sorted(_DONE_MARKERS, key=len, reverse=True))
# 只有这些东西时，剥完什么都不剩 → 真的是「什么都没贴」
_FILLER = frozenset("我你他的了啊啦呀吧呢哦嗯哈，。！？!?、~～ 　\t")

# **无信息修饰词**：它们修饰程度/时间/语气，**不携带任何可核对的现象**。
# 漏了这张表，`'都做完了'/'已经做完了'/'差不多做完了'` 都会被剥成
# 「剩一个『都』」→ 判成「带内容」→ 闸门在**最常见的口语**上失效
# （复审回归 1，实测 9 条 False）。
# ⚠️ 只剥**句首/句尾的连续段**：`'我做完了第一步'` 里「第一步」在中间，剥不掉 → 仍算带内容。
#    在句子中间随便删词会把「都做完了第一步」这类真正的带内容句误判成空。
_NO_INFO_MODIFIERS = (
    "差不多", "基本上", "基本", "大概", "大约", "算是", "应该是",
    "都", "全", "已经", "刚", "刚才", "刚刚", "终于", "总算",
    "应该", "可能", "好像", "似乎", "真的", "确实",
)
_NO_INFO_MODIFIERS_BY_LEN = tuple(sorted(_NO_INFO_MODIFIERS, key=len, reverse=True))

# 表情不是正文内容：「做完了👍」是「什么都没贴」，不是「贴了东西」。
# `_FILLER` 是 frozenset 逐字符判，放不进多字节 emoji，所以在归一化阶段先剔掉。
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF"
    "\U0000FE0F\U0000200D\U00002B00-\U00002BFF\U00002190-\U000021FF\U00003030\U0000303D]"
)


def _strip_emoji(text: str) -> str:
    """剔掉 emoji / 变体选择符 / 零宽连接符。它们不是「内容」。"""
    return _EMOJI_RE.sub("", text or "")


def claims_done(text: str) -> bool:
    """他是不是在**声称这一步做完了**（且没带任何内容）。

    判据**不是「多短」，而是「剥掉完成语素和语气词之后还剩不剩东西」**：

      「做完了」        → 剥完什么都不剩 → True（确实什么都没贴）
      「du=dx 写完了」  → 剥完还剩 "du=dx" → False（带内容，不许拦）
      「x=2 算出来了」  → 剥完还剩 "x=2"   → False

    长度切不开这两件事：`du=dx 写完了` 7 字带内容，`做好了` 3 字没带。
    （这是 R38 的根因：初版用「后缀 + ≤8 字」，两个方向都错——既漏判「做好了」
    这类 3 字说法，又误判「du=dx 写完了」这类 7 字带内容的。）

    带图由调用方另行判断（`has_images`）；长句（>24 字）一律 False，
    因为长句里通常有可核对的现象。
    """
    norm = _strip_emoji(normalize_reply(text))
    if not norm or len(norm) > 24:
        return False

    rest = norm
    hit = False
    changed = True
    while changed:
        changed = False
        # ① 先试完成语素（按长度降序）
        for marker in _DONE_MARKERS_BY_LEN:
            if rest.endswith(marker):
                rest = rest[: -len(marker)]
                hit = True
                changed = True
                break
        if changed:
            continue
        # ② 再试**句尾单个语气词**：`做完了呢` / `好了啊` 的尾字挡着 marker 匹配。
        #    试 marker **之前**不能这么做（会把 `做完了` 的「了」先剥掉）。
        if rest and rest[-1] in _FILLER:
            rest = rest[:-1]
            changed = True
            continue
        # ③ 最后试句尾修饰词（`都做完了` 剥完剩「都」）
        for modifier in _NO_INFO_MODIFIERS_BY_LEN:
            if rest.endswith(modifier):
                rest = rest[: -len(modifier)]
                changed = True
                break
    if not hit:
        return False
    # 剥完还剩东西，说明他其实给了内容（「我」这类人称是语气，不算内容）
    return all(ch in _FILLER for ch in rest)


def note_user_turn(state: TutorState, text: str, *, has_images: bool = False) -> TutorState:
    """用户说话那一刻的状态变更（在任何动作执行之前）。

    只做两件事：认领上一轮的「待认领零信息」（一轮只计一次），
    再判这一轮是不是零信息——是就计一次失败并留下待认领标记。

    坑二：**带附件不算零信息**。他按【请反馈】只回一张图，不是「没有信息」。
    """
    state = copy.deepcopy(state)
    if state.phase not in ("WAIT_FEEDBACK", "DEGRADED"):
        return state
    if has_images:
        return state
    key = state.step_key
    # 上一轮的零信息已经被这一轮「认领」——它已经计过一次，不再叠加
    state.pending_no_info_at = None
    if is_no_info(text):
        state.fails[key] = state.fail_count(key) + 1
        state.pending_no_info_at = key
        _append(state, "no_info", step=key)
    return state


# ── 状态块（GC27：拼进 user 消息，绝不进 system） ─────────────────────

# 裁剪顺序：越小越先被裁（spec §6.7 M1.6-4 的固定优先级）。
# **「永不裁」的唯一机制就是「标签不在这里」**——`render_state` 只按这张表删行。
# 想保护某一行：给它一个**不在 TRIM_ORDER 里**的标签。
# （这里曾有一个 NEVER_TRIM 常量，`render_state` 从没读过它——是只会骗后来人的装饰。
#  复审指出后已删除，别再把它加回来。）
TRIM_ORDER = ("research", "back", "skip", "evidence", "prereq")


def _state_lines(state: TutorState, cfg: TutorConfig) -> list[tuple[str, str]]:
    """(优先级标签, 文本)。标签用于裁剪排序；标签**不在 TRIM_ORDER** 里的行永不裁。"""
    lines: list[tuple[str, str]] = []
    total = state.total or 1
    step = state.step

    head = f"【当前板块】{step.section if step and step.section else '当前'}（第 {state.current + 1}/{total} 步）"
    fails = state.fail_count()
    if fails:
        head += f" · 本步失败 {fails} 次"
    lines.append(("state", head))

    # 当前目标：**必须渲染**。`retarget` 一键出口只改 `state.goal`，若状态块不写它，
    # 模型在下一轮就看不到新目标（只能从 assistant 历史里猜），而【原目标】那行还挂着旧的
    # ——权威状态与历史互相矛盾，正是 D7「依据必须描述结果」的反面。
    # 放在 step 之前；标签 `goal` **不在 TRIM_ORDER 里** → 预算再紧也不会被裁。
    if state.goal:
        lines.append(("goal", f"【当前目标】{state.goal}"))
    if state.original_goal:
        lines.append(("prereq", f"【原目标】{state.original_goal}（补完前置自动恢复）"))
    if step:
        if step.goal:
            lines.append(("step", f"【本步目标】{step.goal}"))
        if step.action:
            lines.append(("action", f"【请执行】\n{step.action}"))
        if step.standard:
            lines.append(("standard", f"【合格标准】{step.standard}"))

    verdict = verdict_for(state)
    if verdict:
        lines.append(("verdict", f"【核查结论】{verdict.get('verdict')}（第 {state.current + 1} 步已落盘）"))
    elif state.phase in ("WAIT_FEEDBACK", "DEGRADED"):
        lines.append(("verdict", "【核查结论】还没有落盘结论——判定必须用 @@TUTOR action=verify，正文里写不算"))

    if state.phase == "DEGRADED":
        reason = state.degraded_reason or "无法判断"
        lines.append(("warn", f"【降级】{reason}：只能讲解或提问，不要硬判通过"))
    if state.phase == "PAUSED":
        lines.append(("warn", "【已暂停】除 resume 外不接受任何动作，不要继续讲课"))
    if fails >= cfg.failure_threshold:
        lines.append((
            "force",
            f"【强制出口】本步已在失败阈值上（{fails}/{cfg.failure_threshold}）。"
            "必须给一个明确出口，三选一：跳过这一步继续 / 暂停并保存进度 / 换个目标。"
            "不许无限期重复追问同一件事。",
        ))
    if state.pending_no_info_at:
        lines.append(("evidence", "【上一轮】用户只回了不含信息的话，已计一次失败"))
    backs = [e for e in state.events if e.get("kind") == "back"]
    if backs:
        lines.append(("back", f"【回退记录】已回退 {len(backs)} 次，回退前的结论作废"))
    skips = [e for e in state.events if e.get("kind") == "skip"]
    if skips:
        names = "；".join(f"第 {e.get('step')} 步（{e.get('reason')}）" for e in skips[:3])
        lines.append(("skip", f"【跳过提醒】{names}——相关步骤里要提醒可能受影响"))
    used = state.research.get(state.step_key, 0)
    if used:
        lines.append(("research", f"【检索缓存】本步已检索 {used}/{cfg.research_per_step} 次"))
    return lines


def render_state(state: TutorState, cfg: TutorConfig | None = None) -> str:
    """渲染每轮注入的状态块。

    **不进 system**（GC27）：它每轮都变，进 system 就每轮破缓存（GC5，价差 50 倍）。
    预算 300–600 字符；超了按 TRIM_ORDER 从尾部整行删，关键行永不裁。
    如果关键行本身就超预算 → 宁可超，也不丢当前步骤（对标项目的刻意优先级）。
    """
    cfg = cfg or TutorConfig()
    lines = _state_lines(state, cfg)
    budget = max(300, int(cfg.state_budget))

    def render(items: list[tuple[str, str]]) -> str:
        return "\n".join(text for _, text in items)

    if len(render(lines)) <= budget:
        return render(lines)

    for tag in TRIM_ORDER:
        # ⚠️ 每一轮外层开始前先看总量：内层可能已经删够了。
        #    brief 的循环少了这一句 → 删完 research 之后仍会继续把 skip / evidence
        #    也删掉（实测 602 字符、只删 research 就到 584，结果那两行也被裁）。
        #    「只裁到够用」是这里的全部意义。
        if len(render(lines)) <= budget:
            break
        for index in range(len(lines) - 1, -1, -1):
            if lines[index][0] != tag:
                continue
            candidate = lines[:index] + lines[index + 1:]
            if len(render(candidate)) <= budget:
                lines = candidate
                break
            lines = candidate  # 删掉再看下一条同类
    return render(lines)


# ── 落库：evidence 由服务端写，不靠模型上报 ───────────────────────────

_EVIDENCE_KIND = {"verify": "tutor_verify", "skip": "tutor_skip", "attempt": "tutor_attempt"}

# detail 的字节上限。`receipt.py` 用 `json.loads` 读它，**截断落在 JSON 字符串中间
# 就是一条静默丢数据的路**：解析抛错 → 回落 `{}` → 学习记录里「步骤：原因」整条消失。
# 这个长度是给「先裁字段、再序列化」用的上限，不是给切片用的刀口。
_DETAIL_LIMIT = 500


def _event_detail(event: dict, limit: int = _DETAIL_LIMIT) -> str:
    """把一条事件压成 `evidence.detail` 字符串。**输出永远是合法 JSON。**

    ⚠️ **不能 `json.dumps(...)[:limit]`**。那是在已序列化的字符串上切，
    切点落在某个值中间时 `json.loads` 必然抛 `JSONDecodeError`，而唯一的消费者
    `receipt.py:114` 是 `except Exception → detail = {}` —— 不报错、不留痕，
    学习记录里那条整段消失。这是「静默丢数据」，比任何 500 都难查。

    **为什么只裁 `reason` 不够**（终审补的 F5）：`step` 是模型写的【当前板块】，
    长度同样不受控。实测 `step` 写成 200 个汉字 = 600 字节，光它一个就超上限；
    只裁 `reason` 的实现在 `reason` 用完的那一刻 `break`，照样超。
    所以裁剪是**逐轮、砍当前贡献最大的那个字段**，直到放得下。

    **裁剪量的取法是「只砍超出部分」**，不是「先无脑封顶到某个长度」：
    一个字段本来没撑破预算就不该被动——比如 `step` 只有 4 个字而 `reason` 是 400 字，
    这时候整条是 506 字节，只需要从 `reason` 砍掉 6 字节；把 `reason` 一刀封到
    200 字节等于凭白丢掉一半内容，而学习记录里显示的就是它。

    最终仍超限时（`limit` 小到连短标量都放不下）**返回合法 JSON 而不是继续强裁**：
    唯一的硬不变式是「输出可被 `json.loads` 读回来」，长度是次要约束。
    """
    payload = {k: v for k, v in event.items() if k not in ("at", "node_id")}
    # 只裁这两个自由文本字段。其余（kind/verdict/evidence/seq）是短标量与固定枚举，
    # 裁了就改变语义——`verdict` 被截成「不通」会让收据把判过读成没过。
    TRIM_FIELDS = ("reason", "step")

    def dump() -> str:
        return json.dumps(payload, ensure_ascii=False)

    def size() -> int:
        return len(dump().encode("utf-8"))

    if size() <= limit:
        return dump()          # 放得下就原样返回，一个字节都不动

    while size() > limit:
        candidates = [
            (len(payload[key].encode("utf-8")), key)
            for key in TRIM_FIELDS
            if isinstance(payload.get(key), str) and payload[key]
        ]
        if not candidates:
            break              # 只剩短标量，裁不动了（返回的仍是合法 JSON）
        current_bytes, key = max(candidates)
        excess = size() - limit
        # 只砍「超出量」+ 8 字节余量（`json.dumps` 可能给引号/反斜杠加转义）。
        # 下限取 0（`_truncate_bytes` 对 0 返回空串）。
        target = max(0, current_bytes - excess - 8)
        payload[key] = _truncate_bytes(payload[key], target)
    return dump()


def _truncate_bytes(text: str, limit: int) -> str:
    """按 UTF-8 字节截断，**不切断多字节字符**。

    直接 `text.encode()[:limit].decode()` 会在切断汉字时抛 `UnicodeDecodeError`
    （`errors="ignore"` 版能吞掉，但把「正好边界上的半个字」变成静默改变长度）。
    这里按字符退让，保证返回的是原字符串的前缀。
    """
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    out = []
    used = 0
    for char in text:
        width = len(char.encode("utf-8"))
        if used + width > limit:
            break
        out.append(char)
        used += width
    return "".join(out)


def persist(conn, state: TutorState, *, session_id: int, message_id: int | None = None) -> int:
    """把 `events[persisted:]` 里该进 evidence 的写成行，返回写了几条。

    只认 agent 侧的事件（verify / skip / attempt）；plan/advance/back/pause 是编排
    动作，不是证据。**幂等**：靠 state.persisted 水位，同一条事件写不进第二次。

    **逐条写成功之后才推进水位**（`state.persisted` 跟着 `index` 走）：
    先推进再写，写行时抛错会把那批事件永久标记成已写，证据就静默丢了
    （回退/重试也补不回来）；末尾一次性推进也不行——第二条抛错时第一条已经落库，
    水位却停着，下一轮会把第一条再写一遍。
    调用方的顺序因此必须是「落 assistant 消息 → persist → 把推进过的状态 dump 进 meta」；
    写成「先 dump 再 persist」的话 meta 里是旧水位，下一轮 fold 会重写一遍
    （实测 3 轮 = 2 行 evidence）。
    """
    written = 0
    index = state.persisted
    while index < len(state.events):
        event = state.events[index]
        index += 1
        kind = _EVIDENCE_KIND.get(str(event.get("kind") or ""))
        if kind is None:
            state.persisted = index   # 编排动作不是证据，但水位也要越过它
            continue
        verdict = norm_verdict(event.get("verdict", "")) if event.get("kind") == "verify" else ""
        if event.get("kind") == "verify":
            grade = 1.0 if verdict == "通过" else (0.0 if verdict == "不通过" else None)
            grade_kind = "binary" if grade is not None else "none"
        else:
            grade = 0.0
            grade_kind = "binary"
        store.add_evidence(
            conn,
            kind,
            session_id=session_id,
            message_id=message_id,
            # 核查必须落到知识点上：M2/前置分支按 node_id 查「这个节点判过没有」。
            # 少了它，「判过没有」只能按学科统计——一次通过就把全科缺口永久抹掉。
            # F2：优先用**事件自己记的** node_id（判的那一刻在哪一步/哪个节点）。
            # 同一批里 `advance → restore_goal` 已把 `state.node_id` 切回原节点，
            # 用最终值会让前置步的「通过」记到原节点上。旧事件没有这个键 → 回落状态值。
            node_id=event.get("node_id", state.node_id),
            grade=grade,
            grade_kind=grade_kind,
            detail=_event_detail(event),
            source="ai",
        )
        state.persisted = index   # 这一条真的写进去了，水位才越过它
        written += 1
    return written


# ── 强制出口一键直达（spec §6.7.6：阈值到达时必须主动给出，跳过是合法出口） ──

# 允许用户一键执行的出口。**其余动作一律拒绝**：
# 判定（verify）与推进（advance/back）必须由模型落盘（GC26），
# 用户点按钮也不能绕过——这是这台机器「不漂移」的根基。
#
# ⚠️ resume 必须在这里。PAUSED 相位**除 resume 外拒绝一切动作**，
#    若 resume 没有一键入口，用户只能打字让模型输出 `@@TUTOR action=resume`：
#    模型一漏标记，用户就永久卡死，没有任何按钮能出来。
#    而暂停的全部用途就是「先放一下，回头继续」——最需要一键的偏偏是它（D1）。
USER_ESCAPES = ("skip", "pause", "resume", "retarget")

# 拒绝时给用户看的名字（和阶段的读法一致，别直接 join 元组给用户看）。
_ESCAPE_LABELS = {"skip": "跳过", "pause": "暂停", "resume": "继续", "retarget": "换目标"}


class EscapeError(ValueError):
    """用户发起的出口不合法（动作不对 / 相位不对 / 缺参数）。"""


def user_escape(
    state: TutorState,
    action: str,
    *,
    reason: str = "",
    goal: str = "",
    seq: int = 0,
    cfg: TutorConfig | None = None,
) -> tuple[TutorState, str]:
    """用户点按钮那一刻的出口。返回 (新状态, 给人看的一行话)。

    与模型走**同一套** `apply_actions` 与相位校验：不许为按钮另开一条规则路径，
    否则「同一件事两套规则」就是下一次漂移的入口。

    两处与 brief 字面代码不同（见 task-5-report.md §5）：
      * brief 写「apply_actions 的 notes 非空就 raise」，但 T3 的
        `_handle_skip` / `_handle_pause` **成功时也会**往 notes 里写一句给人看的话
        （`_handle_skip` 末尾、`_handle_pause` 末尾）→ 按字面实现，每一次成功的
        一键出口都会变成 400，测试 ② 必红。这里改成**看状态机有没有真的动**。
      * brief 的设计要点说 retarget 也走 `apply_actions`，但状态机里没有 retarget
        动作（没有 handler、也没有相位白名单），改目标本身也没有第二份规则可复用。
        这里保留 brief 的直改目标分支；三个出口的相位校验仍由本函数统一做
        （PAUSED / COMPLETE 对三者一致）。
    """
    cfg = cfg or TutorConfig()
    state = copy.deepcopy(state)
    name = (action or "").strip().lower()
    if name not in USER_ESCAPES:
        names = " / ".join(_ESCAPE_LABELS[n] for n in USER_ESCAPES)
        raise EscapeError(
            f"只能一键{names}；判定与推进必须由老师落盘。"
        )
    # COMPLETE 放最前：完成之后连 resume 都没有意义，先给最准确的那句话。
    if state.phase in ("COMPLETE",):
        raise EscapeError("这一场已经完成了。")
    if state.phase == "PAUSED":
        # 暂停态只认 resume：其余三个（skip / retarget / 再 pause）都会被相位表拒。
        if name != "resume":
            raise EscapeError("现在是暂停状态，只有「继续」能一键执行。")
    elif name == "resume":
        # 不在暂停时说 resume 没有任何事可做——直接说清楚，别静默 200。
        raise EscapeError("现在没有暂停，不用继续。")

    if name == "skip":
        # 跳过必须说出口（spec），所以 reason 不能空——空就替用户写一句实话
        text = (reason or "").strip() or "我这一步先跳过，继续往下"
        batch = [Action("skip", {"reason": text})]
        note = "已跳过这一步。它会记在账上，后面相关的步骤会提醒可能受影响。"
    elif name == "pause":
        batch = [Action("pause", {})]
        note = "已暂停，进度存下来了。点「继续」就接着走。"
    elif name == "resume":
        batch = [Action("resume", {})]
        note = "已经接着走了。"
    else:
        new_goal = (goal or "").strip()
        if not new_goal:
            raise EscapeError("换目标要先写清楚换成什么。")
        # ⚠️ 换目标**不清失败计数**，这是决定不是漏写（controller R 已裁定）：
        #    换目标不是「这一步失败的延续」，而是新目标的第 1 步；
        #    但 `fails` 是**按步 key**（`板块#序号`）记的，而 retarget 不换步——
        #    所以旧目标的失败次数会跟着同一个 key 继续算进阈值。
        #    要不要「换目标 = 清零」需要 spec 拍板（见 task-5-report §6-C1），
        #    这里刻意不动：清零会让「反复换目标」变成绕过强制出口的入口，
        #    那正好是 spec §6.7.6 风险表要防的 A2。
        if state.original_goal is None:
            state.original_goal = state.goal
        state.goal = new_goal[:200]
        _append(state, "retarget", seq=seq, goal=state.goal)
        note = f"目标已改成「{state.goal}」。原来的目标留着，回头可以换回来。"
        return state, note

    before = len(state.events)
    # ⚠️ `has_images=True` 是**故意的谎报**，T6/T7 不许拿它当事实用：
    #    `apply_actions` 里 `has_images` 的唯一用途是「带附件的回复不算零信息」
    #    （`note_user_turn` 那条路），而一键出口**根本不经过** `note_user_turn`——
    #    所以这个值在当前位置没有任何消费者，传 True 只是沿 brief 的写法。
    #    若 T6 把闸门加在 `apply_actions` 层并用这个事实，会被这里骗过去。
    new_state, notes = apply_actions(
        state, batch, text="", user_text="", has_images=True, seq=seq, cfg=cfg,
    )
    # 成功与否只看状态机有没有真的动（notes 非空不代表失败：成功时也有一句话）。
    moved = len(new_state.events) > before
    if name == "pause":
        ok = moved and new_state.phase == "PAUSED"
    elif name == "resume":
        ok = moved and new_state.phase != "PAUSED"
    else:
        ok = moved and new_state.phase == "NEXT_STEP"
    if not ok:
        raise EscapeError(notes[0] if notes else "这一步没法一键执行。")
    return new_state, note


# ── 前置知识分支（spec M1.6-8；对标项目的「安装分支」改写而来） ───────


def prereq_gap(conn, subject_id: int, node_id: int | None) -> dict | None:
    """他要学的这个节点，有没有**未掌握的前置**。

    M1.6 只有两条确定性信号可用（`node_edge` 到 M5 才建边，现在零写入）：

      1. 树的物理顺序：同父节点下 sort_order 更小的兄弟（教材编排顺序 = 前置顺序）
      2. 卡库覆盖：那个前置节点上的 active 卡数 + 通过的核查数

    两条都得「没掌握」才算缺口。**没有父节点（孤儿/收件箱）直接 None，不猜。**
    错判前置会把人带偏，比漏判贵得多。

    `subject_id` 保留在签名里是为了调用方语义完整（要学的是哪个学科的目标）；
    查兄弟只用节点自己的父子链，跨学科本来也串不到一起。
    """
    if not node_id:
        return None
    node = store.node_by_id(conn, node_id)
    if node is None or not node.get("parent_id"):
        return None

    # **最近的**那个更早兄弟才算前置：`DESC` 取紧挨着的前一个，
    # 写成 `ASC` 会拿到整节最开头那个（不是教材顺序里的直接前置）。
    prev = store.one(
        conn,
        "SELECT * FROM node WHERE parent_id = ? AND status = 'active' "
        "  AND sort_order < ? AND kind IN ('leaf','section') "
        "ORDER BY sort_order DESC LIMIT 1",
        (int(node["parent_id"]), int(node.get("sort_order") or 0)),
    )
    if prev is None:
        return None

    cards = int(store.scalar(
        conn,
        "SELECT COUNT(*) FROM card c JOIN card_node cn ON cn.card_id = c.id "
        "WHERE cn.node_id = ? AND c.status = 'active'",
        (int(prev["id"]),),
        0,
    ))
    # 判过没有**必须按节点查**：按学科查的话，一次通过就把全科的前置缺口永久抹掉。
    passed = int(store.scalar(
        conn,
        "SELECT COUNT(*) FROM evidence "
        "WHERE kind = 'tutor_verify' AND grade = 1.0 AND node_id = ?",
        (int(prev["id"]),),
        0,
    ))
    # 有卡 **或** 判过 → 视为已掌握，不算缺口
    if cards > 0 or passed > 0:
        return None
    return {"id": int(prev["id"]), "title": prev["title"], "slug": prev["slug"]}


def apply_prereq(state: TutorState, gap: dict, *, seq: int) -> TutorState:
    """把目标临时改成「补前置」，原目标存起来，补完自动恢复。

    两个选项（spec A14 改写）：
      选项1：先去补前置（当前步改成那个节点）——本函数走这条
      选项2：把当前目标临时改成「补前置」——同样走这条，区别只在于 `original_goal` 已存在时不再覆盖

    `node_id` 也随之切到前置节点：核查随后要记在**那个**节点上，
    否则补完前置之后 `tutor_verify` 全记在旧节点上，判断「掌握没有」永远判不出来。

    ⚠️ **切出去就必须能切回来**：原 `node_id` 存进 `original_node_id`，
    `restore_goal` 补完时切回去。少了这一半，补完前置后继续学原目标时，
    核查全记在前置节点上——原节点永远攒不到「判过」，将来拿它当前置会**假报缺口**。
    与 `original_goal` 一样**只存第一次**：嵌套调用不覆盖，回到最外层那个原节点。
    """
    if state.original_goal is None:
        state.original_goal = state.goal
    if state.original_node_id is None:
        state.original_node_id = state.node_id
    state.goal = f"先把前置「{gap['title']}」补上"
    if gap.get("id"):
        state.node_id = int(gap["id"])
    _append(state, "prereq", seq=seq, node_id=gap.get("id"), title=gap.get("title"))
    return state


def _last_goal_origin(state: TutorState) -> str:
    """最后一次改目标的是谁：`prereq` / `retarget` / 都不是 → ""。

    ⚠️ 扫**全部** `events` 而不是 `effective_events`：`back` 作废的是**核查证据**，
    不是「目标为什么变成现在这样」。补前置途中回退一次，目标仍然是在补前置。

    只认这两种事件：它们是 `events` 里仅有的两个会写 `original_goal` 的动作
    （`prereq` 见 `apply_prereq`，`retarget` 见 `user_escape`）。`plan` 也会改 `goal`，
    但它不写 `original_goal`，所以它不改「原目标是哪一代的」这件事。
    """
    for event in reversed(state.events):
        kind = str(event.get("kind") or "")
        if kind in ("prereq", "retarget"):
            return kind
    return ""


def restore_goal(state: TutorState) -> TutorState:
    """前置补完（那一块 COMPLETE）时自动恢复原目标。

    **`original_goal` 是 `prereq` 与 `retarget` 共用的一个格子**，所以这里必须看
    「最后一次改目标的是谁」：只有 `prereq` 才自动恢复。

    `retarget` 的语义（T5 的 note 原话）是「原来的目标留着，**回头可以换回来**」——
    手动换，不是学完自动换回。不加这道守卫的话，用户说「换成弄懂导数定义」、
    做完这一步 → `phase=COMPLETE` → 目标被静默改回旧的那个，他刚说的新目标就丢了。

    ⚠️ **`goal` 与 `node_id` 是一对，必须一起恢复。** `apply_prereq` 把 `goal` 改成
    「补前置」时也把 `node_id` 切到了前置节点。只把 goal 改回来、node 留在前置节点上，
    后果是**继续学原目标时的每一次 verify 都记在前置节点**：原节点永远攒不到「判过」，
    将来拿它当前置会**假报缺口**。这是「切出去有、切回来没有」的回路断裂。

    两处恢复共用**同一个**守卫，不把 node 的恢复放到守卫外面：`original_node_id`
    只有 `apply_prereq` 写，而 origin 不是 `prereq`（用户中途 retarget 过）时不该
    悄悄把节点从当前学习位置挪走——那会让「目标是新的、节点是旧的」这种半截状态
    落到下一次 `persist`（`evidence.node_id` 记错，正是上面那个病的另一种形态）。
    """
    if (
        state.original_goal
        and state.phase == "COMPLETE"
        and state.goal != state.original_goal
        and _last_goal_origin(state) == "prereq"
    ):
        state.goal = state.original_goal
        state.original_goal = None
        if state.original_node_id is not None:
            state.node_id = state.original_node_id
            state.original_node_id = None
        _append(state, "goal_restored", seq=0)
    return state
