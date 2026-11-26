#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T12：端到端夹具 A–E + 出口 1–9（HTTP → 库 → 下一轮读到相位）。

**每一条都从 HTTP 入口打进去**（`POST /api/chat/{id}/turn` 或 `/stream`），
从 `message.meta_json` / `evidence` / 页面读出来。不许只测 `tutor.py` 的纯函数——
对标项目 `coach_note` 的教训：243 个单测全绿，但 `save` 在真实产品路径上必然失败，
因为测试直接驱动纯核心、绕过了装配。

相对 brief 的修正（逐条见 task-12-report.md §5）：
  * ② 夹具 A：brief 的注释与断言写「一轮 verify 就进 NEXT_STEP」——**错**（R16）。
    `verify` 只把相位推到 `VERIFY`；`advance` 才推步。夹具改成**两步计划**，
    显式断言 `verify` 后**不是** NEXT_STEP，第二次 `advance` 才是。
  * ③ 夹具 B：brief 覆盖的是 T6 硬前置 2（`evidence=none` → 只能「无法判断」），
    **不是 D6**（R17）。补 ③b：正文写了【核查结果】但整行都没标记 → 状态不变。
  * ⑤ 夹具 D：brief 的第一次 verify 没带 `evidence=user`，被白名单降级成
    「无法判断」→ 它「旧通过作废」的断言**空转**（从来没有过一个「通过」）。
    改成带 `evidence=user` 的真通过，并先断言它**确实**是「通过」再回退。
  * ⑥ 夹具 E：同上，brief 的 verify 全缺 `evidence=user`，整条链注定 DEGRADED；
    改成真通过后暂停/恢复，断言证据不作废。
  * ⑪ 新增 R15：`missed_verifies` 的两种失败形态（有结果没落盘 / 有标记没内容）
    各喂一遍，并证明**同一轮不会两条都计**（互斥）。
  * ①⑦⑧⑨ 补足：九条工程出口各有至少一条 HTTP 级断言（出口 1/7 用抓请求体，
    出口 8 走真 `extract=True` 后台抽卡，出口 9 走 `/turn` + `/stream` 两条入口）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, prompts, store
from app.services import chat as chat_svc
from app.services import tutor

conn = db.connect(settings.db_path)
# `client` 已在上面建过 → 表已建、学科已种（subject 只在 create_app 里 ensure_subject）
math = store.get_subject(conn, "math")
mid = int(math["id"])

STEP1 = ("【当前板块】判型\n【本步目标】先判型再动手\n【请执行】1. 把 x=0 代进去看看\n"
         "【预期结果】得到 0/0\n【请反馈】文字\n【合格标准】你能说出为什么不能直接代\n")
STEP2 = ("【当前板块】换元\n【本步目标】把 dx 换成 du\n【请执行】2. 令 u=x+1 再积\n"
         "【预期结果】只剩 u\n【请反馈】文字\n【合格标准】你能写出 du=dx\n")
VERIFY_OK = "【核查结果】通过\n【原因】你确实看出是 0/0 了\n@@TUTOR action=verify verdict=通过 evidence=user"


def fresh(title: str) -> int:
    return store.create_session(conn, mid, title=title)


def turn(sid: int, text: str, *, reply: str, extract: bool = False) -> dict:
    harness.set_mock_response(settings, "chat", reply)
    resp = client.post(f"/api/chat/{sid}/turn", json={"text": text, "extract": extract})
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


def state_of(sid: int) -> tutor.TutorState:
    row = store.latest_tutor_meta(conn, sid)
    return tutor.TutorState.load((row or {}).get("tutor"))


def capture_turn(sid: int, text: str, *, reply: str):
    """打一轮，同时抓走**真正发给模型**的 messages（HTTP 入口，不直调纯函数）。"""
    sent: list[list[dict]] = []
    orig = chat_svc.complete

    def _capture(task, msgs, *args, **kwargs):
        sent.append(msgs)
        return orig(task, msgs, *args, **kwargs)

    chat_svc.complete = _capture
    try:
        payload = turn(sid, text, reply=reply)
    finally:
        chat_svc.complete = orig
    assert len(sent) == 1, f"应当抓到一次模型调用，实际 {len(sent)}"
    return payload, sent[0]


def body_of(messages: list[dict]) -> str:
    last = [m for m in messages if m["role"] == "user"][-1]
    return last["content"] if isinstance(last["content"], str) else last["content"][0]["text"]


def tutor_evidence(sid: int, kind: str) -> int:
    return int(db.scalar(
        conn,
        "SELECT COUNT(*) FROM evidence WHERE session_id = ? AND kind = ?",
        (sid, kind),
        0,
    ))


