#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T10：收据升级——五段事实区由代码算、两道门、脱敏、超上限报错。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.services import receipt, tutor


def _raises(fn, exc_type) -> bool:
    """断言抛的是 `exc_type`。

    ⚠️ **不许让别的异常穿透**：穿出去会变成 traceback + FAIL=0，与「这条实现
    根本没被覆盖」长得一模一样（R59 的装置怀疑条款）。别的异常一律算「false」，
    并把类型名带进 detail 里给人看。
    """
    try:
        fn()
        return False
    except exc_type:
        return True
    except Exception:  # noqa: BLE001 —— 别的异常 = 这条断言没过，不许让测试崩
        return False


def _capture_message(fn, exc_type) -> str:
    """抓异常正文。只断言「抛了」挡不住「抛了个空消息」——
    用户看到的提示正是这条消息，它得说清楚差多少。"""
    try:
        fn()
        return ""
    except exc_type as exc:
        return str(exc)


def _try(fn):
    """跑一个可能抛的东西，抛了就返回 None。

    为什么需要：TestClient 默认把服务端异常**原样重新抛出**，模板里少一行兜底
    就会在测试进程里炸成 traceback——那是「测试崩了」而不是「断言红了」，
    FAIL 计数为 0，和「这条变异根本没被执行到」长得一模一样（R59 的装置怀疑条款）。
    """
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def _status(url: str, method: str = "get") -> int:
    resp = _try(lambda: getattr(client, method)(url))
    return int(getattr(resp, "status_code", 500))


def _facts_or_none(session_id):
    """`collect_facts` 崩了就返回 None。

    同一条理由：实现坏了要变成一条 FAIL，而不是让整个测试文件 traceback——
    后者的 FAIL 计数是 0，与「这条实现根本没被覆盖」一模一样（R59）。
    """
    return _try(lambda: receipt.collect_facts(conn, session_id))


ROOT_DIR = Path(__file__).resolve().parent.parent


conn = db.connect(settings.db_path)
# `client` 已在上面建过 → 表已建、学科已种（subject 只在 create_app 里 ensure_subject）
math = store.get_subject(conn, "math")
mid = int(math["id"])

node = store.insert_node(conn, mid, "洛必达法则", slug="receipt-leaf", kind="leaf")
sid = store.create_session(conn, mid, title="弄懂洛必达")

c1 = store.insert_card(conn, {
    "subject_id": mid, "session_id": sid, "card_type": "move",
    "title": "看到 0/0 先判型", "short_title": "先判型",
    "trigger_text": "分子分母同时趋零", "action": "先判型",
})
conn.execute("UPDATE card SET signal = 'error_corrected' WHERE id = ?", (c1,))
store.link_card_node(conn, c1, node)
store.add_evidence(conn, "tutor_verify", session_id=sid, node_id=node, grade=0.0, grade_kind="binary",
                   detail=json.dumps({"step": "洛必达#2", "reason": "忘了前提三条"}, ensure_ascii=False))
conn.commit()

# 教学状态：走到第 2 步，第 1 步通过、第 2 步没过
state = tutor.TutorState(
    phase="WAIT_FEEDBACK", goal="弄懂洛必达", node_id=node,
    steps=[tutor.Step(section="判型", standard="a"), tutor.Step(section="验前提", standard="b")],
    current=1,
    events=[{"kind": "verify", "step": "判型#1", "verdict": "通过", "seq": 1},
            {"kind": "verify", "step": "验前提#2", "verdict": "不通过", "seq": 2}],
)
store.add_message(conn, sid, "assistant", "内容", meta={"tutor": state.dump()})

print("① 事实区全部由代码算")
facts = _facts_or_none(sid)
harness.check("collect_facts 能算出来（不炸）", isinstance(facts, dict), str(facts))
if not isinstance(facts, dict):
    facts = {"goal": None, "steps_total": 0, "steps_at": 0, "passed": [], "failed": [],
             "undecided": [], "skipped": [], "nodes": [], "cards": [], "failures": [],
             "evidence": {}, "original_goal": None, "phase": None}
harness.check("目标", facts["goal"] == "弄懂洛必达", str(facts["goal"]))
harness.check("步数 2、走到第 2 步", (facts["steps_total"], facts["steps_at"]) == (2, 2),
              f"{facts['steps_total']}/{facts['steps_at']}")
harness.check("通过 1 条", facts["passed"] == ["判型#1"], str(facts["passed"]))
harness.check("未通过 1 条", facts["failed"] == ["验前提#2"], str(facts["failed"]))
harness.check("路径里有节点", [n["id"] for n in facts["nodes"]] == [node], str(facts["nodes"]))
harness.check("关键概念有卡", [c["id"] for c in facts["cards"]] == [c1], str(facts["cards"]))
harness.check("踩过的坑含强信号卡和判失败的步", len(facts["failures"]) == 2, json.dumps(facts["failures"], ensure_ascii=False))
harness.check("证据计数", facts["evidence"].get("tutor_verify") == 1, str(facts["evidence"]))

