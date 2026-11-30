#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2-4：`main.py` 的闸门路由 + `chat.html` 的按钮渲染。

对应 brief 步骤 5.4 的 7 条：
  ① attempt 返回 200 + ok；再调一次 already=True
  ② open 返回卡片 JSON，evidence(kind='gate_open') 的 grade IS NULL
  ③ GET /api/config/gate 默认 medium + (0.5, 2.0)
  ④ POST 非法档位 → 400
  ⑤ 不存在的 log_id → 404
  ⑥ attempt 之后新增一条 assistant 消息（挤下闸门消息）
  ⑦ 刷新 /chat 后，模板输出里有 data-gate-log 属性

全部纯本地：不调模型、不联网（GC33）。

**不碰 `chat.py`**：T4 正在改它。本套件的 gate_log 与闸门消息用真实的
`gate.record()` / `gate.render()` 造，形状与 T4 的落库完全一致，但不依赖
chat 那条链路的接线。

`grade IS NULL` 那一条（②）走的是 **HTTP → 路由 → apply_open → evidence 表**，
再用 SQL 直接问「`grade IS NULL` 是不是 1 行、`grade = 0` 是不是 0 行」。
只断言前者的话，「NULL 实现」和「0 实现」各能骗过一半（m2g_03 的教训）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, main, store
from app.services import gate

conn = db.connect(settings.db_path)

QUERY = "罗尔定理是啥来着"
ACTIONS = "逐条核对前提再动笔"
TRIGGER = "看到结论就直接套"
PRODUCT = "一份核对过的前提清单"
FAILURE = "前提里有不存在的点时，这条直接作废"

# ── 夹具：一个学科 + 一个节点 + 一张强信号 borrowed 卡 ──────────────────
SUBJECT_SLUG = "gate-routes"
subject_id = store.ensure_subject(conn, SUBJECT_SLUG, "闸门路由")
node_id = store.insert_node(conn, subject_id, "一、罗尔定理")
card_id = store.insert_card(
    conn,
    {
        "subject_id": subject_id,
        "card_type": "move",
        "title": "先验证前提再动手",
        "short_title": "验证前提",
        "trigger_text": TRIGGER,
        "action": ACTIONS,
        "product": PRODUCT,
        "failure": FAILURE,
        "status": "active",
        "source_kind": "borrowed",
        "signal": "error_corrected",
        "value_score": 0.8,
    },
)
store.link_card_node(conn, card_id, node_id, role="primary")

session_id = store.create_session(conn, subject_id, title="路由测试")
user_message = store.add_message(conn, session_id, "user", QUERY)

# 真实的 Decision + record + render：与 T4 落库形状一致。
card = store.get_card(conn, card_id)
decision = gate.Decision(
    matched=True,
    reason="blocked",
    node_id=node_id,
    node_title="一、罗尔定理",
    cards=[card],
    score=0.87,
    node_cover=0.50,
    idf_floor=2.0,
    strictness="medium",
)
LOG_ID = gate.record(
    conn, decision, session_id=session_id, message_id=int(user_message["id"])
)
rendered_gate = gate.render(decision)
gate_message = store.add_message(
    conn,
    session_id,
    "assistant",
    rendered_gate["text"],
    model=None,          # GC40：闸门消息不写 model
    meta={"gate": {
        "log_id": LOG_ID,
        "node_id": node_id,
        "node_title": "一、罗尔定理",
        "card_id": card_id,
        "score": 0.87,
        "strictness": "medium",
    }},
)
# 老消息：没有 meta —— 模板/`_enrich` 不许因此崩，也不许渲染出按钮。
old_message = store.add_message(
    conn, session_id, "assistant", "这是 M1 时代的旧回答，没有 meta。"
)


def message_count() -> int:
    return int(
        store.scalar(
            conn,
            "SELECT COUNT(*) FROM message WHERE session_id = ?",
            (session_id,),
            0,
        )
    )


# ── indexer 探针：证明 open 写的卡片消息进了索引（卡片正文有检索价值）──
indexed: list[int] = []
_real_index = main.indexer_svc.index_message


def _spy_index(conn_, settings_, message):
    indexed.append(int(message["id"]))
    return _real_index(conn_, settings_, message)


main.indexer_svc.index_message = _spy_index

