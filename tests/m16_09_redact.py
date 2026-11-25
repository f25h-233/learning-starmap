#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T9：脱敏九条 + 检索预算（出口标准不含它，但它是「发出去之前」的门）。

相对 brief 的补充（见 task-9-report.md §5，均为**分支覆盖 / 两侧口径**，不改产品行为）：
  * ①b 每条正则的**每个分支**各打一条（ghp/gho/ghu/ghs/ghr、xox[baprs]、
    私钥的四种名字、hex 32/40、多段 Windows 路径、多段 UNC、sk 的 `-`/`_` 字符集）；
  * ①c 九条各一条**反方向**（不该动的不动）——R57：判据的边界是它所在的语义场；
  * ④ 追加「被拒的那次连脱敏都没做」：计数、事件数、`redact` 调用数三者都不动
    （只断言计数不变，挡不住「先脱敏再拒绝」的实现）；
  * ④b 同一轮连发两条：第一条照常、第二条被预算挡住；
  * ⑦b 先脱敏再截断——用一个**跨 120 边界**的 key 让「先截断」的实现必然露馅；
  * ⑧ 「注册前后行为不同」（R44 点名要的断言）：临时从 `_HANDLERS` 摘掉 `research`，
    同一个输入必须变成「未知动作」+ 不计次 + 不记事件，装回去才计次；
  * ⑨ 回退清检索配额（T7-C2）：`>= target` 清、`< target` 留、坏 key 不误清；
  * ⑩ 预算边界：`research_per_step=0` 第一次就拒、`research_budget_left` 钳到 0；
  * ⑪ 空检索词 / 纯空白 / 缺键：不耗预算、不记事件；
  * ⑫ DEGRADED 里检索允许且不改相位；
  * ⑬ 相位门：VERIFY / PAUSED / COMPLETE / INIT 里被拒且**不耗预算**；
  * ⑭ 状态块与检索记账一致；
  * ⑮ **真实 HTTP 两轮**：`/turn` 上 research 真记账、真脱敏、真用完就拒。

**scoped fix（R62，宽字符边界）**：`\b` 是 Unicode 词界而中文算 word char →
`key是sk-…别外传` 整条漏脱。已改 ASCII 侧环视，对应新增 ①d（中文紧贴必须脱）
与 ①e（环视不许反过来误伤）。

仍未修的边界（见 task-9-report.md §6，改的是**中间模式**不是边界，留 T12）：
  * JSON 转义的双反斜杠路径（`C:\\\\Users\\\\x`）只切掉前半段，尾部仍泄漏；
  * 带空格的 Windows 路径（`C:\\Program Files\\a.py`）只脱到空格为止。
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()

from app.services import tutor

print("① 八条正则各打一条（+ 私钥 = 九条）")
cases = [
    (r"报错在这里 C:\Users\qwe\proj\a.py 第 3 行", r"[路径]", "C:\\"),
    (r"共享盘 \\nas01\team\notes.md 打不开", r"[路径]", "\\\\nas01"),
    ("附件 5f2c9a1b8e7d4c3b0a9f6e5d4c3b2a1f 下载失败", "[附件]", "32hex"),
    ("key 是 sk-abcdefghijklmnopqrstuvwxyz123456 别外传", "[密钥]", "sk-"),
    ("token ghp_abcdefghijklmnopqrstuvwxyz012345 过期了", "[密钥]", "ghp_"),
    ("AKIAIOSFODNN7EXAMPLE 这个要轮换", "[密钥]", "AKIA"),
    ("Slack 的 xoxb-1234567890-abcdefghij 失效", "[密钥]", "xox"),
    ("发给 someone@example.com 问他", "[邮箱]", "email"),
    ("-----BEGIN RSA PRIVATE KEY----- 别贴出来", "[私钥]", "privkey"),
]
for text, expect, label in cases:
    clean, hits = tutor.redact(text)
    harness.check(f"{label} 被脱敏", expect in clean and hits >= 1, f"{clean} / {hits}")
    harness.check(f"{label} 打掉的就是那 1 处", hits == 1 and text not in clean, f"{clean} / {hits}")

print("①-结构 九条，五种替换标签")
harness.check("正好 9 条正则", len(tutor.REDACT_PATTERNS) == 9, str(len(tutor.REDACT_PATTERNS)))
harness.check("替换标签只有五种",
              {rep for _, rep in tutor.REDACT_PATTERNS} == {"[路径]", "[附件]", "[密钥]", "[邮箱]", "[私钥]"},
              str({rep for _, rep in tutor.REDACT_PATTERNS}))
