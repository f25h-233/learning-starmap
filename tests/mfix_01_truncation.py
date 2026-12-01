#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M2.4：输出预算可配置 + 截断不再静默。

**这是一个真实事故的回归测试**（2026-12-01）：
聊天预算写死 `max_tokens=4000`，而思考 token 从同一份预算里扣。真实库
`message#170`/`#176` 的正文断在半句、`#178` 干脆一个字没剩（4000 全被思考吃光），
而这三条在 `message.tokens_out` 里看起来都只是「用了 4000」，`llm_call.status`
还写着 `ok`——事后完全查不出来。

本套件守四件事：
  ① 预算由配置决定，不再是调用点的字面量；
  ② `finish_reason=length`（含流式路径）能被认出来；
  ③ 截断要**落库进 message.meta_json**，刷新页面还在；
  ④ 前端拿得到 `truncated`，页面上看得见提示。

⚠️ 判据部分必须直接测 `is_truncated()` 本身：只测 HTTP 的话，
   把判据改坏、再让假端点永远回 stop，测试照样全绿（空守卫）。
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from app import db, store
from app.config import DEFAULT_TOKEN_BUDGETS, Provider
from app.llm import LLMResult, is_truncated
from app.services import chat as chat_svc

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])


# ── 假 OpenAI 端点：记录请求体，按剧本回普通或流式 ────────────────────


class FakeOpenAI:
    """假的 /chat/completions。`finish` 决定收尾帧，`content` 是正文。"""

    def __init__(self, *, finish: str = "stop", content: str = "收到。") -> None:
        fake = self
        self.finish = finish
        self.content = content
        self.payloads: list[dict] = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                if not self.path.endswith("/chat/completions"):
                    self.send_error(404)
                    return
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                payload = json.loads(raw or b"{}")
                fake.payloads.append(payload)
                if payload.get("stream"):
                    self._stream(payload)
                else:
                    self._json(payload)

            def _json(self, payload: dict) -> None:
                self._send_json(
                    {
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": fake.content},
                                "finish_reason": fake.finish,
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 12,
                            "completion_tokens": int(payload.get("max_tokens") or 0),
                        },
                    }
                )

            def _stream(self, payload: dict) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def emit(obj: dict) -> None:
                    data = "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"
                    self.wfile.write(data.encode("utf-8"))
                    self.wfile.flush()

                emit(
                    {
                        "choices": [
                            {"index": 0, "delta": {"content": fake.content}, "finish_reason": None}
                        ]
                    }
                )
                emit({"choices": [{"index": 0, "delta": {}, "finish_reason": fake.finish}]})
                emit(
                    {
                        "choices": [],
                        "usage": {
                            "prompt_tokens": 12,
                            "completion_tokens": int(payload.get("max_tokens") or 0),
                        },
                    }
                )
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

            def _send_json(self, obj: dict) -> None:
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def install(self) -> None:
        """把这个端点挂成 chat 的主模型（内存里改，不碰磁盘配置）。"""
        settings.providers["fake"] = Provider(
            name="fake", kind="openai", base_url=self.base_url, api_key="x", timeout=30.0
        )
        settings.task_models["chat"] = ["fake:fake-model"]

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def fresh(title: str) -> int:
    return store.create_session(conn, mid, title=title)


def last_assistant_meta(sid: int) -> dict:
    row = store.one(
        conn,
        "SELECT meta_json FROM message WHERE session_id = ? AND role = 'assistant' "
        "ORDER BY id DESC LIMIT 1",
        (sid,),
    )
    return json.loads((row or {}).get("meta_json") or "{}")


def sse_events(sid: int, text: str) -> list[dict]:
    events: list[dict] = []
    with client.stream(
        "POST", f"/api/chat/{sid}/stream", json={"text": text, "extract": False}
    ) as resp:
        assert resp.status_code == 200, resp.text[:200]
        for line in resp.iter_lines():
            line = line.strip() if isinstance(line, str) else line.decode().strip()
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


print("① 判据本身（直接测函数，不靠 HTTP —— 否则判据改坏了测试也不会红）")
harness.check("length 认定截断", is_truncated("length", 4000, 4000))
harness.check("max_tokens 认定截断（Anthropic 风格用词）",
              is_truncated("max_tokens", 10, 16000))