try:
    print("① POST /api/gate/{id}/attempt → 200 + ok；再调一次 already=True")
    count_before = message_count()
    r1 = client.post(f"/api/gate/{LOG_ID}/attempt")
    body1 = r1.json()
    print(f"  POST /api/gate/{LOG_ID}/attempt → "
          + json.dumps(body1, ensure_ascii=False))
    harness.check("HTTP 200", r1.status_code == 200, str(r1.status_code))
    harness.check("ok is True", body1.get("ok") is True, str(body1))
    harness.check("already is False（第一次）", body1.get("already") is False,
                  str(body1.get("already")))
    harness.check("evidence_id 是 int", isinstance(body1.get("evidence_id"), int),
                  str(body1.get("evidence_id")))
    harness.check("message_id 是 int", isinstance(body1.get("message_id"), int),
                  str(body1.get("message_id")))
    count_after_first = message_count()
    harness.check("第一次 attempt 恰好新增一条消息（挤下闸门那条）",
                  count_after_first == count_before + 1,
                  f"{count_before} → {count_after_first}")
    harness.check("attempt 写的消息进了 indexer",
                  body1.get("message_id") in indexed, str(indexed))

    r2 = client.post(f"/api/gate/{LOG_ID}/attempt")
    body2 = r2.json()
    print(f"  第二次 POST /api/gate/{LOG_ID}/attempt → "
          + json.dumps(body2, ensure_ascii=False))
    harness.check("第二次 HTTP 200", r2.status_code == 200, str(r2.status_code))
    harness.check("第二次 ok is True", body2.get("ok") is True, str(body2))
    harness.check("第二次 already is True", body2.get("already") is True,
                  str(body2.get("already")))
    harness.check("第二次 evidence_id 与第一次相同",
                  body2.get("evidence_id") == body1.get("evidence_id"),
                  f"{body2.get('evidence_id')} / {body1.get('evidence_id')}")
    att_rows = store.rows(
        conn,
        "SELECT * FROM evidence WHERE kind = 'gate_attempt' AND session_id = ? "
        "ORDER BY id",
        (session_id,),
    )
    harness.check("gate_attempt 只有一行（幂等，GC39）", len(att_rows) == 1,
                  str(len(att_rows)))
    harness.check("gate_attempt 的 grade == 1.0",
                  att_rows and att_rows[0]["grade"] == 1.0,
                  repr(att_rows and att_rows[0]["grade"]))
    count_after_second = message_count()
    print(f"  [INFO] 第二次 attempt 又写了一条 assistant 消息（brief 原样："
          f"不区分 already）：{count_after_first} → {count_after_second}")

    print("② POST /api/gate/{id}/open → 卡片 JSON + evidence(kind='gate_open') 的 grade IS NULL")
    ropen = client.post(f"/api/gate/{LOG_ID}/open")
    open_body = ropen.json()
    print(f"  POST /api/gate/{LOG_ID}/open → "
          + json.dumps(open_body, ensure_ascii=False))
    harness.check("HTTP 200", ropen.status_code == 200, str(ropen.status_code))
    harness.check("ok is True", open_body.get("ok") is True, str(open_body))
    harness.check("message_id 是 int", isinstance(open_body.get("message_id"), int),
                  str(open_body.get("message_id")))
    out_card = open_body.get("card") or {}
    harness.check("card.id == 夹具卡", out_card.get("id") == card_id, str(out_card.get("id")))
    harness.check("card 四段正文原样返回（第 2 态才允许有正文）",
                  (out_card.get("trigger"), out_card.get("action"),
                   out_card.get("product"), out_card.get("failure"))
                  == (TRIGGER, ACTIONS, PRODUCT, FAILURE),
                  str(out_card))
    harness.check("card.jump 指向 /card/<id>（夹具卡没有溯源会话）",
                  out_card.get("jump") == f"/card/{card_id}", repr(out_card.get("jump")))
    harness.check("open 写的卡片消息进了 indexer",
                  open_body.get("message_id") in indexed, str(indexed))

    # HTTP 一路到 evidence 表：grade 必须是 NULL，不是 0。
    open_rows = store.rows(
        conn,
        "SELECT * FROM evidence WHERE kind = 'gate_open' AND session_id = ? "
        "ORDER BY id",
        (session_id,),
    )
    null_count = int(store.scalar(
        conn,
        "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND grade IS NULL",
        (),
        0,
    ))
    zero_count = int(store.scalar(
        conn,
        "SELECT COUNT(*) FROM evidence WHERE kind = 'gate_open' AND grade = 0",
        (),
        0,
    ))
    harness.check("gate_open 恰好一行", len(open_rows) == 1, str(len(open_rows)))
    harness.check("SQL: kind='gate_open' AND grade IS NULL 命中 1 行",
                  null_count == 1, str(null_count))
    harness.check("SQL: kind='gate_open' AND grade = 0 命中 0 行（不是把 NULL 写成 0）",
                  zero_count == 0, str(zero_count))
    if open_rows:
        ev = open_rows[0]
        harness.check("evidence.grade（Python 侧）is None", ev["grade"] is None,
                      repr(ev["grade"]))
        harness.check("evidence.card_id / message_id / source",
                      (ev["card_id"], ev["message_id"], ev["source"])
                      == (card_id, int(user_message["id"]), "user"),
                      str((ev["card_id"], ev["message_id"], ev["source"])))

    # open 写的那条 assistant 消息：卡片正文 + gate_card meta（不是 gate）。
    card_msg = store.one(
        conn, "SELECT * FROM message WHERE id = ?", (open_body.get("message_id"),)
    )
    expected_text = main._gate_card_text(out_card)
    harness.check("卡片消息 role == 'assistant' 且 model IS NULL",
                  card_msg is not None and card_msg["role"] == "assistant"
                  and card_msg["model"] is None,
                  str(card_msg and (card_msg["role"], card_msg["model"])))
    harness.check("卡片消息正文 == _gate_card_text(render_card())",
                  card_msg is not None and card_msg["content"] == expected_text,
                  repr(card_msg and card_msg["content"]))
    harness.check("正文含「什么时候用：」「怎么做：」，不含「以下是」这种垫词",
                  card_msg is not None
                  and "什么时候用：" in card_msg["content"]
                  and "怎么做：" in card_msg["content"]
                  and "以下是" not in card_msg["content"],
                  repr(card_msg and card_msg["content"]))
    card_meta = json.loads(card_msg["meta_json"]) if card_msg and card_msg["meta_json"] else {}
    harness.check("卡片消息 meta 用 gate_card 键（不会误当闸门消息）",
                  card_meta == {"gate_card": {"log_id": LOG_ID, "card_id": card_id}},
                  str(card_meta))

    print("③ GET /api/config/gate 默认返回 medium + (0.5, 2.0)")
    rconf = client.get("/api/config/gate")
    conf = rconf.json()
    print("  GET /api/config/gate → " + json.dumps(conf, ensure_ascii=False))
    harness.check("HTTP 200", rconf.status_code == 200, str(rconf.status_code))
    harness.check("默认 strictness == 'medium'", conf.get("strictness") == "medium",
                  repr(conf.get("strictness")))
    harness.check("默认 (node_cover, idf_floor) == (0.5, 2.0)",
                  (conf.get("node_cover"), conf.get("idf_floor")) == (0.5, 2.0),
                  str((conf.get("node_cover"), conf.get("idf_floor"))))
    harness.check("invalid_keys == []", conf.get("invalid_keys") == [],
                  str(conf.get("invalid_keys")))
    harness.check("返回体只有四个键",
                  set(conf) == {"strictness", "node_cover", "idf_floor", "invalid_keys"},
                  str(sorted(conf)))

    print("④ POST 非法档位 → 400")
    rbad = client.post("/api/config/gate", json={"strictness": "xxx"})
    bad_body = rbad.json()
    print("  POST /api/config/gate {\"strictness\":\"xxx\"} → "
          + json.dumps(bad_body, ensure_ascii=False))
    harness.check("HTTP 400", rbad.status_code == 400, str(rbad.status_code))
    harness.check("detail 里点出未知档位",
                  "未知档位" in str(bad_body.get("detail")), str(bad_body))
    after_bad = client.get("/api/config/gate").json()
    harness.check("非法 POST 没写进配置（仍是 medium）",
                  after_bad.get("strictness") == "medium"
                  and after_bad.get("invalid_keys") == [],
                  str(after_bad))
    # 合法档位走同一路由：证明 GateIn 是模块级模型（函数内会被当 query → 422）
    rtight = client.post("/api/config/gate", json={"strictness": " TIGHT "})
    tight = rtight.json()
    print("  POST /api/config/gate {\"strictness\":\" TIGHT \"} → "
          + json.dumps(tight, ensure_ascii=False))
    harness.check("合法档位 200 且 strip+lower 后生效（tight → 0.65 / 2.5）",
                  rtight.status_code == 200 and tight.get("strictness") == "tight"
                  and (tight.get("node_cover"), tight.get("idf_floor")) == (0.65, 2.5),
                  f"{rtight.status_code} / {tight}")
    client.post("/api/config/gate", json={"strictness": "medium"})   # 还原

    print("⑤ 不存在的 log_id → 404")
    rmiss_a = client.post("/api/gate/999999/attempt")
    rmiss_o = client.post("/api/gate/999999/open")
    print("  POST /api/gate/999999/attempt → "
          + json.dumps(rmiss_a.json(), ensure_ascii=False))
    print("  POST /api/gate/999999/open    → "
          + json.dumps(rmiss_o.json(), ensure_ascii=False))
    harness.check("attempt 404", rmiss_a.status_code == 404, str(rmiss_a.status_code))
    harness.check("open 404", rmiss_o.status_code == 404, str(rmiss_o.status_code))
    harness.check("detail == '闸门记录不存在'",
                  rmiss_a.json().get("detail") == "闸门记录不存在"
                  and rmiss_o.json().get("detail") == "闸门记录不存在",
                  f"{rmiss_a.json()} / {rmiss_o.json()}")
    # session_id 为 NULL 的 gate_log 也不能过（路由先查这一列）
    with conn:
        null_log = store.insert(
            conn,
            "gate_log",
            {
                "session_id": None,
                "message_id": None,
                "problem_id": None,
                "matched_card_ids": "[]",
                "decision": "pass",
                "score": 0.0,
                "reason": "no_question",
                "threshold": 0.5,
                "strictness": "medium",
                "phase": None,
                "created_at": store.utcnow(),
            },
        )
    rnull = client.post(f"/api/gate/{null_log}/attempt")
    harness.check("session_id 为 NULL 的 gate_log → 404", rnull.status_code == 404,
                  f"{rnull.status_code} / {rnull.json()}")

    print("⑥ attempt 之后新增一条 assistant 消息（挤下闸门消息）")
    pushed = store.one(
        conn, "SELECT * FROM message WHERE id = ?", (body1.get("message_id"),)
    )
    harness.check("消息存在且 role == 'assistant'",
                  pushed is not None and pushed["role"] == "assistant",
                  str(pushed))
    harness.check("正文 == 「好。那你继续问 —— 我不打断了。」",
                  pushed is not None
                  and pushed["content"] == "好。那你继续问 —— 我不打断了。",
                  repr(pushed and pushed["content"]))
    harness.check("model IS NULL（不是模型答的）",
                  pushed is not None and pushed["model"] is None,
                  repr(pushed and pushed["model"]))
    harness.check("它排在闸门消息之后（闸门按钮被挤上去）",
                  pushed is not None and int(pushed["id"]) > int(gate_message["id"]),
                  f"{pushed and pushed['id']} / gate={gate_message['id']}")
    # 现状记录：`latest_gate_meta` 找的是「最近一条**带 gate 的** assistant」，
    # 新写一条不带 gate 的消息不会改变它 → 冷却仍在。这不是本任务能修的
    # （修点在 store.py / gate.py），写进报告。
    latest = store.latest_gate_meta(conn, session_id)
    d_after = gate.decide(conn, session_id, QUERY)
    print(f"  [INFO] attempt 之后 latest_gate_meta.message_id = "
          f"{latest and latest['message_id']}（闸门={gate_message['id']}），"
          f"decide → {d_after.reason}")

    print("⑦ 刷新 /chat → 模板输出里有 data-gate-log")
    page = client.get(
        "/chat", params={"subject": SUBJECT_SLUG, "session_id": session_id}
    )
    html = page.text
    harness.check("HTTP 200", page.status_code == 200, str(page.status_code))
    harness.check(f'含 data-gate-log="{LOG_ID}"',
                  f'data-gate-log="{LOG_ID}"' in html,
                  html[html.find("gate-actions") : html.find("gate-actions") + 300])
    harness.check("整个页面只有一处闸门按钮组（旧的无 meta 消息不渲染）",
                  html.count("data-gate-log=") == 1,
                  str(html.count("data-gate-log=")))
    harness.check("按钮组带 data-card-id",
                  f'data-card-id="{card_id}"' in html,
                  html[html.find("gate-actions") : html.find("gate-actions") + 300])
    harness.check("两个按钮都在（我想出来了 / 直接看卡）",
                  'data-gate-act="attempt"' in html and 'data-gate-act="open"' in html
                  and "我想出来了" in html and "直接看卡" in html,
                  html[html.find("gate-actions") : html.find("gate-actions") + 400])