harness.check("每条都是编译好的 pattern",
              all(hasattr(p, "subn") for p, _ in tutor.REDACT_PATTERNS), "见 REDACT_PATTERNS")

print("①b 每条正则的每个分支各打一条（T7-R51：分支没走到就等于没测）")
branch_cases = [
    (r"路径 d:\tmp\x.txt 在这", r"[路径]", "小写盘符"),
    (r"文件 D:\a.txt 没了", r"[路径]", "无中间目录"),
    (r"表 E:\data\x.csv 对不上", r"[路径]", "单层目录"),
    (r"C:\a\b\c\d.txt", r"[路径]", "多层目录（中间组反复命中）"),
    (r"盘 \\server\share 挂了", r"[路径]", "UNC 两段"),
    (r"\\nas01\team\sub\notes.md", r"[路径]", "UNC 三段"),
    ("哈希 0123456789abcdef0123456789abcdef01234567 对不上", "[附件]", "40 位 hex"),
    ("k sk-abc_def-ghijklmnopqrstuvwxyz 完", "[密钥]", "sk 允许 _ 与 -"),
    ("值 gho_0123456789abcdefghij 在这里", "[密钥]", "gho"),
    ("值 ghu_0123456789abcdefghij 在这里", "[密钥]", "ghu"),
    ("值 ghs_0123456789abcdefghij 在这里", "[密钥]", "ghs"),
    ("值 ghr_0123456789abcdefghij 在这里", "[密钥]", "ghr"),
    ("值 xoxa-1234567890-abcdefghij 在这里", "[密钥]", "xoxa"),
    ("值 xoxp-1234567890-abcdefghij 在这里", "[密钥]", "xoxp"),
    ("值 xoxr-1234567890-abcdefghij 在这里", "[密钥]", "xoxr"),
    ("值 xoxs-1234567890-abcdefghij 在这里", "[密钥]", "xoxs"),
    ("问 first.last@mail.example.co 一下", "[邮箱]", "多级域名 + 点"),
    ("Someone@Example.COM", "[邮箱]", "大写"),
    ("-----BEGIN PRIVATE KEY-----", "[私钥]", "无名字的私钥"),
    ("-----BEGIN EC PRIVATE KEY-----", "[私钥]", "EC"),
    ("-----BEGIN OPENSSH PRIVATE KEY-----", "[私钥]", "OPENSSH"),
]
for text, expect, label in branch_cases:
    clean, hits = tutor.redact(text)
    harness.check(f"分支 {label} 命中", expect in clean and hits >= 1, f"{clean} / {hits}")

print("①c 九条各一条反方向（不该动的不动）")
negative_cases = [
    ("先看 C 盘和 D 盘的剩余空间", "光驱符不是路径"),
    ("时间 12:30 开始讲", "冒号不是盘符"),
    (r"打不出反斜杠 \n 这个转义", "单个反斜杠不是 UNC"),
    (r"就 \\server 一个词（没有共享名）", "UNC 只一段"),
    (r"\\server/share 混了正斜杠", "正斜杠不是 UNC"),
    ("编号 5f2c9a1b8e7d4c3b0a9f6e5d4c3b2a1 不是附件", "31 位 hex 不够长"),
    ("磁盘 disk-abcdefghijklmnopqrstuvwxyz123456 满了", "disk- 不是 sk-"),
    ("短 key sk-abcdefghijklmnopqrs 不算", "sk 主体只有 19 位"),
    ("ghp-abcdefghijklmnopqrstuvwxyz012345", "ghp- 不是 ghp_"),
    ("AKIAIOSFODNN7EXAMPL", "AKIA 后只有 15 位"),
    ("xoxq-1234567890-abcdefghij", "xoxq 不在 baprs 里"),
    ("@staticmethod 不是邮箱", "没有用户段"),
    ("版本 a@b 没有域名后缀", "没有点"),
    ("-----BEGIN PUBLIC KEY-----", "公钥不动"),
    ("-----BEGIN CERTIFICATE-----", "证书不动"),
]
for text, label in negative_cases:
    clean, hits = tutor.redact(text)
    harness.check(f"反方向 {label}", hits == 0 and clean == text, f"{clean} / {hits}")

