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
import re
from dataclasses import dataclass, field, replace

from .. import store

# ── 标签（GC29：一个都不许改） ────────────────────────────────────────
SIX_LABELS = ("当前板块", "本步目标", "请执行", "预期结果", "请反馈", "合格标准")
VERIFY_LABELS = ("核查结果", "原因", "建议", "下一步")

# 状态块里永不裁剪的行（spec §6.7 M1.6-4）
# ⚠️ R2 已裁定：【核查结论】与提示词里的【核查结果】是**两套故意不同的名字**，不许统一。
#    前者是状态块里我们注入的一行（内容是「落盘了没有」），
#    后者是模型正文输出的四段标签（VERIFY_LABELS，GC29 固定）。
KEEP_ALWAYS = ("【当前板块】", "【本步目标】", "【请执行】", "【合格标准】", "【核查结论】")

# ── 配置（GC28：非法值必须报出来，不许静默回落） ──────────────────────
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


def _as_bool(raw: str, default: bool) -> bool | None:
    text = (raw or "").strip().lower()
    if text in ("1", "true", "on", "yes"):
        return True
    if text in ("0", "false", "off", "no"):
        return False
    return None if text else default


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

    raw_enabled = store.get_config(conn, KEY_ENABLED, None)
    enabled = _as_bool(raw_enabled or "", True)
    if enabled is None:
        errors.append(KEY_ENABLED)
        enabled = True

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
    cfg, _ = load_config(conn)
    return cfg.enabled


def set_enabled(conn, value: bool) -> bool:
    store.set_config(conn, KEY_ENABLED, "1" if value else "0")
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
        state.version = int(raw.get("version") or 1)
        phase = str(raw.get("phase") or "INIT")
        state.phase = phase if phase in PHASES else "INIT"
        state.goal = raw.get("goal") or None
        state.original_goal = raw.get("original_goal") or None
        node_raw = raw.get("node_id")
        state.node_id = int(node_raw) if isinstance(node_raw, int) or (
            isinstance(node_raw, str) and node_raw.isdigit()
        ) else None
        state.steps = [Step.load(s) for s in raw.get("steps") or [] if isinstance(s, dict)]
        state.current = max(0, min(int(raw.get("current") or 0), max(0, len(state.steps) - 1)))
        state.fails = {str(k): int(v) for k, v in (raw.get("fails") or {}).items()}
        state.events = [dict(e) for e in raw.get("events") or [] if isinstance(e, dict)]
        state.persisted = int(raw.get("persisted") or 0)
        state.pending_no_info_at = raw.get("pending_no_info_at") or None
        state.missed_verifies = int(raw.get("missed_verifies") or 0)
        state.degraded_reason = raw.get("degraded_reason") or None
        state.paused_phase = raw.get("paused_phase") or None
        state.research = {str(k): int(v) for k, v in (raw.get("research") or {}).items()}
        state.watermark = int(raw.get("watermark") or 0)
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


def _parse_marker_line(line: str) -> Action | None:
    """解析一行 `@@TUTOR action=... k=v ...`。

    只认三种值形态：单 token、双引号包起来的、以及位于行尾的 REST_KEYS。
    解析不出 action 就返回 None——**漏标记不是错误，是本步未核查**（GC26）。
    """
    body = line.strip()
    if not body.startswith(MARKER):
        return None
    body = body[len(MARKER):].strip()

    rest_value = ""
    for key in REST_KEYS:
        index = body.find(f"{key}=")
        if index >= 0:
            rest_value = _unquote(body[index + len(key) + 1:])
            body = body[:index].rstrip()
            break  # 只认第一个 REST_KEYS 命中，且约定它必须最后

    args: dict[str, str] = {}
    for match in _PLAIN_KV.finditer(body):
        args[match.group(1)] = _unquote(match.group(2))

    name = (args.pop("action", "") or "").strip().lower()
    if not name:
        return None
    # REST_KEYS 的值补回去（它们的原始位置可能被 _PLAIN_KV 吃掉一半）
    for key in REST_KEYS:
        if f"{key}=" in line and key not in args:
            args[key] = rest_value
    return Action(name=name, args=args)


def parse_actions(text: str) -> list[Action]:
    """抽出所有标记行。**只认整行以 @@TUTOR 开头的**——正文里提到这个词不算。"""
    out: list[Action] = []
    for line in (text or "").splitlines():
        action = _parse_marker_line(line)
        if action is not None:
            out.append(action)
    return out


def split_markers(text: str) -> tuple[str, list[Action]]:
    """把标记行从正文里剥掉，返回 (给用户看的正文, 动作列表)。

    标记是给状态机的，不该让用户看见（GC26 的另一半：正文写不算、
    标记行也不该污染阅读）。
    """
    kept: list[str] = []
    actions: list[Action] = []
    for line in (text or "").splitlines():
        if line.strip().startswith(MARKER):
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
    """
    body = "\n".join(
        line for line in (text or "").splitlines()
        if not line.strip().startswith(MARKER)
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


VERDICT_PASS = ("通过", "pass", "ok")
VERDICT_FAIL = ("不通过", "未通过", "fail")
VERDICT_NONE = ("无法判断", "无法判定", "unknown")


def norm_verdict(raw: str) -> str:
    """归一化裁决词。认不出来的一律当「无法判断」——绝不默认通过。"""
    text = (raw or "").strip()
    for word in VERDICT_NONE:
        if word in text:
            return "无法判断"
    for word in VERDICT_FAIL:
        if word in text:
            return "不通过"
    for word in VERDICT_PASS:
        if word in text:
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
    if raw_step.isdigit():
        requested = max(1, int(raw_step)) - 1
        if requested >= len(state.steps):
            target = len(state.steps)         # 超出已有计划 → 追加为新的一步
        else:
            target = requested

    step = Step(**block)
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
    if goal:
        state.goal = goal
    _append(state, "plan", seq=seq, step=state.step_key)
    state.phase = "WAIT_FEEDBACK"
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


def _handle_back(state, action, *, seq, notes, **_kw) -> None:
    raw = (action.args.get("step") or "").strip()
    try:
        target = int(raw) - 1
    except ValueError:
        target = state.current - 1
    if target < 0 or target >= state.current:
        notes.append("只能往回退，不能往前跳。")
        return
    state.current = target
    state.phase = "WAIT_FEEDBACK"
    _append(state, "back", seq=seq, to=target + 1)
    notes.append(f"已回到第 {target + 1} 步；之前那几步的核查结论作废，要重新核。")


def _handle_verify(state, action, *, text, user_text, has_images, seq, notes, **_kw) -> None:
    """落盘一次核查结论。四条硬前置在 T6 加满；这里先立第 1 条（spec M1.6-5）。"""
    block = parse_verify_block(text)
    if block is None:
        # 硬前置 1：marker 说「通过」，但正文里没有【核查结果】段 → 不受理
        notes.append("正文里没有【核查结果】，这次判定不落盘，本步不算核查。")
        state.missed_verifies += 1
        _maybe_degrade(state, notes)
        return
    verdict = norm_verdict(action.args.get("verdict") or block["verdict"])
    key = state.step_key
    _append(state, "verify", seq=seq, step=key, verdict=verdict,
            evidence=(action.args.get("evidence") or "").strip() or "user",
            reason=block["reason"][:400])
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