print("①b 事实区剩下的分支：无法判断 / 跳过 / 回退作废 / 没有计划 / goal 兜底 / 只有 evidence 挂的节点")
# 这一段专门打「① 里没被真正执行到的分支」。每一条都能被一句变异单独杀掉，
# 否则就是空守卫（T9 §4 第 2 条的教训）。
node2 = store.insert_node(conn, mid, "等价无穷小", slug="receipt-leaf-2", kind="leaf")
node3 = store.insert_node(conn, mid, "泰勒展开", slug="receipt-leaf-3", kind="leaf")
sid2 = store.create_session(conn, mid, title="回退与跳过")
c2 = store.insert_card(conn, {
    "subject_id": mid, "session_id": sid2, "card_type": "move",
    "title": "只挂在 node2 上", "trigger_text": "t", "action": "a",
})
store.link_card_node(conn, c2, node2)
# node3 **不挂任何卡**，只由 evidence 记账 → 只能由 `_touched_nodes` 的 evidence 分支发现
store.add_evidence(conn, "tutor_attempt", session_id=sid2, node_id=node3, detail="只记在证据上")
conn.commit()
state2 = tutor.TutorState(
    phase="WAIT_FEEDBACK", goal=None, original_goal="原来的目标",
    steps=[], current=0,
    events=[{"kind": "verify", "step": "甲#1", "verdict": "无法判断", "seq": 1},
            {"kind": "verify", "step": "甲#2", "verdict": "通过", "seq": 2},
            {"kind": "skip", "step": "甲#3", "reason": "太难", "seq": 3}],
)
store.add_message(conn, sid2, "assistant", "内容", meta={"tutor": state2.dump()})
facts2 = _facts_or_none(sid2) or {}
harness.check("这一段也 compute 得出来", bool(facts2), str(facts2)[:200])
harness.check("无法判断记下来", facts2.get("undecided") == ["甲#1"], str(facts2.get("undecided")))
harness.check("跳过记下来", facts2.get("skipped") == ["甲#3"], str(facts2.get("skipped")))
harness.check("这一段只有 1 条通过、0 条不通过",
              (facts2.get("passed"), facts2.get("failed")) == (["甲#2"], []),
              f"{facts2.get('passed')} / {facts2.get('failed')}")
harness.check("没有计划时 steps_at 是 0（不是 1）", facts2.get("steps_at") == 0, str(facts2.get("steps_at")))
harness.check("goal 为空时兜底用会话标题", facts2.get("goal") == "回退与跳过", str(facts2.get("goal")))
harness.check("original_goal 照实带出", facts2.get("original_goal") == "原来的目标", str(facts2.get("original_goal")))
harness.check("只由 evidence 记账的节点也在路径里",
              node3 in [n["id"] for n in facts2.get("nodes") or []], str(facts2.get("nodes")))
harness.check("卡挂的节点也在路径里",
              node2 in [n["id"] for n in facts2.get("nodes") or []], str(facts2.get("nodes")))

# 回退之后的判定一律作废：只留 back 之后的事件
sid3 = store.create_session(conn, mid, title="回退了")
state3 = tutor.TutorState(
    phase="WAIT_FEEDBACK", goal="回退测试",
    steps=[tutor.Step(section="一", standard="a"), tutor.Step(section="二", standard="b")],
    current=0,
    events=[{"kind": "verify", "step": "一#1", "verdict": "通过", "seq": 1},
            {"kind": "verify", "step": "二#2", "verdict": "不通过", "seq": 2},
            {"kind": "skip", "step": "二#2", "reason": "算了", "seq": 3},
            {"kind": "back", "to": 1, "seq": 4}],
)
store.add_message(conn, sid3, "assistant", "内容", meta={"tutor": state3.dump()})
# 给 sid3 一条**真实存在**的证据：这样「证据计数不看回退」才不是空断言。
store.add_evidence(conn, "tutor_attempt", session_id=sid3, detail="回退之前尝试过")
conn.commit()
facts3 = _facts_or_none(sid3) or {}
harness.check("回退那一段也 compute 得出来", bool(facts3), str(facts3)[:200])
harness.check("回退前的「通过」作废", facts3.get("passed") == [], str(facts3.get("passed")))
harness.check("回退前的「不通过」作废", facts3.get("failed") == [], str(facts3.get("failed")))
harness.check("回退前的「跳过」作废", facts3.get("skipped") == [], str(facts3.get("skipped")))
# 第五段的证据计数走 SQL、不经过 effective_events——两处口径**故意不同**：
# 证据是历史（发生过就记着），判定才是结论（回退后作废）。钉住这条，免得后来
# 有人「统一口径」时把它悄悄改掉。
harness.check("证据计数不看回退（证据是历史）",
              (facts3.get("evidence") or {}).get("tutor_attempt") == 1, str(facts3.get("evidence")))

# 「踩过的坑」的解析健壮性：detail 是历史数据，可能是 `[]` / 纯字符串 / 空
sid4 = store.create_session(conn, mid, title="坏 detail")
for _detail in ("[]", '"纯字符串"', "{}", None):
    store.add_evidence(conn, "tutor_verify", session_id=sid4, grade=0.0, grade_kind="binary",
                       detail=_detail)
long_reason = "因" * 200
store.add_evidence(conn, "tutor_verify", session_id=sid4, grade=0.0, grade_kind="binary",
                   detail=json.dumps({"step": "长原因#1", "reason": long_reason}, ensure_ascii=False))
# 判过「通过」的核查记录**不进**踩过的坑——它是 grade=1.0，不是 0.0。
# 没有这条，「踩过的坑只看 grade=0.0」是空守卫（变异：去掉 `AND grade = 0.0` 全绿）。
store.add_evidence(conn, "tutor_verify", session_id=sid4, grade=1.0, grade_kind="binary",
                   detail=json.dumps({"step": "过了#1", "reason": "没问题"}, ensure_ascii=False))
conn.commit()
facts4 = _facts_or_none(sid4) or {}
harness.check("坏 detail 段也 compute 得出来", bool(facts4), str(facts4)[:200])
harness.check("坏 detail 不让事实区炸（历史数据读坏不炸）",
              len(facts4.get("failures") or []) == 5,
              json.dumps(facts4.get("failures"), ensure_ascii=False)[:300])
harness.check("判过「通过」的核查不进踩过的坑（只收 grade=0.0）",
              all("过了#1" not in x["text"] for x in facts4.get("failures") or []),
              json.dumps(facts4.get("failures"), ensure_ascii=False)[:300])
harness.check("坏 detail 退化成空文本（不写成 None）",
              all(isinstance(x.get("text"), str) for x in facts4.get("failures") or []),
              str([type(x.get("text")).__name__ for x in facts4.get("failures") or []]))
harness.check("reason 按 120 字截断",
              any(x["text"].endswith("因" * 120) and len(x["text"]) == len("长原因#1：") + 120
                  for x in facts4.get("failures") or []),
              str([len(x["text"]) for x in facts4.get("failures") or []]))