print("①d 中文紧贴不许漏脱（\\b 是 Unicode 词界，中文算 word char）")
# R62：`\b` 在「中文 + key」之间**不成立**（中文属于 `\w`），所以 `key是sk-…别外传`
# 整条漏脱。这是脱敏这个功能最该防的那类泄露，而中文对话里**没有空格**才是常态。
# 修法：ASCII 侧环视 —— 紧邻的不是 `[A-Za-z0-9_]` 就认。
#
# ⚠️ 每条都绑定**它自己的**尾部片段，不用 `or` 串联：OR 串联在所有输入共享同一组
#    候选尾串时是**假断言**（一条过了，其余四条的空检查也被算过）。
glued_cases = [
    ("key是sk-abcdefghijklmnopqrstuvwxyz123456别外传", "[密钥]", "别外传", "sk 紧贴中文"),
    ("token是ghp_abcdefghijklmnopqrstuvwxyz012345过期了", "[密钥]", "过期了", "ghp 紧贴中文"),
    ("附件5f2c9a1b8e7d4c3b0a9f6e5d4c3b2a1f下载失败", "[附件]", "下载失败", "hex 紧贴中文"),
    ("密钥AKIAIOSFODNN7EXAMPLE要轮换", "[密钥]", "要轮换", "AKIA 紧贴中文"),
    ("Slack的xoxb-1234567890-abcdefghij失效", "[密钥]", "失效", "xox 紧贴中文"),
    ("邮箱someone@example.com发我", "[邮箱]", "发我", "邮箱紧贴中文"),
    ("发给someone@example.com。", "[邮箱]", "发给", "邮箱后紧跟句号"),
]
for text, expect, tail, label in glued_cases:
    clean, hits = tutor.redact(text)
    harness.check(f"①d {label} 脱掉了", expect in clean and hits >= 1, f"{clean} / {hits}")
    harness.check(f"①d {label} 中文没被吞", tail in clean, clean)
    harness.check(f"①d {label} 原文没留下", text not in clean, clean)
    harness.check(f"①d {label} 只换 1 处", hits == 1, str(hits))

print("①e 宽字符边界不许反过来误伤")
# 换环视最容易凿出的新洞：把英文单词里嵌着的合法串也认了。
for text, label in [
    ("task-abcdefghijklmnopqrstuvwxyz", "sk- 前紧贴字母不认"),
    ("disk-abcdefghijklmnopqrstuvwxyz123456", "disk- 不是 sk-"),
    ("shortsk-abcdefghijklmnopqrstuvwxyz", "sk- 前紧贴字母不认（变体）"),
    ("ghp-abcdefghijklmnopqrstuvwxyz012345", "ghp- 不是 ghp_"),
    ("xghp_abcdefghijklmnopqrstuvwxyz012345", "ghp_ 前紧贴字母不认"),
    ("AKIAIOSFODNN7EXAMPLEX", "AKIA 后紧贴字母不认"),
    ("xAKIAIOSFODNN7EXAMPLE", "AKIA 前紧贴字母不认"),
    # ⚠️ xox **没有**合格的「右边界不认」反方向，刻意不写：
    #    它的字符类 `[A-Za-z0-9-]` 里含 `-`，而 `-` 不在 `[A-Za-z0-9_]` 里，
    #    所以 `xoxb-1234567890-abcdefghij_x` 会**回溯**到 `xoxb-1234567890` 命中
    #    （右邻是 `-`）。实测在旧 `\b` 实现下同样命中——这是 fail-safe 方向的
    #    「部分脱敏」，不是缺陷。硬写成 `hits == 0` 会是一条**假断言**。
    ("5f2c9a1b8e7d4c3b0a9f6e5d4c3b2a1fg", "32hex 后紧贴字母不认"),
]:
    clean, hits = tutor.redact(text)
    harness.check(f"①e {label}", hits == 0 and clean == text, f"{clean} / {hits}")

print("② 干净的话不动")
clean_text = "先判型是不是 0/0，再检查洛必达的三条前提"
out, hits = tutor.redact(clean_text)
harness.check("零替换", hits == 0, str(hits))
harness.check("原文不变", out == clean_text, out)
for math_text in ("$x^2 + 1$", "1/2", "极限 lim x→0 sin(x)/x = 1", r"洛必达 \frac{0}{0}"):
    _, math_hits = tutor.redact(math_text)
    harness.check(f"数学内容零替换：{math_text}", math_hits == 0, str(math_hits))

print("②b 协议行与空输入")
_, marker_hits = tutor.redact("@@TUTOR action=plan goal=学会求导")
harness.check("协议行不被脱敏", marker_hits == 0, str(marker_hits))
harness.check("redact(None) 安全", tutor.redact(None) == ("", 0), str(tutor.redact(None)))
harness.check('redact("") 安全', tutor.redact("") == ("", 0), str(tutor.redact("")))
# ⚠️ 第一版夹具写成 `"a" * 200`，被 [附件] 命中——**那不是实现的错**：
#    `a` 是 hex 字符，200 个 a 就是一个 200 位的十六进制串，本来就是高熵 id 的形状。
#    正常长文本用中文（中文不落在 [0-9a-f] 里）。
long_clean = "这是一段很长的正常句子，" * 12
harness.check("长正常文本零替换", tutor.redact(long_clean)[1] == 0, str(tutor.redact(long_clean)[0][:40]))
harness.check("返回二元组", isinstance(tutor.redact("x"), tuple) and len(tutor.redact("x")) == 2,
              str(tutor.redact("x")))