finally:
    main.indexer_svc.index_message = _real_index

print("⑧ _enrich 的 gate 字段：老消息/坏数据一律 None，只有 dict 才透出")
plain = {
    "id": 1, "role": "assistant", "content": "旧消息",
    "parts_json": None, "meta_json": None,
}
harness.check("无 meta 的老消息 → gate is None",
              main._enrich([plain])[0]["gate"] is None,
              str(main._enrich([plain])[0].get("gate")))
bad = {**plain, "meta_json": "{oops json"}
harness.check("坏 meta_json 不抛错且 gate is None",
              main._enrich([bad])[0]["gate"] is None,
              str(main._enrich([bad])[0].get("gate")))
not_dict = {**plain, "meta_json": json.dumps({"gate": "abc"})}
harness.check("gate 值不是 dict → None", main._enrich([not_dict])[0]["gate"] is None,
              str(main._enrich([not_dict])[0].get("gate")))
other_key = {**plain, "meta_json": json.dumps({"gate_card": {"log_id": 3}})}
harness.check("gate_card 键不算闸门（键名精确）",
              main._enrich([other_key])[0]["gate"] is None,
              str(main._enrich([other_key])[0].get("gate")))
good = {**plain, "meta_json": json.dumps({"gate": {"log_id": 3}})}
harness.check("gate 是 dict → 原样透出",
              main._enrich([good])[0]["gate"] == {"log_id": 3},
              str(main._enrich([good])[0].get("gate")))