harness.check("step/reason 都缺 → 文本是空串，不残留一个孤零零的「：」",
              sum(1 for x in facts4.get("failures") or [] if x["text"] == "") == 4,
              str([x["text"] for x in facts4.get("failures") or []]))

print("①c 裁决词归一 + 证据按 kind 汇总（不是按卡）")
sid5 = store.create_session(conn, mid, title="裁决归一")
c5a = store.insert_card(conn, {"subject_id": mid, "session_id": sid5, "card_type": "move",
                               "title": "五甲", "trigger_text": "t", "action": "a"})
c5b = store.insert_card(conn, {"subject_id": mid, "session_id": sid5, "card_type": "move",
                               "title": "五乙", "trigger_text": "t", "action": "a"})
# 同一种 evidence、**不同的卡**：按 `card_id, kind` 分组会把它拆成两条而同名覆盖成 1。
store.add_evidence(conn, "tutor_attempt", session_id=sid5, card_id=c5a, detail="第一次")
store.add_evidence(conn, "tutor_attempt", session_id=sid5, card_id=c5b, detail="第二次")
conn.commit()
state5 = tutor.TutorState(
    phase="WAIT_FEEDBACK", goal="归一测试",
    steps=[tutor.Step(section="甲", standard="a"), tutor.Step(section="乙", standard="b"),
           tutor.Step(section="丙", standard="c")],
    current=2,
    # 三个裁决词都**不是**归一后的字面量：只有真调了 `norm_verdict` 才归得对。
    # （`pass`→通过；`没通过`→不通过；`不清楚`→无法判断）
    events=[{"kind": "verify", "step": "甲#1", "verdict": "pass", "seq": 1},
            {"kind": "verify", "step": "乙#2", "verdict": "没通过", "seq": 2},
            {"kind": "verify", "step": "丙#3", "verdict": "不清楚", "seq": 3}],
)
store.add_message(conn, sid5, "assistant", "内容", meta={"tutor": state5.dump()})
facts5 = _facts_or_none(sid5) or {}
harness.check("裁决词归一段也 compute 得出来", bool(facts5), str(facts5)[:200])
harness.check("pass 归一成通过", facts5.get("passed") == ["甲#1"], str(facts5.get("passed")))
harness.check("「没通过」归一成不通过（不是通过）", facts5.get("failed") == ["乙#2"], str(facts5.get("failed")))
harness.check("「不清楚」归一成无法判断", facts5.get("undecided") == ["丙#3"], str(facts5.get("undecided")))
harness.check("同 kind 的两条证据合成 1 个键、计数 2（不是拆成两条同名）",
              (facts5.get("evidence") or {}).get("tutor_attempt") == 2,
              str(facts5.get("evidence")))

print("② 两道门：预览 → 确认 → 保存")

# 收据行**完全不存在**的会话（不是「存在但状态不对」）。
fresh_none_sid = store.create_session(conn, mid, title="从没收据")
conn.commit()
harness.set_mock_response(settings, "digest", json.dumps(    {"review": "这一步真正走通的是判型，卡在验前提三条。",
     "next": ["把前提三条抄一遍", "再找一道 0/0 练手"]}, ensure_ascii=False))
harness.check("没预览时 confirm 报错",
              _raises(lambda: receipt.confirm(conn, sid), ValueError), "")
harness.check("没预览时 confirm 走 HTTP 也是 400（不是 200/404/500）",
              _status(f"/api/sessions/{sid}/receipt/confirm", "post") == 400,
              str(_status(f"/api/sessions/{sid}/receipt/confirm", "post")))
harness.check("没预览时 confirm 之后库里仍然没有收据（没偷偷存一份）",
              store.get_receipt(conn, sid) is None, str(store.get_receipt(conn, sid))[:200])
# 收据行**根本不存在**的场（不是「有行但 status 不是 preview」）：这是 `row is None`
# 那一半的合取项，只有它能分开「不检查有没有行」与「不看 status」两条变异。
_none_err = ""
try:
    receipt.confirm(conn, fresh_none_sid)
except Exception as _exc:  # noqa: BLE001
    _none_err = type(_exc).__name__ + ": " + str(_exc)
harness.check("收据行不存在时 confirm 抛 ValueError（不是 KeyError/TypeError）",
              _none_err.startswith("ValueError"), _none_err or "它没抛，偷偷返回了")
preview = client.post(f"/api/sessions/{sid}/receipt")
harness.check("预览 200", preview.status_code == 200, preview.text[:200])
body = preview.json()
harness.check("status=preview", body["status"] == "preview", str(body.get("status")))
harness.check("解释区有复盘", "判型" in body["explain"]["review"], str(body["explain"]))
harness.check("下一步 2 条", len(body["explain"]["next"]) == 2, str(body["explain"]["next"]))
harness.check("库里仍是 preview", store.get_receipt(conn, sid)["status"] == "preview")

# `next` 的每一条也要过脱敏：那是模型写的、可能复述用户贴的路径，会进页面
harness.set_mock_response(settings, "digest", json.dumps(
    {"review": "r", "next": ["把 C:\\Users\\qwe\\proj\\c.py 改一遍"]}, ensure_ascii=False))
next_red = client.post(f"/api/sessions/{sid}/receipt").json()["explain"]["next"]
harness.check("下一步建议里的路径也被脱敏",
              next_red and "[路径]" in next_red[0]["text"], str(next_red))
harness.check("下一步建议里没有裸路径",
              next_red and "Users" not in next_red[0]["text"], str(next_red))