print("③ 一条里多处命中，计数是总和")
out2, hits2 = tutor.redact("在 C:\\a\\b.py 里，key sk-abcdefghijklmnopqrstuvwxyz 和 someone@x.com")
harness.check("3 处", hits2 == 3, f"{hits2} / {out2}")
harness.check("三处都换了", "[路径]" in out2 and "[密钥]" in out2 and "[邮箱]" in out2, out2)
harness.check("没有残留原文片段",
              "C:\\a\\b.py" not in out2 and "abcdefghijklmnopqrstuvwxyz" not in out2 and "someone" not in out2,
              out2)

print("④ 预算：第 N+1 次在动手之前就拒绝")
cfg = tutor.TutorConfig(research_per_step=2)
st = tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")])
for i in range(1, 3):
    st, n = tutor.apply_actions(st, [tutor.Action("research", {"query": f"第{i}次"})],
                                text="查一下", user_text="嗯", has_images=False, seq=i, cfg=cfg)
    harness.check(f"第 {i} 次允许", st.research.get("换元#1") == i, str(st.research))
    harness.check(f"第 {i} 次有提示", any("没有联网" in x for x in n), str(n))
harness.check("两次各记一条事件", len([e for e in st.events if e["kind"] == "research"]) == 2,
              str(st.events))
harness.check("计数上限就是配置值", st.research.get("换元#1") == cfg.research_per_step, str(st.research))
harness.check("预算剩 0", tutor.research_budget_left(st, cfg) == 0, str(tutor.research_budget_left(st, cfg)))

# 被拒的那次**连脱敏都没做**：只断言计数不变，挡不住「先算 clean 再拒绝」的实现，
# 而「先算 clean」在真联网版本里就等于已经为一次被拒的请求付了准备成本。
_calls = {"n": 0}
_real_redact = tutor.redact


def _counting_redact(text):
    _calls["n"] += 1
    return _real_redact(text)


tutor.redact = _counting_redact
try:
    st3, n3 = tutor.apply_actions(st, [tutor.Action("research", {"query": "第3次"})],
                                  text="再查", user_text="嗯", has_images=False, seq=10, cfg=cfg)
finally:
    tutor.redact = _real_redact
harness.check("第 3 次被拒（计数不变）", st3.research.get("换元#1") == 2, str(st3.research))
harness.check("提示写清用完", any("用完" in x for x in n3), str(n3))
harness.check("被拒不记事件", len(st3.events) == len(st.events), f"{len(st3.events)} vs {len(st.events)}")
harness.check("被拒不追加 research 事件",
              len([e for e in st3.events if e["kind"] == "research"]) == 2, str(st3.events))
harness.check("被拒的那次连脱敏都没做（拒绝在动手之前）", _calls["n"] == 0, str(_calls))
harness.check("被拒也不写进 state.research 的新键", set(st3.research) == {"换元#1"}, str(st3.research))

print("④b 同一轮连发两条：第一条照常、第二条被预算挡住")
st_double = tutor.TutorState(phase="WAIT_FEEDBACK",
                             steps=[tutor.Step(section="换元", standard="s")],
                             research={"换元#1": 1})
st_db, n_db = tutor.apply_actions(
    st_double, [tutor.Action("research", {"query": "第四条"}),
                tutor.Action("research", {"query": "第五条"})],
    text="一次查两下", user_text="嗯", has_images=False, seq=11, cfg=cfg,
)
harness.check("连发也不越界", st_db.research.get("换元#1") == 2, str(st_db.research))
harness.check("第一条照常（有「没有联网」）", any("没有联网" in x for x in n_db), str(n_db))
harness.check("第二条被挡（有「用完」）", any("用完" in x for x in n_db), str(n_db))
harness.check("只记了一条事件",
              len([e for e in st_db.events if e["kind"] == "research"]) == 1, str(st_db.events))

print("⑤ 换步重置")
st4 = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="a"), tutor.Step(section="回代", standard="b")],
    current=1, research={"换元#1": 2},
)
harness.check("新步预算满额", tutor.research_budget_left(st4, cfg) == 2, str(tutor.research_budget_left(st4, cfg)))
st5, n5 = tutor.apply_actions(st4, [tutor.Action("research", {"query": "回代查一次"})],
                              text="查", user_text="嗯", has_images=False, seq=12, cfg=cfg)