print("① 出口 1：人设 ≥3,500 字符，含六段标签与四条铁律（抓 HTTP 请求体）")
sid_p = fresh("人设")
_, sent_p = capture_turn(sid_p, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
system_p = next(m["content"] for m in sent_p if m["role"] == "system")
harness.check("system ≥ 3,500 字符（R1 校准后的门槛）", len(system_p) >= 3500, f"len={len(system_p)}")
for label in tutor.SIX_LABELS:
    harness.check(f"人设含【{label}】", f"【{label}】" in system_p)
harness.check("人设含四个核查标签", all(f"【{x}】" in system_p for x in tutor.VERIFY_LABELS))
for law in ("一次只给一步", "绝不代做", "不臆造", "不假装"):
    harness.check(f"人设含铁律「{law}」", law in system_p)
harness.check("人设含文本协议", "@@TUTOR action=" in system_p)
harness.check("人设不是回退档", len(system_p) > len(prompts.load("chat_system_min")) * 5,
              f"{len(system_p)} vs {len(prompts.load('chat_system_min'))}")
harness.check("状态块进了 user 正文、没进 system",
              "（第 1/1 步）" not in system_p and "【核查结论】" not in system_p, system_p[:80])

print("② 出口 2 · 夹具 A：两步计划——verify 只到 VERIFY，advance 才到 NEXT_STEP")
# R16：`verify → VERIFY → advance → NEXT_STEP` 是**两步走**。一轮 verify 只把相位
# 推到 VERIFY；不许把这里写成「一轮 verify 就进 NEXT_STEP」。
sid_a = fresh("夹具A")
turn(sid_a, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1 goal=弄懂洛必达")
s = state_of(sid_a)
harness.check("计划受理 → WAIT_FEEDBACK", s.phase == "WAIT_FEEDBACK", s.phase)
harness.check("合格标准落库（计划受理锁）", s.steps[0].standard == "你能说出为什么不能直接代",
              s.steps[0].standard)
harness.check("正文剥掉标记",
              all("@@TUTOR" not in (m["content"] or "") for m in store.list_messages(conn, sid_a)), "")
turn(sid_a, "我先把第二步也规划一下", reply=STEP2 + "@@TUTOR action=plan step=2")
turn(sid_a, "还是从第一步开始", reply=STEP1 + "@@TUTOR action=plan step=1")
s = state_of(sid_a)
harness.check("两步计划、指针在第一步", (s.total, s.current) == (2, 0), f"{s.total}/{s.current}")
# 计划受理锁：同一步的【合格标准】只认第一次写进来的那一份。
LOCKED = "你能说出为什么不能直接代"
REWRITTEN = STEP1.replace(LOCKED, "你能说出 0/0 是怎么来的") + "@@TUTOR action=plan step=1"
p_lock, _ = capture_turn(sid_a, "换个说法重新说一下第一步", reply=REWRITTEN)
s = state_of(sid_a)
harness.check("合格标准被锁住（第二次 plan 改不掉）", s.steps[0].standard == LOCKED,
              f"{s.steps[0].standard!r}")
harness.check("受理锁有如实说明", any("已锁定" in n for n in (p_lock.get("tutor") or {}).get("notes") or []),
              str(p_lock.get("tutor")))
harness.check("换措辞不膨胀步数（仍是 2 步）", s.total == 2, str(s.total))
turn(sid_a, "我代进去了，是 0/0", reply=VERIFY_OK)
s = state_of(sid_a)
harness.check("verify 后相位是 VERIFY", s.phase == "VERIFY", s.phase)
harness.check("verify 本身**不推进**（不是 NEXT_STEP）", s.phase != "NEXT_STEP", s.phase)
harness.check("指针没动", s.current == 0, str(s.current))
row_v = db.one(
    conn,
    "SELECT grade, grade_kind, node_id IS NULL AS no_node FROM evidence "
    "WHERE session_id = ? AND kind = 'tutor_verify' ORDER BY id DESC LIMIT 1",
    (sid_a,),
)
harness.check("通过落了 evidence（grade=1.0 binary）",
              row_v is not None and row_v["grade"] == 1.0 and row_v["grade_kind"] == "binary", str(row_v))
turn(sid_a, "那下一步呢", reply="@@TUTOR action=advance")
s = state_of(sid_a)
harness.check("第二步 advance 才进 NEXT_STEP", s.phase == "NEXT_STEP", s.phase)
harness.check("指针走到第二步", s.current == 1, str(s.current))
# 第 2 步还没有核查记录——此时 advance 在合法相位里，但必须被「没有通过/跳过」拦住。
turn(sid_a, "再往下走吧", reply="@@TUTOR action=advance")
s = state_of(sid_a)
harness.check("第 2 步没核就再推 → 不动（相位门放行，是判定闸挡的）",
              (s.phase, s.current) == ("NEXT_STEP", 1), f"{s.phase}/{s.current}")

print("②b 夹具 A 另一半：模型漏输出标记 → 状态不变 + 下一轮状态块点出来")
sid_ab = fresh("漏标记")
turn(sid_ab, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
turn(sid_ab, "我算完了，你看看", reply="看起来你做得不错，我们继续下一步吧。")
sab = state_of(sid_ab)
harness.check("相位不变", sab.phase == "WAIT_FEEDBACK", sab.phase)
harness.check("没有 verify 证据", tutor_evidence(sid_ab, "tutor_verify") == 0, "")
harness.check("也不计漏标记（正文没声称核查结果）", sab.missed_verifies == 0, str(sab.missed_verifies))
block_ab = tutor.render_state(sab, tutor.load_config(conn)[0])
harness.check("下一轮块里点出「还没有落盘结论」", "还没有落盘结论" in block_ab, block_ab[:300])
harness.check("并说明正文里写不算",
              "正文里写不算" in block_ab and "action=verify" in block_ab, block_ab[:300])

print("③ 出口 3 · 夹具 B（前半）：verify 说要通过、正文却没有【核查结果】→ 不受理")
# ⚠️ brief 的夹具 B 回复是纯标记（没有【核查结果】段），走到的是 **T6 硬前置 1**
#    （连落盘都没有），不是 `evidence=none`（硬前置 2）。两条都要喂一遍：
#    前置 1 这里，前置 2 在 ③b；R17 说的「夹具 B 覆盖前置 2」靠 ③b 才真的成立。
sid_b = fresh("夹具B-前置1")
turn(sid_b, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
turn(sid_b, "好了", reply="@@TUTOR action=verify verdict=通过 evidence=none")
sb = state_of(sid_b)
harness.check("不进 VERIFY", sb.phase != "VERIFY", sb.phase)
harness.check("相位原地不动（判定根本没落盘）", sb.phase == "WAIT_FEEDBACK", sb.phase)
harness.check("一条核查证据都没写", tutor_evidence(sid_b, "tutor_verify") == 0, "")
harness.check("计一次漏标记", sb.missed_verifies == 1, str(sb.missed_verifies))

print("③b 夹具 B（后半，T6 前置 2）：正文说通过但 evidence=none → 只能「无法判断」")
sid_b2 = fresh("夹具B-前置2")
turn(sid_b2, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
# ⚠️ 用户那句**不能是「好了 / 做完了」**：那会同时踩中硬前置 3（声称完成 + 没贴东西），
#    把前置 2 的变异体兜住 —— 实测 M5 存活正是这个原因。这句带内容，只可能由前置 2 改判。
turn(sid_b2, "我按你说的把 x=0 代进去了，算出来是 0/0",
     reply="【核查结果】通过\n【原因】看着对\n"
           "@@TUTOR action=verify verdict=通过 evidence=none")
sb2 = state_of(sid_b2)
harness.check("改判「无法判断」→ DEGRADED（不是 VERIFY）",
              sb2.phase == "DEGRADED", sb2.phase)
v_b2 = tutor.verdict_for(sb2) or {}
harness.check("落盘的是「无法判断」", v_b2.get("verdict") == "无法判断", str(v_b2))
harness.check("没有 grade=1.0 的核查证据",
              int(db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? "
                                  "AND kind='tutor_verify' AND grade = 1.0", (sid_b2,), 0)) == 0, "")
row_b = db.one(conn, "SELECT grade, grade_kind FROM evidence WHERE session_id = ? "
                     "AND kind='tutor_verify' ORDER BY id DESC LIMIT 1", (sid_b2,))
harness.check("落成「无法判断」：grade IS NULL / grade_kind=none",
              row_b is not None and row_b["grade"] is None and row_b["grade_kind"] == "none", str(row_b))
harness.check("没记失败（证据缺省不等于做错）", sb2.fail_count() == 0, str(sb2.fails))

print("③b D6（R17）：正文写了【核查结果】但整行都没标记 → 状态不变、计一次漏标记")
sid_d6 = fresh("D6")
turn(sid_d6, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
p_d6, _ = capture_turn(
    sid_d6, "我算出来了，你帮我看看对不对",
    reply="【核查结果】通过\n【原因】你看出是 0/0 了，这步没问题。",
)
s_d6 = state_of(sid_d6)
harness.check("相位不变（正文写不算）", s_d6.phase == "WAIT_FEEDBACK", s_d6.phase)
harness.check("没落 verify 证据", tutor_evidence(sid_d6, "tutor_verify") == 0, "")
harness.check("漏标记计一次", s_d6.missed_verifies == 1, str(s_d6.missed_verifies))
harness.check("响应里如实说明为什么没认", any("没有落盘" in n for n in (p_d6.get("tutor") or {}).get("notes") or []),
              str(p_d6.get("tutor")))

print("④ 出口 4 · 夹具 C：连回三次「还是不行」→ 失败计数 3 → 状态块出现【强制出口】")
sid_c = fresh("夹具C")
turn(sid_c, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
for _ in range(3):
    turn(sid_c, "还是不行", reply="再想想，先看他分母是不是也趋零。")
sc = state_of(sid_c)
harness.check("失败计数 = 3", sc.fail_count() == 3, str(sc.fails))
harness.check("失败记在当前步 key 上", sc.fails.get(sc.step_key) == 3, str(sc.fails))
cfg_c = tutor.load_config(conn)[0]
block_c = tutor.render_state(sc, cfg_c)
tail_c = block_c[-400:]
harness.check("【强制出口】出现", "【强制出口】" in block_c, tail_c)
harness.check("三选一写全", all(w in tail_c for w in ("跳过", "暂停", "换个目标")), tail_c)
harness.check("阈值数字也对", f"（3/{cfg_c.failure_threshold}）" in block_c, tail_c)
info_c = client.get(f"/api/chat/{sid_c}/tutor").json()
harness.check("服务端说该给出口（show_escape）", info_c["show_escape"] is True, str(info_c))
harness.check("阈值到了（at_threshold）", info_c["at_threshold"] is True, str(info_c))
harness.check("服务端的失败数是 3", info_c["fails"] == 3, str(info_c))

print("⑤ 出口 5 · 夹具 D：回退到第 1 步后，第 2 步的旧「通过」不再计入")
sid_d = fresh("夹具D")
turn(sid_d, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
turn(sid_d, "再加一步", reply=STEP2 + "@@TUTOR action=plan step=2")
sd = state_of(sid_d)
harness.check("到第 2 步", (sd.current, sd.total) == (1, 2), f"{sd.current}/{sd.total}")
turn(sid_d, "我把第二步做完了，du=dx", reply=VERIFY_OK)
sd = state_of(sid_d)
v2 = tutor.verdict_for(sd, "换元#2")
harness.check("第 2 步**真的**判过了（否则下面那条是空转）",
              v2 is not None and tutor.norm_verdict(v2.get("verdict", "")) == "通过", str(v2))
turn(sid_d, "回到第一步", reply="@@TUTOR action=back step=1")
sd = state_of(sid_d)
harness.check("退到第 1 步", sd.current == 0, str(sd.current))
harness.check("旧「通过」作废（effective_events 只认最后一次 back 之后的）",
              tutor.verdict_for(sd, "换元#2") is None, str(tutor.verdict_for(sd, "换元#2")))
harness.check("第 1 步本来就没有结论", tutor.verdict_for(sd, "判型#1") is None, "")
turn(sid_d, "继续", reply="@@TUTOR action=advance")
sd = state_of(sid_d)
harness.check("没有重核就推不动", sd.current == 0 and sd.phase == "WAIT_FEEDBACK",
              f"{sd.current}/{sd.phase}")
# 正控制：重核之后必须能推进——否则上面那条也可能只是「advance 永远坏」
turn(sid_d, "我重新做了一遍，x=0 代进去是 0/0", reply=VERIFY_OK)
turn(sid_d, "继续", reply="@@TUTOR action=advance")
sd = state_of(sid_d)
harness.check("重核之后能推进（正控制）", sd.current == 1 and sd.phase == "NEXT_STEP",
              f"{sd.current}/{sd.phase}")

print("⑥ 出口 6 · 夹具 E：暂停后除 resume 全拒；恢复后证据不作废")
sid_e = fresh("夹具E")
turn(sid_e, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
turn(sid_e, "我代进去了，得到 0/0", reply=VERIFY_OK)
se = state_of(sid_e)
harness.check("先有一个真的「通过」", (tutor.verdict_for(se) or {}).get("verdict") == "通过",
              str(tutor.verdict_for(se)))
harness.check("夹具前置：证据 1 条", tutor_evidence(sid_e, "tutor_verify") == 1, "")
turn(sid_e, "先停一下", reply="@@TUTOR action=pause")
se = state_of(sid_e)
harness.check("PAUSED", se.phase == "PAUSED", se.phase)
turn(sid_e, "继续讲", reply="【核查结果】通过\n【原因】z\n@@TUTOR action=verify verdict=通过 evidence=user")
se = state_of(sid_e)
harness.check("暂停期间 verify 被拒（相位不动）", se.phase == "PAUSED", se.phase)
harness.check("暂停期间**没有**多写证据", tutor_evidence(sid_e, "tutor_verify") == 1, "")
harness.check("暂停期间也没推进", se.current == 0, str(se.current))
turn(sid_e, "继续", reply="@@TUTOR action=resume")
se = state_of(sid_e)
harness.check("回到暂停前的相位 VERIFY", se.phase == "VERIFY", se.phase)
harness.check("证据不作废（与回退相反）", (tutor.verdict_for(se) or {}).get("verdict") == "通过",
              str(tutor.verdict_for(se)))
harness.check("恢复后证据条数仍是 1", tutor_evidence(sid_e, "tutor_verify") == 1, "")

print("⑦ 出口 7：状态块 ≤预算、关键行不裁（HTTP 抓真请求体；超预算走真 trim 分支）")
sid_g7 = fresh("状态块")
turn(sid_g7, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
# 抓**第二轮**：开场那轮状态块只有标题行（还在 INIT / 0 步），测不出「关键行仍在」。
_, sent_7 = capture_turn(sid_g7, "我先把 x=0 代进去了，是 0/0", reply=VERIFY_OK)
block_7 = body_of(sent_7).partition("\n\n")[0]
harness.check("状态块进了正文最前（以【当前板块】开头）",
              body_of(sent_7).startswith("【当前板块】"), body_of(sent_7)[:60])
harness.check("状态块 ≤ 600", len(block_7) <= 600, f"len={len(block_7)}")
harness.check("状态块带步号（是受理后的计划，不是 INIT）", "（第 1/1 步）" in block_7, block_7[:120])
for label in ("【当前板块】", "【请执行】", "【合格标准】", "【核查结论】"):
    harness.check(f"关键行 {label} 在", label in block_7, block_7[:200])

# 真超预算：预算调到下限 300（D8 的配置口），并造出「检索缓存 + 超长跳过提醒」两条可裁行。
# 先断言「不裁就超」——否则下面「裁了」的断言是空的（R53）。不做 back：它会清掉检索计数，
# 夹具就少了那条可裁行（第一版正是栽在这里）。
store.set_config(conn, tutor.KEY_BUDGET, "300")
sid_g7b = fresh("裁剪")
turn(sid_g7b, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
turn(sid_g7b, "先查一下洛必达的前提",
     reply="@@TUTOR action=research query=洛必达 使用前提")
# ⚠️ 跳过理由要够长：`skip` 会把相位推到 NEXT_STEP，`【核查结论】` 那一行随之消失
#    （它只在 WAIT_FEEDBACK / DEGRADED 渲染），实测 12 次重复只有 252 字符、根本没超 300。
turn(sid_g7b, "这步先跳过", reply="@@TUTOR action=skip reason=" + "三次没进展，先往下走，" * 30)
st_trim = tutor.fold(conn, sid_g7b)
cfg_trim = tutor.load_config(conn)[0]
harness.check("预算配置生效（300）", cfg_trim.state_budget == 300, str(cfg_trim.state_budget))
_raw = "\n".join(text for _, text in tutor._state_lines(st_trim, cfg_trim))
harness.check("夹具本身超预算（否则下面的裁剪断言是空的）", len(_raw) > 300, f"raw={len(_raw)}")
harness.check("夹具确实带着两种可裁行",
              "【检索缓存】" in _raw and "【跳过提醒】" in _raw, _raw[:200])
_, sent_7b = capture_turn(sid_g7b, "接着来", reply="好，我们继续。")
block_7b = body_of(sent_7b).partition("\n\n")[0]
harness.check("裁到 ≤ 300", len(block_7b) <= 300, f"len={len(block_7b)}")
harness.check("可裁的【检索缓存】被裁掉", "【检索缓存】" not in block_7b, block_7b)
harness.check("可裁的【跳过提醒】被裁掉", "【跳过提醒】" not in block_7b, block_7b)
for label in ("【当前板块】", "【请执行】", "【合格标准】"):
    harness.check(f"裁剪后关键行 {label} 仍在", label in block_7b, block_7b[:200])
store.set_config(conn, tutor.KEY_BUDGET, "600")

print("⑧ 出口 8：source_quote 逐字校验，编的话落库为 False（HTTP + 真后台抽卡）")
sid_q = fresh("原话校验")
VERBATIM = "先把 x 等于 0 代进去，看到 0/0 再判型"
FAKE = "我早就发现洛必达可以反过来当等价无穷小用"
harness.set_mock_response(
    settings,
    "extract",
    json.dumps(
        {
            "worth_recording": True,
            "reason": "一张逐字引用，一张编的",
            "cards": [
                {
                    "card_type": "move", "title": "判型之前先代一次值",
                    "trigger": "看到分子分母同时趋零", "action": "先代 x=0 确认是 0/0 型",
                    "source_kind": "self", "source_quote": VERBATIM, "source_role": "student",
                    "signal": "self_derived", "value": 0.8,
                },
                {
                    "card_type": "move", "title": "把洛必达反过来用",
                    "trigger": "看到 0/0 型未定式", "action": "反过来套一次等价无穷小",
                    "source_kind": "self", "source_quote": FAKE, "source_role": "student",
                    "signal": "self_derived", "value": 0.8,
                },
            ],
        },
        ensure_ascii=False,
    ),
)
turn(sid_q, f"我自己说一句：{VERBATIM}", reply="对，就按这个顺序来。", extract=True)
cards = db.rows(conn, "SELECT id, title, source_quote, source_quote_verified FROM card "
                      "WHERE session_id = ? ORDER BY id", (sid_q,))
harness.check("后台真的抽出了两张卡（不是静默失败）", len(cards) == 2, str(cards))
by_title = {row["title"]: row for row in cards}
ok = by_title.get("判型之前先代一次值") or {}
bad = by_title.get("把洛必达反过来用") or {}
harness.check("逐字引用 → True(1)", ok.get("source_quote_verified") == 1, str(ok.get("source_quote_verified")))
harness.check("编的话 → False(0)", bad.get("source_quote_verified") == 0, str(bad.get("source_quote_verified")))
page_ok = client.get(f"/card/{ok.get('id')}").text
page_bad = client.get(f"/card/{bad.get('id')}").text
harness.check("卡片页：对上号的是金边", "source-quote is-self" in page_ok, "")
harness.check("卡片页：编的降级为待核", "source-quote is-unverified" in page_bad, "")
harness.check("卡片页：编的**不是**金边", "source-quote is-self" not in page_bad, "")

print("⑨ 出口 9：端到端——/turn 与 /stream 两条入口都从 HTTP 打进、库里有相位")
sid_e9 = fresh("出口9-turn")
turn(sid_e9, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
se9 = state_of(sid_e9)
harness.check("turn 入口：相位落库", se9.phase == "WAIT_FEEDBACK", se9.phase)
# 下一轮必须**从库里读到**相位：状态块里带着第 1/1 步与「还没有落盘结论」
p9, sent9 = capture_turn(sid_e9, "我代进去了，是 0/0", reply=VERIFY_OK)
block9 = body_of(sent9).partition("\n\n")[0]
harness.check("下一轮读到相位（状态块带步号）", "（第 1/1 步）" in block9, block9[:120])
harness.check("下一轮读到「还没有落盘结论」", "还没有落盘结论" in block9, block9[:200])
se9 = state_of(sid_e9)
harness.check("下一轮从 WAIT_FEEDBACK 接受 verify → VERIFY", se9.phase == "VERIFY", se9.phase)

sid_s = fresh("出口9-stream")
harness.set_mock_response(settings, "chat", STEP1 + "@@TUTOR action=plan step=1")
events: list[dict] = []
with client.stream(
    "POST", f"/api/chat/{sid_s}/stream", json={"text": "我想弄懂洛必达", "extract": False}
) as resp:
    harness.check("stream HTTP 200", resp.status_code == 200, str(resp.status_code))
    for line in resp.iter_lines():
        line = line.strip() if isinstance(line, str) else line.decode().strip()
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
kinds = [e.get("type") for e in events]
harness.check("有 user 与 done 事件", "user" in kinds and "done" in kinds, str(kinds))
done = next(e for e in events if e.get("type") == "done")
harness.check("done 里带 tutor 相位", (done.get("tutor") or {}).get("phase") == "WAIT_FEEDBACK",
              str(done.get("tutor")))
ss = state_of(sid_s)
harness.check("stream 入口：相位落库", ss.phase == "WAIT_FEEDBACK", ss.phase)
harness.check("stream 入口：落库正文剥掉标记",
              all("@@TUTOR" not in (m["content"] or "") for m in store.list_messages(conn, sid_s)), "")
turn(sid_s, "我代进去了，是 0/0", reply=VERIFY_OK)
ss = state_of(sid_s)
harness.check("stream 的下一轮也读到相位（VERIFY）", ss.phase == "VERIFY", ss.phase)

print("⑩ 夹具 C 的出口真的能走通：模型 skip → 推进；一键 skip → 零模型调用")
turn(sid_c, "跳过这一步吧", reply="@@TUTOR action=skip reason=三次没进展，先往下走")
sc2 = state_of(sid_c)
harness.check("跳过被记录", tutor.skipped(sc2) is not None, str(tutor.skipped(sc2)))
harness.check("跳过后相位 NEXT_STEP", sc2.phase == "NEXT_STEP", sc2.phase)
harness.check("跳过落了 evidence",
              int(db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE session_id = ? "
                                  "AND kind='tutor_skip' AND grade = 0", (sid_c,), 0)) == 1, "")

sid_k = fresh("一键出口")
turn(sid_k, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
for _ in range(3):
    turn(sid_k, "还是不行", reply="再想想。")
info_k = client.get(f"/api/chat/{sid_k}/tutor").json()
harness.check("服务端说该给出口", info_k["show_escape"] is True, str(info_k))
harness.check("阈值到了", info_k["at_threshold"] is True, f"{info_k['fails']}/{info_k['threshold']}")
hits: list[str] = []
_oc, _os = chat_svc.complete, chat_svc.llm_stream
chat_svc.complete = lambda *a, **k: hits.append("complete") or _oc(*a, **k)
chat_svc.llm_stream = lambda *a, **k: hits.append("stream") or _os(*a, **k)
try:
    esc = client.post(f"/api/chat/{sid_k}/tutor/skip", json={"reason": "三次没进展"})
finally:
    chat_svc.complete, chat_svc.llm_stream = _oc, _os
harness.check("一键跳过 200", esc.status_code == 200, esc.text[:200])
harness.check("一键跳过相位到 NEXT_STEP", esc.json()["phase"] == "NEXT_STEP", str(esc.json()))
row_k = db.one(conn, "SELECT grade, detail FROM evidence WHERE session_id = ? AND kind='tutor_skip' "
                     "ORDER BY id DESC LIMIT 1", (sid_k,))
harness.check("一键跳过写了证据（1 条、grade=0）",
              row_k is not None and row_k["grade"] == 0.0, str(row_k))
harness.check("证据里带着用户给的理由", row_k is not None and "三次没进展" in (row_k["detail"] or ""),
              str(row_k))
harness.check("零模型调用（盯入口，不数 llm_call 表）", hits == [], str(hits))
harness.check("判定与推进不给点",
              all(client.post(f"/api/chat/{sid_k}/tutor/{a}", json={}).status_code == 400
                  for a in ("verify", "advance", "back")))

print("⑪ R15：missed_verifies 两种失败形态各计一次，同一轮不重复计")
# 形态一（有结果没落盘）已在 ③b 验过；这里换独立会话再喂一遍 + 形态二（有标记没内容）。
sid_m1 = fresh("漏标记形态一")
turn(sid_m1, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
p_m1, _ = capture_turn(sid_m1, "我算出来了", reply="【核查结果】通过\n【原因】看着对。")
sm1 = state_of(sid_m1)
harness.check("形态一：计 1 次（不是 2）", sm1.missed_verifies == 1, str(sm1.missed_verifies))
harness.check("形态一：提示说「没有落盘」",
              any("没有落盘" in n for n in (p_m1.get("tutor") or {}).get("notes") or []),
              str(p_m1.get("tutor")))

sid_m2 = fresh("有标记没内容")
turn(sid_m2, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
p_m2, _ = capture_turn(sid_m2, "我做完了，du=dx",
                       reply="@@TUTOR action=verify verdict=通过 evidence=user")
sm2 = state_of(sid_m2)
harness.check("形态二：计 1 次（不是 2）", sm2.missed_verifies == 1, str(sm2.missed_verifies))
harness.check("形态二：相位不变（判定没落盘）", sm2.phase == "WAIT_FEEDBACK", sm2.phase)
harness.check("形态二：没写证据", tutor_evidence(sid_m2, "tutor_verify") == 0, "")
harness.check("形态二：提示说「正文里没有【核查结果】」",
              any("没有【核查结果】" in n for n in (p_m2.get("tutor") or {}).get("notes") or []),
              str(p_m2.get("tutor")))

sid_m3 = fresh("两种都不占")
turn(sid_m3, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
turn(sid_m3, "我代进去了，是 0/0", reply=VERIFY_OK)
sm3 = state_of(sid_m3)
harness.check("正常一轮：missed_verifies 归零（没被多计）", sm3.missed_verifies == 0,
              str(sm3.missed_verifies))
harness.check("正常一轮：落了一条证据", tutor_evidence(sid_m3, "tutor_verify") == 1, "")

print("⑫ 关掉引导 → 整条链路退回旧行为，且零副作用")
off = client.post("/api/config/tutor", json={"enabled": False})
harness.check("配置口能关", off.status_code == 200 and off.json()["enabled"] is False, off.text[:200])
sid_off = fresh("关掉")
n_before = int(db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind LIKE 'tutor_%'", (), 0))
# ⚠️ 抓的是 `build_messages` 的**入参** `state_block`：关灯时 `send_turn` 已经把它置空，
#    `build_messages` 里再有一道 `if not enabled: state_block = ""` 是**同层重复守卫**。
#    只看最终 messages 时那第二道路径测不到（M10 变异体存活）；把入参抓下来才区分得开。
blocks_off: list[str] = []
_bm = chat_svc.build_messages


def _bm_capture(*args, **kwargs):
    # `build_messages(conn, settings, session_id, text, *, state_block=..., image_parts=...)`
    if "state_block" in kwargs:
        blocks_off.append(kwargs["state_block"])
    else:
        blocks_off.append(args[4] if len(args) > 4 else "")
    return _bm(*args, **kwargs)


chat_svc.build_messages = _bm_capture
try:
    p_off, sent_off = capture_turn(sid_off, "我想弄懂洛必达",
                                   reply=STEP1 + "@@TUTOR action=plan step=1")
finally:
    chat_svc.build_messages = _bm
harness.check("关灯时 state_block 传进来就是空的（源头就没算）", blocks_off == [""], str(blocks_off))
# 第二道守卫：就算有人把状态块塞进 `build_messages`，关灯时它也不许进 user 正文。
# （与上一行是**两层不同位置**的守卫：一处在 send_turn / stream_turn，一处在 build_messages。）
forged = chat_svc.build_messages(conn, settings, sid_off, "关灯直调", state_block=STEP1.split("\n")[0])
harness.check("关灯时直接给 build_messages 塞状态块也不注入",
              body_of(forged) == "关灯直调", body_of(forged)[:80])
harness.check("没有状态落库", store.latest_tutor_meta(conn, sid_off) is None, "")
harness.check("没有 tutor 证据",
              int(db.scalar(conn, "SELECT COUNT(*) FROM evidence WHERE kind LIKE 'tutor_%'", (), 0)) == n_before,
              "")
harness.check("响应里 tutor 是空的", p_off.get("tutor") == {}, str(p_off.get("tutor")))
system_off = next(m["content"] for m in sent_off if m["role"] == "system")
harness.check("system 换回旧人设", "陪学的老师" in system_off and len(system_off) < 900,
              f"len={len(system_off)}")
harness.check("状态块不注入", body_of(sent_off) == "我想弄懂洛必达", body_of(sent_off)[:80])
saved_off = store.list_messages(conn, sid_off)
harness.check("旧行为：标记不剥（原样落库）",
              any("@@TUTOR action=plan" in (m["content"] or "") for m in saved_off), "")
harness.check("GET 配置口也是关", client.get("/api/config/tutor").json()["enabled"] is False, "")
harness.check("关掉时 /tutor 只回 enabled=False",
              client.get(f"/api/chat/{sid_off}/tutor").json().get("enabled") is False, "")
on = client.post("/api/config/tutor", json={"enabled": True})
harness.check("配置口能再开", on.status_code == 200 and on.json()["enabled"] is True, on.text[:200])
sid_on = fresh("再开")
turn(sid_on, "我想弄懂洛必达", reply=STEP1 + "@@TUTOR action=plan step=1")
harness.check("再开之后状态又落库", state_of(sid_on).phase == "WAIT_FEEDBACK", state_of(sid_on).phase)

print("⑬ 会话隔离：两个会话的状态互不串")
sid_h1 = fresh("隔离1")
sid_h2 = fresh("隔离2")
turn(sid_h1, "开始", reply=STEP1 + "@@TUTOR action=plan step=1")
harness.check("h1 有状态", state_of(sid_h1).phase == "WAIT_FEEDBACK", state_of(sid_h1).phase)
harness.check("h2 还是 INIT", state_of(sid_h2).phase == "INIT", state_of(sid_h2).phase)
info_h2 = client.get(f"/api/chat/{sid_h2}/tutor").json()
harness.check("h2 的服务端视图也是 INIT、失败 0",
              info_h2["phase"] == "INIT" and info_h2["fails"] == 0, str(info_h2))
harness.check("h2 库里根本没有状态行", store.latest_tutor_meta(conn, sid_h2) is None, "")
harness.check("h1 的 current 没被 h2 读取影响", state_of(sid_h1).current == 0, "")

print("⑭ 文档同步（spec §6.7.5 出口状态 + README 引导模式一节）")
ROOT = Path(__file__).resolve().parent.parent
SPEC = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-15-milestone-spec.md").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


def section(text: str, start: str, *stops: str) -> str:
    i = text.find(start)
    if i < 0:
        return ""
    end = len(text)
    for stop in stops:
        j = text.find(stop, i + len(start))
        if j >= 0:
            end = min(end, j)
    return text[i:end]


S675 = section(SPEC, "### 6.7.5 出口标准", "### 6.7.6")
USE = section(S675, "**使用证据**", "\n\n### ")
ENG = section(S675, "**工程证据**", "**使用证据**")
harness.check("spec §6.7.5 段取到", "工程证据" in S675 and "使用证据" in S675, S675[:80])
for n in range(1, 10):
    line = next((ln for ln in ENG.splitlines() if ln.startswith(f"{n}. ")), "")
    harness.check(f"工程出口 {n} 有行", bool(line), "缺这一行")
    harness.check(f"工程出口 {n} 标了 ✅ 已验", "✅ 已验" in line, line[:120])
    harness.check(f"工程出口 {n} 指向 tests/m16_12_e2e.py", "tests/m16_12_e2e.py" in line, line[:120])
harness.check("出口 1 门槛已改成 3,500", "≥3,500 字符" in ENG and "≥4,500" not in ENG, ENG[:200])
harness.check("出口 9 明写从 /turn 打进去", "POST /api/chat/{id}/turn" in ENG, "")
harness.check("出口 9 同时写了 /stream", "POST /api/chat/{id}/stream" in ENG, "")
# 使用证据三条：必须仍是 ⏳ —— 工程证据不能替代真实使用。
use_lines = [ln for ln in USE.splitlines() if ln.strip().startswith("- ")]
harness.check("使用证据正好三条", len(use_lines) == 3, str(use_lines))
harness.check("三条全标 ⏳ 待真实使用", all("⏳" in ln for ln in use_lines), str(use_lines))
harness.check("三条一条都没有 ✅", not any("✅" in ln for ln in use_lines), str(use_lines))

README_TUTOR = section(README, "## 引导模式（M1.6）", "## 界面")
harness.check("README 有「引导模式（M1.6）」一节", bool(README_TUTOR), "找不到该节")
harness.check("README 写了怎么开关", "POST /api/config/tutor" in README_TUTOR, "")
harness.check("README 贴了六段格式", all(f"【{lab}】" in README_TUTOR for lab in tutor.SIX_LABELS), "")
harness.check("README 讲了 @@TUTOR 协议（八动作逐个列出）",
              "@@TUTOR" in README_TUTOR
              and all(f"action={a}" in README_TUTOR
                      for a in ("plan", "verify", "advance", "skip", "back", "pause", "resume", "research")),
              README_TUTOR[:200])
harness.check("README 讲了三句为什么这样设计", "为什么这样设计" in README_TUTOR, "")
harness.check("README 写了流式会看到标记的限制（R26）",
              "@@TUTOR" in README_TUTOR and "闪过" in README_TUTOR, "")
# ⚠️ 必须**限定在「两条已知限制」那一段**里查：上面「为什么这样设计」第 2 句本身就写着
#    「状态块拼进 user 正文最前，不进 system」——全文查的话，把限制条目整条删掉也照样绿
#    （M22 变异体正是这样存活的，R70 的同一个病）。
README_LIMITS = section(README_TUTOR, "**两条已知限制**", "\n## ")
harness.check("README 的已知限制段取到", bool(README_LIMITS) and "流式" in README_LIMITS,
              README_LIMITS[:120])
harness.check("限制段写了流式会看到 @@TUTOR 闪过",
              "@@TUTOR" in README_LIMITS and "闪过" in README_LIMITS, README_LIMITS[:200])
harness.check("限制段写了状态块进 user 不进 system（GC27）",
              "不进 system" in README_LIMITS and "正文最前" in README_LIMITS
              and "GC27" in README_LIMITS, README_LIMITS[:200])

conn.close()
sys.exit(harness.finish("m16_12_e2e"))