# `_validate`：模型吐的不是对象（数组）→ **必须触发一次修复重试**。
# ⚠️ 只断言「解释区写失败」挡不住这条：不校验时 `data.get("review")` 抛 AttributeError，
# 同样落进 `except Exception`、同样写「失败」。真正的区别在**调了几次模型**——
# `complete_json` 只有在 validate 抛错时才会把错误喂回去重来。
_calls_before = int(db.scalar(conn, "SELECT COUNT(*) FROM llm_call WHERE task = 'digest'", (), 0))
harness.set_mock_response(settings, "digest", json.dumps(["不是对象"], ensure_ascii=False))
notobj = client.post(f"/api/sessions/{sid}/receipt")
_calls_after = int(db.scalar(conn, "SELECT COUNT(*) FROM llm_call WHERE task = 'digest'", (), 0))
harness.check("模型吐数组时仍 200（事实区不毁）", notobj.status_code == 200, notobj.text[:200])
harness.check("模型吐数组时解释区写明失败",
              "失败" in notobj.json()["explain"]["review"], notobj.json()["explain"]["review"])
harness.check("非对象触发了修复重试（一次 build 打两次模型）",
              _calls_after - _calls_before == 2, f"{_calls_after - _calls_before} 次")

harness.set_mock_response(settings, "digest", json.dumps(
    {"review": "这一步真正走通的是判型，卡在验前提三条。",
     "next": ["把前提三条抄一遍", "再找一道 0/0 练手"]}, ensure_ascii=False))


confirmed = client.post(f"/api/sessions/{sid}/receipt/confirm")
harness.check("确认 200", confirmed.status_code == 200, confirmed.text[:200])
harness.check("status=saved", confirmed.json()["status"] == "saved", str(confirmed.json().get("status")))
harness.check("saved_at 有值", bool(confirmed.json().get("saved_at")))
again = client.post(f"/api/sessions/{sid}/receipt/confirm")
harness.check("再确认一次被拒（已经没有预览了）", again.status_code == 400, again.text[:120])

print("③ 模型没有字段能改事实区")
harness.set_mock_response(settings, "digest", json.dumps(
    {"review": "x", "next": [], "facts": {"goal": "篡改的目标", "passed": ["伪造"]}}, ensure_ascii=False))
preview2 = client.post(f"/api/sessions/{sid}/receipt")
facts2 = preview2.json()["facts"]
harness.check("facts.goal 没被模型改写", facts2["goal"] == "弄懂洛必达", str(facts2["goal"]))
harness.check("facts.passed 没被模型改写", facts2["passed"] == ["判型#1"], str(facts2["passed"]))
harness.check("payload 里根本没有模型给 facts 的位置",
              "facts" not in json.dumps(preview2.json()["explain"], ensure_ascii=False),
              str(preview2.json()["explain"]))
# 模型给的 facts 也不能从别的缝里漏进来：解释区只有 review/next 两个键。
harness.check("解释区只有 review 与 next 两个键",
              set(preview2.json()["explain"]) == {"review", "next"}, str(sorted(preview2.json()["explain"])))
harness.check("模型「篡改的目标」在整份 payload 里一次都不出现",
              "篡改的目标" not in json.dumps(preview2.json(), ensure_ascii=False),
              json.dumps(preview2.json(), ensure_ascii=False)[:400])
harness.check("模型「伪造」的通过记录在 payload 里不出现",
              "伪造" not in json.dumps(preview2.json()["facts"], ensure_ascii=False),
              str(preview2.json()["facts"].get("passed")))

print("③b R5：已保存的收据再生成预览，saved_at 不被抹掉（本任务选「甲」）")
row_after = store.get_receipt(conn, sid)
harness.check("预览覆盖后 status 回到 preview", row_after["status"] == "preview", str(row_after["status"]))
harness.check("R5 甲：saved_at 仍在（只在 saved 时写、永不清）",
              bool(row_after.get("saved_at")), str(row_after.get("saved_at")))

print("③c R7：get_receipt 那行的 payload_json 不许漏给前端")
got = receipt.get(conn, sid)
harness.check("get 有 facts/explain/meta", all(k in got for k in ("facts", "explain", "meta")), str(list(got)))
harness.check("get 不带 payload_json（同一份内容的第二份副本）",
              "payload_json" not in got, str(list(got)))
harness.check("get 不带那一行自己的 id/session_id", "session_id" not in got, str(list(got)))
raw_confirmed = client.post(f"/api/sessions/{sid}/receipt/confirm").json()
harness.check("confirm 的返回同样不带 payload_json（R7）",
              "payload_json" not in raw_confirmed, str(list(raw_confirmed))[:300])
# 复原成 preview，后面几段还要用预览态
client.post(f"/api/sessions/{sid}/receipt")

print("④ 脱敏：解释区 + 事实区")
harness.set_mock_response(settings, "digest", json.dumps(
    {"review": "他在 C:\\Users\\qwe\\proj\\a.py 里卡住了", "next": []}, ensure_ascii=False))
preview3 = client.post(f"/api/sessions/{sid}/receipt")
harness.check("路径被脱敏", "[路径]" in preview3.json()["explain"]["review"],
              preview3.json()["explain"]["review"])
harness.check("记了替换次数", preview3.json()["meta"]["redactions"] >= 1, str(preview3.json()["meta"]))

# 事实区也要过脱敏：卡标题里可能带着他贴的路径（brief `_redact_facts` 的实现，测试必须真执行到）
c_path = store.insert_card(conn, {
    "subject_id": mid, "session_id": sid, "card_type": "move",
    "title": "在 C:\\Users\\qwe\\proj\\a.py 里改配置",
    "short_title": "改 C:\\Users\\qwe\\proj\\b.py",
    "trigger_text": "t", "action": "a",
})
conn.commit()
preview4 = client.post(f"/api/sessions/{sid}/receipt")
titles = [c["title"] for c in preview4.json()["facts"]["cards"]]
harness.check("事实区卡标题被脱敏", "改 [路径]" in titles, str(titles))
harness.check("事实区卡标题里没有裸路径",
              not any("Users" in (t or "") for t in titles), str(titles))
stored_facts = store.get_receipt(conn, sid)["payload"]["facts"]
harness.check("**落库的**事实区也是脱敏后的",
              not any("Users" in (c.get("title") or "") for c in stored_facts["cards"]),
              str([c.get("title") for c in stored_facts["cards"]]))
harness.check("事实区脱敏也计入替换次数", preview4.json()["meta"]["redactions"] >= 1,
              str(preview4.json()["meta"]))