harness.check("新步重新计次", st5.research.get("回代#2") == 1, str(st5.research))
harness.check("旧步计数原样保留", st5.research.get("换元#1") == 2, str(st5.research))
harness.check("新步满配额不会被老步影响",
              tutor.research_budget_left(st5, cfg) == 1, str(tutor.research_budget_left(st5, cfg)))

print("⑥ 检索失败不自动降级（口径）")
harness.check("没有「失败 → 降级」的直通路径",
              "检索失败" not in inspect.getsource(tutor.apply_actions),
              "见 spec B12：失败只记一条，是否降级由核查决定")
harness.check("apply_actions 源码里根本不提 research 的判定",
              "research" not in inspect.getsource(tutor.apply_actions))
harness.check("research 不是证据（不进 evidence）", "research" not in tutor._EVIDENCE_KIND,
              str(tutor._EVIDENCE_KIND))
harness.check("相位没被检索改掉", st5.phase == "WAIT_FEEDBACK", st5.phase)
# ⚠️ 上一版拿 `st4.fails`（**空字典**）做对照 —— 「检索顺手清掉失败计数」那个变异
#    SUIVIVE 了，因为清空一个空字典看不出任何差别。夹具必须**带着非默认值**进、
#    原样带出来，否则这条断言是空守卫（R49-2 同型）。
dirty = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="s")],
    fails={"换元#1": 2}, missed_verifies=1, research={"换元#1": 0},
)
after_research, _ = tutor.apply_actions(dirty, [tutor.Action("research", {"query": "查一下"})],
                                        text="查", user_text="嗯", has_images=False, seq=14, cfg=cfg)
harness.check("失败计数没被检索改掉", after_research.fails == {"换元#1": 2}, str(after_research.fails))
harness.check("missed_verifies 没被检索改掉", after_research.missed_verifies == 1,
              str(after_research.missed_verifies))
harness.check("相位仍是 WAIT_FEEDBACK（没被检索降级）", after_research.phase == "WAIT_FEEDBACK",
              after_research.phase)
harness.check("degraded_reason 仍为空（没被检索降级）", after_research.degraded_reason is None,
              str(after_research.degraded_reason))
harness.check("检索没有往 fails 里加东西", after_research.fail_count("换元#1") == 2,
              str(after_research.fail_count("换元#1")))

print("⑦ 检索词里的路径先脱敏再记")
st6, _ = tutor.apply_actions(
    tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")]),
    [tutor.Action("research", {"query": "C:\\Users\\qwe\\a.py 报错"})],
    text="查", user_text="嗯", has_images=False, seq=11, cfg=cfg,
)
event = [e for e in st6.events if e["kind"] == "research"][0]
harness.check("存下来的 query 已脱敏", "[路径]" in event["query"], str(event["query"]))
harness.check("记了替换次数", event["redacted"] >= 1, str(event["redacted"]))
harness.check("原文路径一个字都没留", "qwe" not in event["query"] and "a.py" not in event["query"],
              str(event["query"]))
harness.check("事件带着步身份", event.get("step") == "换元#1", str(event))
harness.check("事件带着 seq", event.get("seq") == 11, str(event))

print("⑦b 先脱敏再截断（顺序反了会留下半截 key）")
# 110 字前缀 + 一个 35 字的 key：key 从第 111 字开始、跨过 120 的截断线。
# 先脱敏 → 115 字，key 原地变成 [密钥]；先截断 → 只剩 "sk-abcdef"，正则匹配不到。
straddling = "查" * 110 + " sk-abcdefghijklmnopqrstuvwxyz123456"
st7, _ = tutor.apply_actions(
    tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")]),
    [tutor.Action("research", {"query": straddling})],
    text="查", user_text="嗯", has_images=False, seq=13, cfg=cfg,
)
event7 = [e for e in st7.events if e["kind"] == "research"][0]
harness.check("query 截到 120 字", len(event7["query"]) <= 120, str(len(event7["query"])))
harness.check("跨界的 key 仍被完整脱敏", "[密钥]" in event7["query"], str(event7["query"][-20:]))
harness.check("没有留下半截 key", "sk-" not in event7["query"], str(event7["query"][-30:]))
harness.check("脱敏计数是 1", event7["redacted"] == 1, str(event7["redacted"]))

print("⑧ 注册前后行为不同（R44：没 handler 时动作被静默丢弃）")
st8 = tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")])
harness.check("_HANDLERS 里注册了 research", tutor._HANDLERS.get("research") is tutor._handle_research,
              str(sorted(tutor._HANDLERS)))
