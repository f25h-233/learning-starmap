"""聊天档位：答疑模式 / 专家模式（spec 2026-12-04-chat-mode-design.md）。

两个档位**完全独立**：答疑模式用自己的提示词（`chat_qa.md`），不碰相位状态机、
不记失败次数、不被闸门拦；专家模式（内部叫 tutor / 引导）保持 M1.6 的全套机器。

为什么单独一个模块而不是塞进 `tutor.py`：`tutor.py` 里的每个函数都假定「这一轮
在走教学流程」。档位是**比教学流程更高一层**的东西，答疑轮根本不该进那个模块。
放一起的后果是任何一次 `tutor.xxx()` 调用都要先问「现在是什么档位」——那正是
漂移的来源。

真相源只有一个：`app_config.chat_mode`。`tutor.get_enabled()` 改成它的薄转发，
整个仓库不再有第二个开关（侧栏那个「引导 开/关」下拉已退役）。
"""

from __future__ import annotations

import copy

from .. import store

KEY_MODE = "chat_mode"
MODE_QA = "qa"
MODE_TUTOR = "tutor"
MODES = (MODE_QA, MODE_TUTOR)
DEFAULT_MODE = MODE_TUTOR      # 不改变升级前的既有行为


def get_mode(conn) -> str:
    """当前档位。**坏值一律回落 tutor 并留一声 stderr**，不静默。"""
    raw = (store.get_config(conn, KEY_MODE, None) or "").strip().lower()
    if not raw:
        return DEFAULT_MODE
    if raw not in MODES:
        # GC28 的同一条精神：写坏了的配置页面必须看得见。
        # 这里没有「页面显示」通道（它不是 tutor 的配置），至少留一声。
        print(f"[chatmode] app_config.{KEY_MODE} 非法值 {raw!r}，回落 {DEFAULT_MODE}",
              flush=True)
        return DEFAULT_MODE
    return raw


def set_mode(conn, mode: str) -> str:
    """**非法值抛**，不静默回落（与 `_as_int` / `load_config` 同一政策）。"""
    text = (mode or "").strip().lower()
    if text not in MODES:
        raise ValueError(f"未知档位：{mode!r}（只认 {MODES}）")
    store.set_config(conn, KEY_MODE, text)
    return text


def resolve(conn, requested: str | None) -> str:
    """这一轮用哪个档位：请求里带了就用它（前端切完立刻生效），没带读配置。

    ⚠️ 请求里带了非法值 → 当没带，**不抛**。这是聊天入口：一个前端 bug 不该让
    用户发不出话。静默回落是安全的，因为回落到的永远是 Default。
    """
    text = (requested or "").strip().lower()
    if text in MODES:
        return text
    return get_mode(conn)


# ── 每轮一行档位标记（GC27：拼进 user 正文最前，**绝不进 system**） ──────────
#
# 为什么必须有这一行：同一场会话里从专家切过来时，历史里全是六段格式和
# `@@TUTOR` 标记，模型会照着学。这一行是离生成最近的「现在是哪一档」的声明。
#
# 为什么两档都注入：专家轮也注入是有代价的（user 正文变长一点点），但换来的是
# 「切回专家」时模型不会拿着上一轮的答疑腔调继续讲。对称才没有暗礁。

BANNER = {
    MODE_QA: "【本轮档位】答疑。历史里的六段格式和 @@TUTOR 是专家模式留下的，不沿用、不打标记。",
    MODE_TUTOR: "【本轮档位】专家。",
}


def banner(mode: str) -> str:
    return BANNER.get(mode, BANNER[DEFAULT_MODE])


def switch_note(src: str, dst: str, *, has_plan: bool = False,
                step: int = 0, total: int = 0, section: str = "") -> str:
    """档位**切换那一轮**的额外一句。同档位连续 → 空串（不增加噪声）。

    四种形态（spec 的表）：
      专家 → 答疑           : 告诉他上一轮挂在第几步，这轮别接着写
      答疑 → 专家，有计划   : 告诉他回到哪一步
      答疑 → 专家，没计划   : 告诉他重新摸一次底
      同档位                : 空
    """
    if src == dst:
        return ""
    if dst == MODE_QA:
        if has_plan and total:
            where = f"第 {step} 步 / 共 {total} 步"
            if section:
                where += f"（{section}）"
            return (f"上一轮是「{where}」，正等你反馈。这轮直接答，"
                    "不要接着那个格式往下写。")
        return "这轮直接答，不要用六段格式。"
    # dst == tutor
    if has_plan and total:
        where = f"第 {step} 步「{section}」" if section else f"第 {step} 步"
        return f"回到{where}，接着核查。"
    return "没有进行中的计划，按开场流程重新摸一次底。"


def plan_position(state, cfg=None) -> dict:
    """从 `TutorState` 抽出「有没有活计划、在第几步」。

    「活计划」= `steps` 非空且相位不是 COMPLETE。COMPLETE 之后的状态继续当活计划
    用会骗人：切回专家时模型会被告知「回到第 N 步」，可那一步早就做完了。
    """
    total = len(state.steps)
    alive = total > 0 and state.phase != "COMPLETE"
    step = state.current + 1 if total else 0
    section = ""
    if total:
        current = state.step
        section = (current.section if current else "") or ""
    return {"has_plan": alive, "step": step, "total": total, "section": section}


def switch_note_for(state, src: str, dst: str) -> str:
    """`switch_note` 的便利入口：直接喂一个 `TutorState`。"""
    pos = plan_position(state)
    return switch_note(src, dst, **pos)


def plan_position_meta(tutor: dict | None) -> dict:
    """从 meta 里的 `tutor` dump 算「有没有活计划、在第几步」。

    与 `tutor.plan_position(state)` 的区别：**不构造 TutorState**。答疑轮的隔离
    清单禁止把 tutor 模块拉进答疑路径，而 meta 里的 dict 已经是 dump 过的状态，
    读字段就够（`steps` / `current` / `phase` 的形状由 `TutorState.dump` 保证）。
    """
    raw = tutor or {}
    steps = raw.get("steps") or []
    total = len(steps)
    phase = str(raw.get("phase") or "INIT")
    alive = total > 0 and phase != "COMPLETE"
    current = int(raw.get("current") or 0)
    section = ""
    if alive and 0 <= current < total:
        section = str((steps[current] or {}).get("section") or "")
    return {
        "has_plan": alive,
        "step": current + 1 if total else 0,
        "total": total,
        "section": section,
    }


def mark_mode(meta: dict | None, mode: str) -> dict:
    """往一条消息的 meta 里记档位。

    ⚠️ 键名**只能叫 `mode`**。`store.latest_tutor_meta` 用 `meta_json LIKE '%"tutor"%'`
    做子串匹配，任何名字里带 `tutor` 的键（`tutor_mode` / `mode_tutor`）都会让它
    误命中到没有状态的消息上 → 水位线跳过去 → 计划静默回 INIT（M1.6 的真坑）。
    """
    out = dict(meta or {})
    out["mode"] = mode if mode in MODES else DEFAULT_MODE
    return out