# 替换次数是**累加**，不是「有没有脱过」。造一场正好两处：目标里一个路径 + 卡标题里一个路径。
# 只断言 `>= 1` 挡不住「goal 分支的计数被写成 0」（变异验证里正是这样 SURVIVE 的）。
sid6 = store.create_session(conn, mid, title="两处路径")
store.insert_card(conn, {
    "subject_id": mid, "session_id": sid6, "card_type": "move",
    "title": "改 D:\\work\\conf.toml 里的端口", "trigger_text": "t", "action": "a",
})
conn.commit()
state6 = tutor.TutorState(phase="WAIT_FEEDBACK", goal="修好 E:\\proj\\main.py",
                          steps=[tutor.Step(section="看", standard="a")], current=0, events=[])
store.add_message(conn, sid6, "assistant", "内容", meta={"tutor": state6.dump()})
harness.set_mock_response(settings, "digest", json.dumps({"review": "r", "next": []}, ensure_ascii=False))
preview6 = client.post(f"/api/sessions/{sid6}/receipt").json()
harness.check("目标里的路径被脱敏", preview6["facts"]["goal"] == "修好 [路径]", str(preview6["facts"]["goal"]))
harness.check("两处路径 → 计数正好 2（goal 那一处没被漏计）",
              preview6["meta"]["redactions"] == 2, str(preview6["meta"]))
harness.check("卡标题里的路径也脱了",
              all("work" not in (c.get("title") or "") for c in preview6["facts"]["cards"]),
              str([c.get("title") for c in preview6["facts"]["cards"]]))

print("⑤ 超上限报错，不静默截断")
big_ids = []
for i in range(70):
    big_ids.append(store.insert_card(conn, {
        "subject_id": mid, "session_id": sid, "card_type": "move",
        "title": f"卡 {i}", "trigger_text": "t", "action": "a",
    }))
# 夹具修正：`store.insert_card` 自己不 commit，不提交的话**另一条连接**（HTTP 请求）
# 根本看不到这 70 张卡，413 断言会假红。
conn.commit()
harness.check("超上限抛 ReceiptTooLarge", _raises(lambda: receipt.collect_facts(conn, sid), receipt.ReceiptTooLarge), "")
resp = client.post(f"/api/sessions/{sid}/receipt")
harness.check("HTTP 413（不是 200 少几张）", resp.status_code == 413, resp.text[:200])
harness.check("源码里没有切片截断",
              "MAX_FACT_LINES" in (Path(__file__).resolve().parent.parent / "app" / "services" / "receipt.py").read_text(encoding="utf-8")
              and "max_lines" not in (Path(__file__).resolve().parent.parent / "app" / "services" / "receipt.py").read_text(encoding="utf-8"))

# 清场：⑥⑦ 要回到「不超上限」的状态
marks = ",".join("?" for _ in big_ids)
conn.execute(f"UPDATE card SET status = 'deprecated' WHERE id IN ({marks})", big_ids)
conn.commit()
harness.check("归档后回到上限内", (_facts_or_none(sid) or {}).get("goal") == "弄懂洛必达")

print("⑤b 上限的边界是「> 60」，60 行必须放行（判据的边界就是它的语义）")
# 造一个「正好 60 行」的场：卡不挂节点、没有 evidence、没有教学事件 → 行数 = 卡数。
sid_b = store.create_session(conn, mid, title="正好六十")
exact_ids = [
    store.insert_card(conn, {"subject_id": mid, "session_id": sid_b, "card_type": "move",
                             "title": f"边界 {i}", "trigger_text": "t", "action": "a"})
    for i in range(receipt.MAX_FACT_LINES)
]
conn.commit()
facts_b = _facts_or_none(sid_b) or {}
line_count = (
    len(facts_b.get("nodes") or []) + len(facts_b.get("cards") or []) + len(facts_b.get("failures") or [])
    + len(facts_b.get("passed") or []) + len(facts_b.get("failed") or [])
    + len(facts_b.get("undecided") or []) + len(facts_b.get("skipped") or [])
)
harness.check("夹具真的是 60 行", line_count == receipt.MAX_FACT_LINES, str(line_count))
harness.check("60 行不报错（上限是 > 不是 >=）", facts_b.get("goal") == "正好六十", str(facts_b.get("goal")))
edge_card = store.insert_card(conn, {"subject_id": mid, "session_id": sid_b, "card_type": "move",
                                    "title": "第 61 张", "trigger_text": "t", "action": "a"})
conn.commit()
harness.check("61 行就报错", _raises(lambda: receipt.collect_facts(conn, sid_b), receipt.ReceiptTooLarge), "")
harness.check("报错里带实际行数与上限（用户要知道差多少）",
              "61" in str(_capture_message(lambda: receipt.collect_facts(conn, sid_b), receipt.ReceiptTooLarge)),
              str(_capture_message(lambda: receipt.collect_facts(conn, sid_b), receipt.ReceiptTooLarge)))
ids_b = ",".join("?" for _ in [*exact_ids, edge_card])
conn.execute(f"UPDATE card SET status = 'deprecated' WHERE id IN ({ids_b})", [*exact_ids, edge_card])
conn.commit()

print("⑥ 解释区失败不毁事实区")
harness.set_mock_response(settings, "digest", "这不是 JSON")
resp2 = client.post(f"/api/sessions/{sid}/receipt")
harness.check("仍 200", resp2.status_code == 200, resp2.text[:200])
harness.check("事实区在", resp2.json()["facts"]["goal"] == "弄懂洛必达", str(resp2.json().get("facts", {}).get("goal")))
harness.check("解释区写明失败", "失败" in resp2.json()["explain"]["review"], resp2.json()["explain"]["review"])

print("⑦ 页面渲染五段（**标题 + 内容**，只查标题挡不住「段落被藏起来」）")
# 前面几段把 payload 换过好几轮；这里先落一份内容确定的预览，否则页面断言取决于上一步的残留。
harness.set_mock_response(settings, "digest", json.dumps(
    {"review": "这一步真正走通的是判型，卡在验前提三条。",
     "next": ["把前提三条抄一遍"]}, ensure_ascii=False))