harness.check("MAX_TOKENS 大小写变体也认", is_truncated("MAX_TOKENS", 10, 16000))
harness.check("stop 不算截断，哪怕数字刚好顶格",
              not is_truncated("stop", 16000, 16000))
harness.check("未回 finish_reason + 顶格 → 判截断（兼容端点退路）",
              is_truncated(None, 16000, 16000))
harness.check("未回 finish_reason + 差 1 不算（不许因为接近就误报）",
              not is_truncated(None, 15999, 16000))
harness.check("预算为 0（不传 max_tokens）时不判截断",
              not is_truncated(None, 99999, 0))
harness.check("正常长度不截断", not is_truncated("stop", 3712, 16000))

print("② 预算从配置解析，不再是调用点字面量")
CHAT_BUDGET = DEFAULT_TOKEN_BUDGETS["chat"]
# 不断言字面量：预算本来就会调（本次就从 16000 调到 32000），写死数字只会
# 让下次调参时测试先红。要守的是**性质**：比事故时的 4000 大得多、且所有任务都有份。
harness.check("chat 预算远大于事故值 4000", CHAT_BUDGET >= 16000, str(CHAT_BUDGET))
harness.check("每个已知任务都有预算",
              all(t in DEFAULT_TOKEN_BUDGETS for t in
                  ("chat", "tree", "extract", "extract_self", "digest", "receipt", "grade")),
              str(sorted(DEFAULT_TOKEN_BUDGETS)))
harness.check("取卡的预算小于聊天（它只要 1–3 张卡，别浪费）",
              DEFAULT_TOKEN_BUDGETS["extract"] < CHAT_BUDGET,
              f"extract={DEFAULT_TOKEN_BUDGETS['extract']} chat={CHAT_BUDGET}")
harness.check("settings 解析到 chat 预算", settings.token_budget("chat") == CHAT_BUDGET,
              str(settings.token_budget("chat")))
harness.check("显式 override 优先", settings.token_budget("chat", 1234) == 1234)
harness.check("未列出的任务落到兜底", settings.token_budget("从没见过的任务") == 16000,
              str(settings.token_budget("从没见过的任务")))
settings.raw["llm"] = {"chat": 24000}
harness.check("[llm].chat 覆盖内置默认", settings.token_budget("chat") == 24000,
              str(settings.token_budget("chat")))
harness.check("override 仍然压过 [llm]", settings.token_budget("chat", 999) == 999)
settings.raw["llm"] = {"chat": 0}
harness.check("[llm].chat=0 → 不传该参数（0 是有意义的值，不是没配）",
              settings.token_budget("chat") == 0)
settings.raw.pop("llm", None)

print("③ 非流式：finish_reason=length → 响应/落库/页面三处都要说清楚")
fake = FakeOpenAI(finish="length", content="回答写到一半就断了")
fake.install()
try:
    sid = fresh("截断-非流式")
    resp = client.post(f"/api/chat/{sid}/turn", json={"text": "讲讲导数", "extract": False})
    harness.check("HTTP 200", resp.status_code == 200, resp.text[:200])
    body = resp.json()
    harness.check("响应带 truncated=true", body.get("truncated") is True, str(body.get("truncated")))
    harness.check("上游收到的 max_tokens 是配置值（不再是写死的 4000）",
                  fake.payloads and fake.payloads[-1].get("max_tokens") == CHAT_BUDGET,
                  str(fake.payloads[-1].get("max_tokens") if fake.payloads else None))
    meta = last_assistant_meta(sid)
    harness.check("截断标记落进 message.meta_json", meta.get("truncated") is True, str(meta))
    harness.check("meta 记下了预算", meta.get("max_tokens") == CHAT_BUDGET, str(meta))
    harness.check("meta 记下了 finish_reason", meta.get("finish_reason") == "length", str(meta))
    page = client.get(f"/chat?session_id={sid}").text
    harness.check("页面刷新后仍看得见截断提示", "回答被输出上限截断" in page)
    harness.check("提示里写明预算", str(CHAT_BUDGET) in page)
finally:
    fake.stop()