print("⑨ _gate_card_text：有才给，空字段不留空行")
empty_card = main._gate_card_text({})
harness.check("空 dict → 空串", empty_card == "", repr(empty_card))
title_only = main._gate_card_text({"title": "只有标题"})
harness.check("只有标题 → 只有标题一行", title_only == "只有标题", repr(title_only))
full = main._gate_card_text(out_card)
harness.check("四段齐全时按 什么时候用/怎么做/该得到/什么时候它不灵 排序",
              full == (
                  "先验证前提再动手"
                  f"\n\n什么时候用：{TRIGGER}"
                  f"\n\n怎么做：{ACTIONS}"
                  f"\n\n该得到：{PRODUCT}"
                  f"\n\n什么时候它不灵：{FAILURE}"
              ),
              repr(full))

print("⑩ 路由路径与方法")
routes = {}
for route in client.app.routes:
    path = getattr(route, "path", "")
    methods = getattr(route, "methods", None)
    if path.startswith("/api/gate/") or path == "/api/config/gate":
        # 同一 path 有 GET / POST 两条 APIRoute，必须并集：
        # 直接赋值会被后一条覆盖，GET 那条永远查不到（本测试第一版踩过）。
        routes.setdefault(path, set()).update(methods or ())
print("  " + str({k: sorted(v) for k, v in routes.items()}))
harness.check("POST /api/gate/{log_id}/attempt 已注册",
              "POST" in routes.get("/api/gate/{log_id}/attempt", set()), str(routes))