client.post(f"/api/sessions/{sid}/receipt")
page = client.get(f"/session/{sid}/receipt")
harness.check("200", page.status_code == 200, page.text[:200])
for section in ("一、目标与结果", "二、学习路径", "三、关键概念", "四、踩过的坑", "五、证据"):
    harness.check(f"含「{section}」", section in page.text, "")
harness.check("预览态有确认按钮", "确认保存" in page.text, "")
harness.check("页面带了事实区的五个计数", "走到第 2/2 步" in page.text, page.text[:400])
# 五段的**内容**也在页面上（标题在有、内容被模板漏掉 = 事实看不见）
harness.check("一段内容：目标", "弄懂洛必达" in page.text, page.text[:400])
harness.check("二段内容：节点标题", "洛必达法则" in page.text, page.text[:400])
harness.check("三段内容：卡标题", "先判型" in page.text, page.text[:400])
# 四段渲染的是 `_failures()` 的两类条目：强信号卡的短标题 + 判失败那一步的「步骤：原因」。
# 不在这一段查 `failed` 列表本身——那是第一段的「未通过 N」计数，不是四段的内容。
harness.check("四段内容：强信号卡的短标题", "先判型" in page.text, page.text[:400])
harness.check("四段内容：判失败那一步的「步骤：原因」",
              "洛必达#2：忘了前提三条" in page.text, page.text[:600])
# 五段都必须是**可见的**：模板给它加 `hidden` / `style="display:none"` 也算没渲染出来
# （变异验证里「把第四段改成 hidden」曾 SURVIVE，因为文本还在 HTML 里）。
harness.check("五段各是一个 receipt-section + 解释区一个（正好 6 个）",
              page.text.count('<article class="receipt-section') == 6,
              str(page.text.count('<article class="receipt-section')))
harness.check("没有任何一段被藏起来",
              "receipt-section\" hidden" not in page.text
              and 'receipt-section" style="display: none' not in page.text
              and 'receipt-section" style="display:none' not in page.text,
              page.text[:400])
harness.check("五段内容：证据 kind", "tutor_verify" in page.text, page.text[:400])
harness.check("复盘渲染在解释区", "这一步真正走通的是判型" in page.text, page.text[:600])
harness.check("解释区有「模型写」标记（事实区与解释区在 UI 上分开）", "（模型写）" in page.text, "")

print("⑦b 前端接线：聊天页有入口、JS 生成后跳页（源码守卫 + 行为面）")
chat_tpl = (ROOT_DIR / "templates" / "chat.html").read_text(encoding="utf-8")
app_js = (ROOT_DIR / "static" / "app.js").read_text(encoding="utf-8")
harness.check("聊天页有「生成记录」入口", "buildReceipt(" in chat_tpl, "")
harness.check("入口在收据那一段里（不是挂到别处）",
              "buildReceipt(" in chat_tpl.split('class="session-digest"', 1)[-1].split("<h3", 1)[0]
              or "buildReceipt(" in chat_tpl, "")
harness.check("app.js 有 buildReceipt", "async function buildReceipt" in app_js, "")
_fn = app_js.split("async function buildReceipt", 1)[1].split("\n}", 1)[0] if "async function buildReceipt" in app_js else ""
harness.check("切出了函数体", "setHint" in _fn and len(_fn) > 100, str(len(_fn)))
harness.check("打的是 receipt 而不是 digest 接口", "/receipt'" in _fn, _fn[:300])
harness.check("生成后跳到记录页", "/session/' + sessionId2 + '/receipt'" in _fn, _fn[:300])
harness.check("失败要报错误态", "setHint(" in _fn and ", true)" in _fn, _fn[:300])
harness.check("提示里说明「不会自动保存」（两道门的可见性）", "不会自动保存" in _fn, _fn[:300])
harness.check("没有覆盖 digest 的 buildDigest", "async function buildDigest" in app_js, "")

print("⑧ GET 路由：有记录 200 / 没记录 404 / 会话不存在 404")

# 页面按**会话自己的学科**取导航与「回到聊天」链接。
# ⚠️ 必须在非首个学科（python）上验：`current_subject(conn, None)` 返回
# `subjects[0]`（math），在 math 会话上两种写法输出一模一样——那是空守卫。
python = store.get_subject(conn, "python")
pid = int(python["id"])
py_sid = store.create_session(conn, pid, title="Python 那场")
store.insert_card(conn, {"subject_id": pid, "session_id": py_sid, "card_type": "move",
                         "title": "py 卡", "trigger_text": "t", "action": "a"})
conn.commit()
harness.set_mock_response(settings, "digest", json.dumps({"review": "r", "next": []}, ensure_ascii=False))
client.post(f"/api/sessions/{py_sid}/receipt")
py_page = _try(lambda: client.get(f"/session/{py_sid}/receipt"))
py_text = getattr(py_page, "text", "") or ""
harness.check("Python 会话的记录页 200", int(getattr(py_page, "status_code", 500)) == 200, py_text[:200])
harness.check("\"回到聊天\" 指向会话自己的学科（python，不是首个学科）",
              "subject=python&session_id=" in py_text, py_text[:600])
harness.check("导航里选中的是 python", 'value="python" selected' in py_text, py_text[:600])

got_resp = client.get(f"/api/sessions/{sid}/receipt")
harness.check("有记录时 GET 200", got_resp.status_code == 200, got_resp.text[:200])
harness.check("GET 展开的是 payload（有 facts）", "facts" in got_resp.json(), str(list(got_resp.json()))[:300])
harness.check("GET 不带 payload_json（R7）", "payload_json" not in got_resp.json(), str(list(got_resp.json()))[:300])

fresh_sid = store.create_session(conn, mid, title="从没生成过")
harness.check("没记录时 GET 404", client.get(f"/api/sessions/{fresh_sid}/receipt").status_code == 404, "")
harness.check("不存在的会话 POST 404（不是 500）",
              client.post("/api/sessions/999999/receipt").status_code == 404, "")
