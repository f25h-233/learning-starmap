#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-2 / M2-3：闸门配置档位 + `render()` / `render_card()` 文案。

全部纯本地：不调模型、不联网（GC33）。

## 防泄露断言怎么构造（spec 出口标准 1）

`render()` 只给「先试一步」的提示，卡片正文只能在 `render_card()` 里出现。
静态看代码很容易漏，所以这里用**行为**钉死：

1. 构造一张 `action` 约 60 字的卡，按 8 字滑窗切成片段；
2. 断言每个片段都不在 `render()["text"]` 里（trigger_text / product /
   failure 同样扫一遍）；
3. **控制组**：把 action 拼进 text 后，同一扫描必须能报出泄露 —— 否则
   上面那条就是空守卫（M1.6 的教训：断言了不成立的性质 / 变异开关没生效）；
4. 再加一条动作无关性：只换 action、signal 不变时 text/hint 必须逐字相同。
   「把 action 截一段拼进 hint」会同时被 2 和 3 抓到；「永远用默认文案」
   则信号分档断言会抓到。

## 配置三条（M2-2）

`load_config()` 只暴露一个 `gate_strictness` 档位，内部映射成
`(node_cover, idf_floor)` 一对阈值；非法值必须出现在第二个返回值里，
**不许静默回落**（GC28）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
# 起一次 app 是为了跑迁移（app_config 表由 0001 建）。
client = harness.client(settings)

from app import db, store
from app.services import gate

conn = db.connect(settings.db_path)

# ── 夹具：卡片正文全都很长，短了 8 字滑窗就扫不到东西 ──────────────────
LONG_ACTION = (
    "先确认是不是零比零型，再把三条前提逐条写在纸上：邻域内可导、"
    "分母导数不为零、导数之比的极限存在；任何一条没有核对完就先别动笔"
)
BODIES = {
    "trigger_text": "分子和分母同时趋于零，而且两个都能求导",
    "action": LONG_ACTION,
    "product": "一张写满三条前提并逐条打勾的核对清单",
    "failure": "导数之比的极限不存在时，推不出原极限也不存在",
}


def make_card(**overrides) -> dict:
    card = {
        "id": 41,
        "title": "看到分子分母同时趋零，先判型再动手",
        "short_title": "先判型",
        "signal": "error_corrected",
        "session_id": None,
        "message_id": None,
        **BODIES,
    }
    card.update(overrides)
    return card


def make_decision(card: dict | None = None, *,
                  node_title: str | None = "一、罗尔定理") -> gate.Decision:
    return gate.Decision(
        matched=True,
        reason="blocked",
        node_id=7,
        node_title=node_title,
        cards=[card if card is not None else make_card()],
        score=1.0,
    )


def fragments(text: str, width: int = 8) -> list[str]:
    return [text[i : i + width] for i in range(len(text) - width + 1)]


print("① 默认档位 medium → (0.50, 2.0)")
cfg, errors = gate.load_config(conn)
harness.check("strictness == 'medium'", cfg.strictness == "medium", repr(cfg))
harness.check("阈值 == (0.50, 2.0)", (cfg.node_cover, cfg.idf_floor) == (0.50, 2.0),
              str((cfg.node_cover, cfg.idf_floor)))
harness.check("新库没有非法键", errors == [], str(errors))

print("② gate_strictness='tight' → (0.65, 2.5)")
store.set_config(conn, gate.KEY_STRICTNESS, "tight")
cfg, errors = gate.load_config(conn)
harness.check("strictness == 'tight'", cfg.strictness == "tight", repr(cfg.strictness))
harness.check("tight 阈值 == (0.65, 2.5)", (cfg.node_cover, cfg.idf_floor) == (0.65, 2.5),
              str((cfg.node_cover, cfg.idf_floor)))
harness.check("tight 没有非法键", errors == [], str(errors))
# brief 清单外补一档：档位表就三个值，loose 的映射也要真的能读到。
store.set_config(conn, gate.KEY_STRICTNESS, "loose")
cfg, errors = gate.load_config(conn)
harness.check("loose 阈值 == (0.40, 1.5)", (cfg.node_cover, cfg.idf_floor) == (0.40, 1.5),
              str((cfg.node_cover, cfg.idf_floor)))
harness.check("loose 没有非法键", errors == [], str(errors))

print("③ 非法值 'xxx' → invalid_keys == ['gate_strictness']，阈值回落 medium")
store.set_config(conn, gate.KEY_STRICTNESS, "xxx")
cfg, errors = gate.load_config(conn)
harness.check("invalid_keys == ['gate_strictness']", errors == ["gate_strictness"], str(errors))
harness.check("回落 strictness == 'medium'", cfg.strictness == "medium", repr(cfg.strictness))
harness.check("回落阈值 == (0.50, 2.0)", (cfg.node_cover, cfg.idf_floor) == (0.50, 2.0),
              str((cfg.node_cover, cfg.idf_floor)))

print("④ render().text 不含卡片正文（防泄露，出口标准 1）")
rendered = gate.render(make_decision())
text = rendered["text"]
harness.check("text 非空（空串会让后面的扫描恒真）", bool(text.strip()), repr(text))