harness.check("POST /api/gate/{log_id}/open 已注册",
              "POST" in routes.get("/api/gate/{log_id}/open", set()), str(routes))
harness.check("GET + POST /api/config/gate 已注册",
              {"GET", "POST"} <= routes.get("/api/config/gate", set()), str(routes))

print("⑪ open 的「卡片已不可用」分支：卡归档后 → 404（不是空守卫）")
harness.check("归档前 open 会拿到卡（正例，防下面那条恒真）",
              gate.card_for(conn, LOG_ID) is not None, "")
store.set_card_status(conn, card_id, "deprecated")
count_before_gone = message_count()
rgone = client.post(f"/api/gate/{LOG_ID}/open")
gone_body = rgone.json()
print(f"  POST /api/gate/{LOG_ID}/open（卡已归档）→ "
      + json.dumps(gone_body, ensure_ascii=False))
harness.check("HTTP 404", rgone.status_code == 404, str(rgone.status_code))
harness.check("detail == '卡片已不可用'",
              gone_body.get("detail") == "卡片已不可用", str(gone_body))
# 用消息行数而不是 indexer 探针：探针在 finally 里已还原，此时再数 indexed
# 是恒真的空守卫（即便真写了一条消息，spy 也不会被调用）。
harness.check("404 分支没有多写 assistant 消息",
              message_count() == count_before_gone,
              f"{count_before_gone} → {message_count()}")

conn.close()
sys.exit(harness.finish("m2g_05_routes"))