_saved = tutor._HANDLERS.pop("research")
try:
    gone, n8 = tutor.apply_actions(st8, [tutor.Action("research", {"query": "洛必达"})],
                                   text="查", user_text="嗯", has_images=False, seq=30, cfg=cfg)
finally:
    tutor._HANDLERS["research"] = _saved
harness.check("未注册 → 报未知动作", any("未知动作" in x for x in n8), str(n8))
harness.check("未注册 → 不计次", gone.research == {}, str(gone.research))
harness.check("未注册 → 不记事件", not any(e["kind"] == "research" for e in gone.events), str(gone.events))
harness.check("未注册 → 相位不变", gone.phase == "WAIT_FEEDBACK", gone.phase)
done, n8b = tutor.apply_actions(st8, [tutor.Action("research", {"query": "洛必达"})],
                                text="查", user_text="嗯", has_images=False, seq=30, cfg=cfg)
harness.check("注册后同一输入计次", done.research == {"换元#1": 1}, str(done.research))
harness.check("注册后同一输入记事件", any(e["kind"] == "research" for e in done.events), str(done.events))
harness.check("注册后不再报未知动作", not any("未知动作" in x for x in n8b), str(n8b))

print("⑨ 回退清检索配额（T7-C2：回退是重做，配额该复位）")
st9 = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="a"),
           tutor.Step(section="回代", standard="b"),
           tutor.Step(section="验算", standard="c")],
    current=2,
    research={"换元#1": 1, "回代#2": 2, "验算#3": 1, "无序号": 4},
    fails={"换元#1": 1, "回代#2": 2},
)
b9, n9 = tutor.apply_actions(st9, [tutor.Action("back", {"step": "2"})],
                             text="回到第二步", user_text="重来", has_images=False, seq=20, cfg=cfg)
harness.check("退到第 2 步", b9.current == 1 and b9.phase == "WAIT_FEEDBACK", f"{b9.current}/{b9.phase}")
harness.check("目标步及之后的配额清掉", b9.research == {"换元#1": 1, "无序号": 4}, str(b9.research))
harness.check("目标步之前的一律保留", b9.research.get("换元#1") == 1, str(b9.research))
harness.check("坏 key 不被误清", b9.research.get("无序号") == 4, str(b9.research))
# cfg.research_per_step 是 2（④ 段定的），第 2 步清完 → 满额就是 2
harness.check("目标步预算满额（= 配置上限）",
              tutor.research_budget_left(b9, cfg) == cfg.research_per_step,
              str(tutor.research_budget_left(b9, cfg)))
harness.check("回退提示仍写明作废", any("作废" in x for x in n9), str(n9))

print("⑨b 退不回去时不碰配额")
one9 = tutor.TutorState(phase="WAIT_FEEDBACK",
                        steps=[tutor.Step(section="换元", standard="a")], current=0,
                        research={"换元#1": 2})
first9, n9b = tutor.apply_actions(one9, [tutor.Action("back", {})],
                                  text="退回去", user_text="嗯", has_images=False, seq=21, cfg=cfg)
harness.check("第 1 步退不回去", first9.current == 0, str(first9.current))
harness.check("配额一点没动", first9.research == {"换元#1": 2}, str(first9.research))
harness.check("提示写明退不回去", any("退不回去" in x for x in n9b), str(n9b))

print("⑨c 回退后配额真的能再用满（清配额 ≠ 清事件）")
harness.check("回退后目标步计数归零", b9.research.get("回代#2", 0) == 0, str(b9.research))
for i in range(1, cfg.research_per_step + 1):
    b9, _ = tutor.apply_actions(b9, [tutor.Action("research", {"query": f"重做查{i}"})],
                                text="查", user_text="嗯", has_images=False, seq=22 + i, cfg=cfg)
harness.check("重做时能用满配额", b9.research.get("回代#2") == cfg.research_per_step, str(b9.research))
harness.check("重做时的 research 事件就是那 2 条",
              len([e for e in b9.events if e["kind"] == "research"]) == cfg.research_per_step,
              str([e["kind"] for e in b9.events]))

print("⑩ 预算边界")
cfg0 = tutor.TutorConfig(research_per_step=0)
st10, n10 = tutor.apply_actions(
    tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")]),
    [tutor.Action("research", {"query": "一次都不许"})],
    text="查", user_text="嗯", has_images=False, seq=30, cfg=cfg0,
)
harness.check("上限 0 → 第一次就拒", st10.research == {}, str(st10.research))
harness.check("上限 0 → 不记事件", not any(e["kind"] == "research" for e in st10.events), str(st10.events))
harness.check("上限 0 → 提示写清用完", any("用完" in x for x in n10), str(n10))
harness.check("上限 0 → 剩余钳到 0", tutor.research_budget_left(st10, cfg0) == 0,
              str(tutor.research_budget_left(st10, cfg0)))
over = tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")],
                        research={"换元#1": 9})
harness.check("用超了也钳到 0（不返回负数）", tutor.research_budget_left(over, cfg) == 0,
              str(tutor.research_budget_left(over, cfg)))
fresh = tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")])
harness.check("没查过 → 满额", tutor.research_budget_left(fresh, cfg) == 2,
              str(tutor.research_budget_left(fresh, cfg)))
harness.check("缺省配置是 3", tutor.TutorConfig().research_per_step == 3,
              str(tutor.TutorConfig().research_per_step))

print("⑪ 空检索词不耗预算")
for label, args in (("空串", {"query": ""}), ("纯空白", {"query": "   "}), ("缺键", {})):
    st11, n11 = tutor.apply_actions(
        tutor.TutorState(phase="WAIT_FEEDBACK", steps=[tutor.Step(section="换元", standard="s")]),
        [tutor.Action("research", args)],
        text="查", user_text="嗯", has_images=False, seq=31, cfg=cfg,
    )
    harness.check(f"{label} → 不计次", st11.research == {}, str(st11.research))
    harness.check(f"{label} → 不记事件", not any(e["kind"] == "research" for e in st11.events),
                  str(st11.events))
    harness.check(f"{label} → 提示要检索词", any("检索词" in x for x in n11), str(n11))
    harness.check(f"{label} → 相位不变", st11.phase == "WAIT_FEEDBACK", st11.phase)

print("⑫ DEGRADED 里检索：允许，且不把相位改回来")
st12 = tutor.TutorState(phase="DEGRADED", degraded_reason="无法判断",
                        steps=[tutor.Step(section="换元", standard="s")])
d12, n12 = tutor.apply_actions(st12, [tutor.Action("research", {"query": "查一下"})],
                               text="查", user_text="嗯", has_images=False, seq=32, cfg=cfg)
harness.check("DEGRADED 放行 research", d12.research.get("换元#1") == 1, str(d12.research))
harness.check("相位仍是 DEGRADED", d12.phase == "DEGRADED", d12.phase)
harness.check("降级原因没被抹掉", d12.degraded_reason == "无法判断", str(d12.degraded_reason))
harness.check("有正常提示", any("没有联网" in x for x in n12), str(n12))

print("⑬ 相位门：VERIFY / PAUSED / COMPLETE / INIT 里 research 被拒，且不耗预算")
for phase in ("VERIFY", "PAUSED", "COMPLETE", "INIT"):
    st13 = tutor.TutorState(phase=phase, steps=[tutor.Step(section="换元", standard="s")],
                            research={"换元#1": 1})
    rej13, n13 = tutor.apply_actions(st13, [tutor.Action("research", {"query": "查"})],
                                     text="查", user_text="嗯", has_images=False, seq=33, cfg=cfg)
    harness.check(f"{phase} 里被拒", rej13.research == {"换元#1": 1}, str(rej13.research))
    harness.check(f"{phase} 里相位不变", rej13.phase == phase, rej13.phase)
    harness.check(f"{phase} 里拒绝有话说", any("不接受" in x for x in n13), str(n13))
harness.check("WAIT_FEEDBACK 的白名单里有 research",
              "research" in tutor.PHASE_ACTIONS["WAIT_FEEDBACK"],
              str(sorted(tutor.PHASE_ACTIONS["WAIT_FEEDBACK"])))
harness.check("DEGRADED 的白名单里有 research",
              "research" in tutor.PHASE_ACTIONS["DEGRADED"],
              str(sorted(tutor.PHASE_ACTIONS["DEGRADED"])))

print("⑭ 状态块与检索记账一致")
used_state = tutor.TutorState(phase="WAIT_FEEDBACK",
                              steps=[tutor.Step(section="换元", standard="s")],
                              research={"换元#1": 2})
harness.check("状态块写了已检索次数", "已检索 2/2" in tutor.render_state(used_state, cfg),
              tutor.render_state(used_state, cfg))
blank_state = tutor.TutorState(phase="WAIT_FEEDBACK",
                               steps=[tutor.Step(section="换元", standard="s")])
harness.check("没查过就不写检索缓存行", "检索缓存" not in tutor.render_state(blank_state, cfg),
              tutor.render_state(blank_state, cfg))
