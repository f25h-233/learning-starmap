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

from dataclasses import dataclass, replace

from .. import store

# ── 标签（GC29：一个都不许改） ────────────────────────────────────────
SIX_LABELS = ("当前板块", "本步目标", "请执行", "预期结果", "请反馈", "合格标准")
VERIFY_LABELS = ("核查结果", "原因", "建议", "下一步")

# 状态块里永不裁剪的行（spec §6.7 M1.6-4）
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