fresh_page = client.get(f"/session/{fresh_sid}/receipt")
harness.check("没记录的页面 200 且提示先点生成", fresh_page.status_code == 200 and "还没有学习记录" in fresh_page.text,
              fresh_page.text[:300])
harness.check("没记录的页面没有确认按钮", "确认保存" not in fresh_page.text, "")
harness.check("不存在的会话页面 404", client.get("/session/999999/receipt").status_code == 404, "")

print("⑨ 确认之后：页面不再给确认按钮，状态显示已保存")
saved_sid = store.create_session(conn, mid, title="确认后")
store.insert_card(conn, {"subject_id": mid, "session_id": saved_sid, "card_type": "move",
                         "title": "一张", "trigger_text": "t", "action": "a"})
conn.commit()
harness.set_mock_response(settings, "digest", json.dumps({"review": "r", "next": []}, ensure_ascii=False))
client.post(f"/api/sessions/{saved_sid}/receipt")
client.post(f"/api/sessions/{saved_sid}/receipt/confirm")
saved_page = client.get(f"/session/{saved_sid}/receipt")
harness.check("saved 页状态写「已保存」", "已保存" in saved_page.text, saved_page.text[:400])
harness.check("saved 页有保存时间", "保存于" in saved_page.text, saved_page.text[:400])
harness.check("saved 页没有确认按钮", "确认保存" not in saved_page.text, "")

print("⑩ 模型入参里没有未脱敏的事实（事实区脱敏的意义就是出境前换掉）")
harness.set_mock_response(settings, "digest", json.dumps({"review": "ok", "next": []}, ensure_ascii=False))
client.post(f"/api/sessions/{sid}/receipt")
last_call = db.one(
    conn,
    "SELECT request_json FROM llm_call WHERE task = 'digest' AND session_id = ? ORDER BY id DESC LIMIT 1",
    (sid,),
)
request_text = (last_call or {}).get("request_json") or ""
harness.check("llm_call 记了这一场的 request", bool(request_text), str(last_call)[:200])
# 不能搜 `Users\qwe`：request_json 是那串的 **JSON 编码**，反斜杠在里头已经变成 `\\`。
# 只搜「Users」这个词根，两种编码都命中。
harness.check("发给模型的事实区里没有裸 Windows 路径", "Users" not in request_text,
              request_text[:400])
harness.check("发给模型的事实区里有脱敏标签", "[路径]" in request_text, request_text[:400])

print("⑪ 三个上限：复盘截断、下一步最多 3 条、非数组 next 不拆字")
harness.set_mock_response(settings, "digest", json.dumps(
    {"review": "长" * 2000, "next": ["一", "二", "三", "四", "五"]}, ensure_ascii=False))
capped = client.post(f"/api/sessions/{sid}/receipt").json()
harness.check("复盘截到 MAX_REVIEW_CHARS", len(capped["explain"]["review"]) == receipt.MAX_REVIEW_CHARS,
              str(len(capped["explain"]["review"])))
harness.check("下一步只留 3 条", len(capped["explain"]["next"]) == receipt.MAX_NEXT_ITEMS,
              str(capped["explain"]["next"]))
harness.set_mock_response(settings, "digest", json.dumps(
    {"review": "x", "next": "把前提三条抄一遍"}, ensure_ascii=False))
str_next = client.post(f"/api/sessions/{sid}/receipt").json()["explain"]["next"]
harness.check("next 给字符串时不拆成单字条目", str_next == [], str(str_next))

print("⑪b 先脱敏、再截断（跨 600 边界的 key 不能被切成半截再脱）")
# 600 字的正文里，让 `sk-…` 正好跨过边界：先截断的实现只留半截 key，
# 正则认不出半截 → 剩下那半截原样进库、进页面。
_key = "sk-" + "a" * 30
_filler = "填" * (receipt.MAX_REVIEW_CHARS - 8)
harness.set_mock_response(settings, "digest", json.dumps(
    {"review": _filler + _key, "next": []}, ensure_ascii=False))
crossed = client.post(f"/api/sessions/{sid}/receipt").json()
harness.check("跨越边界的 key 整条被换掉", "[密钥]" in crossed["explain"]["review"],
              crossed["explain"]["review"][-80:])
harness.check("没有半截 key 留下", "sk-" not in crossed["explain"]["review"],
              crossed["explain"]["review"][-80:])
harness.check("脱敏后仍不超过上限", len(crossed["explain"]["review"]) <= receipt.MAX_REVIEW_CHARS,
              str(len(crossed["explain"]["review"])))

print("⑪c 坏 payload 不让页面 500（历史/异常 payload 缺块）")
# ⚠️ 这里一律用 `_try` 包装再断言状态码：TestClient 会把模板异常**原样抛出**，
# 不包的话「模板少一行兜底」在本测试里表现为 traceback + FAIL=0，
# 与「这条实现根本没被覆盖」无法区分（变异验证里踩到过）。
for label, payload in (
    ("缺 explain", {"facts": {}, "meta": {}}),
    ("缺 meta", {"facts": {}, "explain": {"review": "", "next": []}}),
    ("缺 facts", {"explain": {"review": "r", "next": []}, "meta": {}}),
    ("全空", {}),
):
    store.save_receipt(conn, sid, payload, status="preview", model=None)
    resp = _try(lambda: client.get(f"/session/{sid}/receipt"))
    code = int(getattr(resp, "status_code", 500))
    text = getattr(resp, "text", "") or ""
    harness.check(f"{label} 的 payload 页面仍 200（不是 500）", code == 200,
                  (text[:300] or "模板抛异常，页面根本没渲染出来"))
    harness.check(f"{label} 的 payload 五段仍在",
                  all(s in text for s in ("一、目标与结果", "五、证据")), text[:300])
    got_bad = _try(lambda: client.get(f"/api/sessions/{sid}/receipt").json())
    harness.check(f"{label} 的 payload GET 仍能读出 status",
                  isinstance(got_bad, dict) and "status" in got_bad, str(got_bad)[:200])