# 回退把**当前步**的配额清掉 → 状态块就不该再写「本步已检索 N 次」。
# 用独立夹具（b9 在 ⑨c 已被重新灌满，不能拿来测「已清」）。
back_block_state = tutor.TutorState(
    phase="WAIT_FEEDBACK",
    steps=[tutor.Step(section="换元", standard="a"), tutor.Step(section="回代", standard="b")],
    current=1, research={"换元#1": 1, "回代#2": 2},
)
before_block = tutor.render_state(back_block_state, cfg)
harness.check("回退前状态块写着本步已检索", "【检索缓存】本步已检索 2" in before_block, before_block)
after_block_state, _ = tutor.apply_actions(back_block_state, [tutor.Action("back", {})],
                                           text="退回来", user_text="嗯", has_images=False,
                                           seq=40, cfg=cfg)
after_block = tutor.render_state(after_block_state, cfg)
harness.check("回退清配额后状态块不再写检索缓存", "检索缓存" not in after_block, after_block)

# ── ⑮ 产品路径（R58 的教训：纯函数全绿 ≠ 功能存在，T8 正是在这里发现过死代码）──
print("⑮ 真实 HTTP 一轮：research 在 /turn 上真的记账、真的脱敏、真的用完就拒")
client = harness.client(settings)          # 建表 + 种学科（GC36）
from app import db, store                  # noqa: E402

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
store.set_config(conn, tutor.KEY_RESEARCH, "2")   # 配额走库配置，不是默认值

sid = store.create_session(conn, mid, title="检索记账")
# ⚠️ 必须**两轮**：新会话相位是 INIT，白名单只有 plan / pause（`research` 在
#    WAIT_FEEDBACK / DEGRADED 才放行）。第一轮先 plan 进 WAIT_FEEDBACK，
#    第二轮才谈得上检索。一步到位地在一轮里发 research 会**静默为零**——
#    第一版夹具就是这么错的（HTTP 200 但 `state.research == {}`）。
harness.set_mock_response(
    settings, "chat",
    "【当前板块】换元\n【本步目标】判型\n【请执行】1. 先看是不是 0/0\n【合格标准】你能说清 0/0\n"
    "@@TUTOR action=plan step=1 goal=学会判型",
)
resp0 = client.post(f"/api/chat/{sid}/turn", json={"text": "我想学判型", "extract": False})
harness.check("⑮ 第一轮 /turn HTTP 200", resp0.status_code == 200, str(resp0.status_code))
harness.check("⑮ 第一轮进入 WAIT_FEEDBACK", tutor.fold(conn, sid).phase == "WAIT_FEEDBACK",
              tutor.fold(conn, sid).phase)

# 模型一轮里发三条 research：前两条用满，第三条必须被挡。
harness.set_mock_response(
    settings, "chat",
    "先查一下。\n" +
    "@@TUTOR action=research query=洛必达 三条前提\n" +
    "@@TUTOR action=research query=C:\\Users\\qwe\\notes.md 报错\n" +
    "@@TUTOR action=research query=第三条应该被挡",
)
resp = client.post(f"/api/chat/{sid}/turn", json={"text": "查一下洛必达", "extract": False})
harness.check("⑮ /turn HTTP 200", resp.status_code == 200, str(resp.status_code))
state_http = tutor.fold(conn, sid)
harness.check("⑮ 配额上限来自库配置（2 次用完）", state_http.research.get("换元#1") == 2,
              str(state_http.research))
events_http = [e for e in state_http.events if e["kind"] == "research"]
harness.check("⑮ 只记了两条 research 事件", len(events_http) == 2, str(events_http))
harness.check("⑮ 第一条没有敏感串", events_http[0]["redacted"] == 0, str(events_http[0]))
harness.check("⑮ 第二条的路径在落库前就被换掉", "[路径]" in events_http[1]["query"]
              and "qwe" not in events_http[1]["query"], str(events_http[1]))
harness.check("⑮ 第二条记了替换次数", events_http[1]["redacted"] >= 1, str(events_http[1]))
notes_http = resp.json()["tutor"].get("notes") or []
harness.check("⑮ 用完了有提示", any("用完" in x for x in notes_http), str(notes_http))
harness.check("⑮ 没联网也有提示", any("没有联网" in x for x in notes_http), str(notes_http))
harness.check("⑮ 检索不改相位", state_http.phase == "WAIT_FEEDBACK", state_http.phase)
harness.check("⑮ 检索不进 evidence", store.scalar(
    conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? AND kind LIKE 'tutor%'", (sid,), 0) == 0,
    "research 不是证据")
conn.close()

sys.exit(harness.finish("m16_09_redact"))