for field in ("trigger_text", "action", "product", "failure"):
    body = BODIES[field]
    frags = fragments(body)
    harness.check(f"{field} 够长（≥8 字，扫描有东西可扫）", len(frags) >= 1,
                  f"len={len(body)}")
    leaked = [f for f in frags if f in text]
    harness.check(f"text 不含 {field} 的任何 8 字片段", leaked == [], str(leaked[:3]))

# 控制组：证明同一扫描对「真泄露」有区分力。若这条都过，上面几条是空守卫。
leaky_text = text + LONG_ACTION
leaky_frags = fragments(LONG_ACTION)
caught = [f for f in leaky_frags if f in leaky_text]
harness.check("控制组：text+action 会被同一扫描整段判为泄露",
              len(caught) == len(leaky_frags),
              f"{len(caught)}/{len(leaky_frags)} 个片段没被抓到")

# render 给前端的 cards 投影也不许夹带正文
projection = rendered["cards"][0]
harness.check("cards 投影只含 id/title/short_title/signal",
              set(projection) == {"id", "title", "short_title", "signal"},
              str(sorted(projection)))
harness.check("cards 投影不含 action", "action" not in projection, str(projection))

# 动作无关性：同 signal 换 action → 输出逐字不变；换 signal → hint 变
other = gate.render(make_decision(make_card(
    action="完全另一段动作描述，从乘法公式展开再合并同类项最后代值求极限"
)))
harness.check("同 signal 换 action → text 逐字不变", other["text"] == text,
              f"{other['text']!r} != {text!r}")
harness.check("同 signal 换 action → hint 不变", other["hint"] == rendered["hint"],
              repr(other["hint"]))
stuck = gate.render(make_decision(make_card(signal="stuck_then_solved")))
harness.check("换 signal → hint 变（提示按 signal 分档）",
              stuck["hint"] != rendered["hint"],
              f"{stuck['hint']!r} vs {rendered['hint']!r}")
unknown = gate.render(make_decision(make_card(signal="self_derived")))
harness.check("未知 signal 用默认提示（与两档强信号的提示都不同）",
              unknown["hint"] not in (rendered["hint"], stuck["hint"]),
              repr(unknown["hint"]))
harness.check("render 返回 signal / signal_label",
              rendered.get("signal") == "error_corrected"
              and rendered.get("signal_label") == "你错过的",
              f"{rendered.get('signal')!r}/{rendered.get('signal_label')!r}")

print("⑤ render().text 含 node_title")
harness.check("text 含 node_title「一、罗尔定理」", "一、罗尔定理" in text, repr(text))
harness.check("text 含「先别急着看」（第 1 态文案，不是卡内容）",
              "先别急着看" in text, repr(text))
titled = gate.render(make_decision(make_card(), node_title=None))
harness.check("node_title 缺失时回落「这个知识点」",
              "这个知识点" in titled["text"], repr(titled["text"]))
empty = gate.render(gate.Decision(matched=False, reason="no_question"))
harness.check("未命中 → {text:'', hint:'', cards:[]}",
              empty == {"text": "", "hint": "", "cards": []}, str(empty))
empty_cards = gate.render(gate.Decision(matched=True, reason="blocked", cards=[]))
harness.check("matched 但 cards 为空 → 同样空响应",
              empty_cards == {"text": "", "hint": "", "cards": []}, str(empty_cards))

print("⑥ render_card()：有 session_id/message_id → /chat?...&msg=...")
out6 = gate.render_card(make_card(session_id=12, message_id=345))
harness.check("jump == '/chat?session_id=12&msg=345'",
              out6["jump"] == "/chat?session_id=12&msg=345", repr(out6["jump"]))
harness.check("jump_label == '回到当时那一轮'",
              out6["jump_label"] == "回到当时那一轮", repr(out6["jump_label"]))
harness.check("正文四字段原样输出（第 2 态才允许有正文）",
              (out6["trigger"], out6["action"], out6["product"], out6["failure"])
              == (BODIES["trigger_text"], BODIES["action"], BODIES["product"],
                  BODIES["failure"]),
              str(out6))
harness.check("signal_label == '你错过的'", out6["signal_label"] == "你错过的",
              repr(out6["signal_label"]))

print("⑦ render_card()：缺 session_id → /card/<id>")
out7 = gate.render_card(make_card())
harness.check("jump == '/card/41'", out7["jump"] == "/card/41", repr(out7["jump"]))
harness.check("jump_label == '打开这张卡'",
              out7["jump_label"] == "打开这张卡", repr(out7["jump_label"]))
out7b = gate.render_card(make_card(session_id=12))
harness.check("只有 session_id 缺 message_id → 也退 /card/41",
              out7b["jump"] == "/card/41", repr(out7b["jump"]))
out7c = gate.render_card(make_card(message_id=345))
harness.check("只有 message_id 缺 session_id → 也退 /card/41",
              out7c["jump"] == "/card/41", repr(out7c["jump"]))

conn.close()
sys.exit(harness.finish("m2g_02_config"))