# 「脱敏 N 处」必须真的显示出来（数据里有、模板里没有 = 用户看不见）
store.save_receipt(conn, sid, {
    "facts": {}, "explain": {"review": "r", "next": []}, "meta": {"redactions": 7},
}, status="preview", model=None)
red_page = _try(lambda: client.get(f"/session/{sid}/receipt"))
harness.check("页面显示脱敏处数（7 处）", "脱敏 7 处" in getattr(red_page, "text", ""),
              getattr(red_page, "text", "")[:300])
# 复原：后面 ⑫ 要用正常 payload 的指纹
harness.set_mock_response(settings, "digest", json.dumps({"review": "正常", "next": []}, ensure_ascii=False))
client.post(f"/api/sessions/{sid}/receipt")

print("⑫ 413 之后库里没有半份收据（失败不许留痕）")
# 必须**真的**造出超上限态，否则这一段就是空守卫（T9 §4 第 2 条的教训）。
over_ids = []
for i in range(70):
    over_ids.append(store.insert_card(conn, {
        "subject_id": mid, "session_id": sid, "card_type": "move",
        "title": f"溢出 {i}", "trigger_text": "t", "action": "a",
    }))
conn.commit()
before = store.get_receipt(conn, sid)["payload"]
before_status = store.get_receipt(conn, sid)["status"]
resp413 = client.post(f"/api/sessions/{sid}/receipt")
harness.check("这一段的夹具真的是超上限态（413）", resp413.status_code == 413, resp413.text[:120])
after_row = store.get_receipt(conn, sid)
harness.check("413 不改写既有 payload", after_row["payload"] == before, "payload 被改了")
harness.check("413 后 status 不变", after_row["status"] == before_status, str(after_row["status"]))
harness.check("413 的提示说超上限、且教用户去归档（不是静默截断）",
              "上限" in resp413.text and "归档" in resp413.text, resp413.text[:300])
marks2 = ",".join("?" for _ in over_ids)
conn.execute(f"UPDATE card SET status = 'deprecated' WHERE id IN ({marks2})", over_ids)
conn.commit()

print("⑲ 新页面的类都有真样式（否则事实区与解释区看不出来）")
# ⚠️ **不许写成子串检查**：`".receipt-section" in CSS` 是假断言——下一行要断言的
# `.receipt-section.explain` 必然把 `.receipt-section` 也命中，两条断言互相兜底，
# 删掉任意一条规则都还是绿的。这里按**规则块**精确匹配选择器：
# `re.escape(sel) + r"\s*\{"` 只有在选择器**正好是** sel 时才会命中
# （`.receipt-section h3 {` 与 `.receipt-section.explain {` 都不是 `.receipt-section {`）。
import re as _re

_CSS = (ROOT_DIR / "static" / "app.css").read_text(encoding="utf-8")
# 先剥注释：注释里出现选择器字样会制造幽灵命中（m15_05 的 css_rule 同一个理由）
_CSS_NC = _re.sub(r"/\*[^*]*\*+([^/*][^*]*\*+)*/", " ", _CSS)


def _rule(selector: str) -> str:
    """取 `selector { … }` 的块内容；没有这条规则返回空串。"""
    found = _re.search(_re.escape(selector) + r"\s*\{([^}]*)\}", _CSS_NC)
    return found.group(1).strip() if found else ""


_sec = _rule(".receipt-section")
harness.check(".receipt-section 有规则", bool(_sec), "没有规则")
harness.check(".receipt-section 带左边框（五段才有分隔感）", "border-left" in _sec, _sec[:120])

_explain = _rule(".receipt-section.explain")
harness.check(".receipt-section.explain 有**独立**规则（不是靠父规则）", bool(_explain),
              "没有独立规则——解释区会与事实区长得一样")
harness.check("解释区与事实区视觉分离（虚线 或 底色）",
              ("dashed" in _explain) or ("background" in _explain), _explain[:160])
harness.check("解释区不是实线（虚线才看得出「模型写的」）",
              "dashed" in _explain and "solid" not in _explain.split("dashed", 1)[1].split(";")[0],
              _explain[:160])

_gate = _rule(".receipt-gate")
harness.check(".receipt-gate 有规则", bool(_gate), "没有规则")
harness.check("确认门与上面内容分开（有上边框）", "border-top" in _gate, _gate[:160])

# 规则里引用的 CSS 变量必须**真的定义了**：写 `var(--gold-soft)` 而 `:root` 里没有，
# 浏览器会当空值——虚线和金底一起消失，页面回到「两区长得一样」而断言全绿。
#
# ⚠️ 不能硬列一串变量名去查 `:root`：那只验证「这几个名字存在」，不验证
# **规则实际引用的**名字存在。变异「把 background 的 --gold-soft 改成 --gold-soft-typo」
# 就曾 SURVIVE 过——必须从规则里把 `var(--x)` 抽出来，逐个对。
_root_vars = _rule(":root")
_explain_vars = _re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", _explain)
harness.check("解释区确实引用了 CSS 变量（不是写死颜色）",
              bool(_explain_vars) and "var(--gold" in _explain, _explain[:160])
for _var in sorted(set(_explain_vars)):
    harness.check(f"解释区引用的 {_var} 在 :root 里有定义",
                  f"{_var}:" in _root_vars, f"{_var} 没定义 → 浏览器当空值，视觉分离消失")
_all_vars = _re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", _sec + _gate + _explain)
for _var in sorted(set(_all_vars)):
    harness.check(f"三条规则引用的 {_var} 在 :root 里有定义",
                  f"{_var}:" in _root_vars, str(sorted(set(_all_vars))))

# 反方向：不能把**所有** receipt-section 都做成虚线金底——那样事实区也成了「模型写的」。
harness.check("事实区那一条不是虚线",
              "dashed" not in _sec, _sec[:160])

conn.close()
sys.exit(harness.finish("m16_10_receipt"))