print("④ 流式（产品路径）：SSE 收尾帧也要能认出截断")
fake = FakeOpenAI(finish="length", content="流式回答写到一半")
fake.install()
try:
    sid = fresh("截断-流式")
    events = sse_events(sid, "讲讲积分")
    done = next((e for e in events if e.get("type") == "done"), None)
    harness.check("有 done 事件", done is not None, str([e.get("type") for e in events]))
    harness.check("done.truncated=true", (done or {}).get("truncated") is True,
                  str((done or {}).get("truncated")))
    harness.check("done 带预算数字", (done or {}).get("max_tokens") == CHAT_BUDGET,
                  str((done or {}).get("max_tokens")))
    harness.check("上游流式请求的 max_tokens 是配置值",
                  fake.payloads and fake.payloads[-1].get("max_tokens") == CHAT_BUDGET,
                  str(fake.payloads[-1].get("max_tokens") if fake.payloads else None))
    meta = last_assistant_meta(sid)
    harness.check("流式也落库截断标记", meta.get("truncated") is True, str(meta))
    # 收尾帧不能被当成正文发出去
    harness.check("正文里没有混进 finish 帧的 JSON",
                  not any("finish_reason" in (e.get("delta") or "")
                          for e in events if e.get("type") == "content"), "")
    # 最后一帧的正文不许被收尾块吞掉
    streamed = "".join(e.get("delta") or "" for e in events if e.get("type") == "content")
    harness.check("流式正文完整（收尾帧没吃掉最后一段字）",
                  streamed == "流式回答写到一半", repr(streamed))
finally:
    fake.stop()

print("⑤ 正常写完（stop）时不许出现任何截断提示")
fake = FakeOpenAI(finish="stop", content="这是一条正常写完的回答。")
fake.install()
try:
    sid = fresh("正常-stop")
    resp = client.post(f"/api/chat/{sid}/turn", json={"text": "你好", "extract": False})
    harness.check("HTTP 200", resp.status_code == 200, resp.text[:200])
    harness.check("truncated=false", resp.json().get("truncated") is False,
                  str(resp.json().get("truncated")))
    harness.check("meta 里没有截断键", "truncated" not in last_assistant_meta(sid),
                  str(last_assistant_meta(sid)))
    harness.check("页面没有截断提示",
                  "回答被输出上限截断" not in client.get(f"/chat?session_id={sid}").text)
    events = sse_events(sid, "再来一句")
    done = next((e for e in events if e.get("type") == "done"), {})
    harness.check("流式 done.truncated=false", done.get("truncated") is False,
                  str(done.get("truncated")))
finally:
    fake.stop()

print("⑥ 配置真的会被读到并原样发给上游（不是只有默认值改了）")
# ⚠️ 这里必须用一个**与内置默认不同**的数字：之前写的是 32000，而默认值后来
#    也变成 32000 了 → 就算 `[llm]` 整段被无视，断言照样绿（空守卫）。
TUNED = CHAT_BUDGET + 7919
settings.raw["llm"] = {"chat": TUNED}
fake = FakeOpenAI(finish="stop", content="长回答。")
fake.install()
try:
    sid = fresh(f"配置-{TUNED}")
    client.post(f"/api/chat/{sid}/turn", json={"text": "再讲讲", "extract": False})
    harness.check(f"[llm].chat={TUNED} 时上游收到 {TUNED}",
                  fake.payloads and fake.payloads[-1].get("max_tokens") == TUNED,
                  str(fake.payloads[-1].get("max_tokens") if fake.payloads else None))
finally:
    fake.stop()
    settings.raw.pop("llm", None)

print("⑦ 空正文的报错要说清「思考吃掉了」（#178 那种情况）")
import app.llm as llm_mod

try:
    llm_mod._extract_text(
        {
            "choices": [
                {
                    "message": {"content": "", "reasoning_content": "想了很久很久" * 10},
                    "finish_reason": "length",
                }
            ]
        }
    )
    harness.check("空正文应当报错", False)
except llm_mod.LLMError as exc:
    harness.check("空正文报错提到思考", "思考" in str(exc), str(exc))
    harness.check("空正文报错带思考量", "字符" in str(exc), str(exc))

conn.close()
raise SystemExit(harness.finish("mfix_01 输出预算与截断"))
