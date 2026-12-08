#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T1：人设全量替换 + 引导开关。

出口标准 1：chat_system.md ≥3,500（实测 3,894；spec 门槛已按 R1 校准），
含六段格式与四条铁律（可 grep）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

ROOT = Path(__file__).resolve().parent.parent
settings = harness.temp_settings()

from app import db, prompts
from app.services import tutor

# 第 24-25 行：MIN 改为答疑人设（旧回退人设已退役，T6 删除；注释不写文件名，
# 免得 T6 删文件前的前置 grep 检查被这两行注释误拦）
PROMPT = (ROOT / "app" / "prompts" / "chat_system.md").read_text(encoding="utf-8")
QA = (ROOT / "app" / "prompts" / "chat_qa.md").read_text(encoding="utf-8")

print("① 出口 1：人设长度与四条铁律")
# 门槛按 R1 校准为 ≥3,500（原 spec 写 4,500，但 brief 自己给的全文实测仅 3,893
# 字符，多出的 600 字符无处可抄——补写就是自造人设）。这里留余量防截断回归。
harness.check("chat_system.md ≥ 3500 字符（实测 3894）", len(PROMPT) >= 3500, f"len={len(PROMPT)}")
for law in ("一次只给一步", "绝不代做", "不臆造", "不假装"):
    harness.check(f"含铁律「{law}」", law in PROMPT)
harness.check("答疑人设短且是答疑老师（<900）", "答疑老师" in QA and len(QA) < 900, f"len={len(QA)}")

print("② 出口 1：六段格式在提示词里，且标签名未被改写")
for label in tutor.SIX_LABELS:
    harness.check(f"含【{label}】", f"【{label}】" in PROMPT)
harness.check(
    "四个核查标签齐全",
    all(f"【{x}】" in PROMPT for x in tutor.VERIFY_LABELS),
)
harness.check("明写「无法判断」并且不许假装通过", "无法判断" in PROMPT and "绝不假装通过" in PROMPT)

print("③ GC31：不许抄对标项目的「字段之间空一行」")
harness.check("提示词里没有「空一行」要求", "必须空一行" not in PROMPT and "字段之间是空行" not in PROMPT)
harness.check("明写「不要空行」", "不要空行" in PROMPT)

print("④ 协议与动作齐备（T3 要实现的那一份）")
for action in ("action=plan", "action=verify", "action=advance", "action=skip",
               "action=back", "action=pause", "action=resume", "action=research"):
    harness.check(f"含 {action}", action in PROMPT)
# 原文是「核查结论**只能**通过 `action=verify` 落盘。」——markdown 的加粗与反引号会
# 把这句话切断，按裸字面串匹配会误报。去掉这两种标记符再匹配，语义不变、也对后续
# 排版调整免疫（只要「通过 action=verify 落盘」这几句还在）。
PROMPT_PLAIN = PROMPT.replace("**", "").replace("`", "")
harness.check("明写判定必须落盘", "通过 action=verify 落盘" in PROMPT_PLAIN)

print("⑤ 难度评估与「不要一次性倒出来」")
harness.check("要求给出难度 + 理由 + 预计步数", "难度（低 / 中 / 高）" in PROMPT and "预计步数" in PROMPT)
harness.check("拆解不许一次性倒出", "不要一次性倒出来" in PROMPT)

print("⑥ GC28：配置非法必须报出来，不许静默回落")
conn = db.connect(settings.db_path)
db.migrate(conn)  # 只开连接不建表；T1 只碰 app_config，不需要种学科
cfg, errors = tutor.load_config(conn)
harness.check("默认：启用 / 阈值 3 / 检索 3 / 预算 600",
              (cfg.enabled, cfg.failure_threshold, cfg.research_per_step, cfg.state_budget)
              == (True, 3, 3, 600), str(cfg))
harness.check("默认无错误", errors == [], str(errors))

from app import store
store.set_config(conn, tutor.KEY_THRESHOLD, "三")
cfg2, errors2 = tutor.load_config(conn)
harness.check("阈值写成「三」被判非法", tutor.KEY_THRESHOLD in errors2, str(errors2))
harness.check("非法时回落到 3（但同时列在 errors 里）", cfg2.failure_threshold == 3, str(cfg2))
store.set_config(conn, tutor.KEY_THRESHOLD, "5")
cfg3, errors3 = tutor.load_config(conn)
harness.check("合法值 5 生效", cfg3.failure_threshold == 5 and errors3 == [], str(cfg3))

print("⑦ 引导开关可关（D2 的反向出口）")
harness.check("默认开着", tutor.get_enabled(conn) is True)
harness.check("关掉返回 False", tutor.set_enabled(conn, False) is False)
harness.check("关掉后读到 False", tutor.get_enabled(conn) is False)
tutor.set_enabled(conn, True)
harness.check("打开后读到 True", tutor.get_enabled(conn) is True)

print("⑧ prompts.load 读得到两份人设")
harness.check("load(chat_system) 与文件一致", prompts.load("chat_system") == PROMPT)
harness.check("load(chat_qa) 与文件一致", prompts.load("chat_qa") == QA)

conn.close()
sys.exit(harness.finish("m16_01_persona"))
