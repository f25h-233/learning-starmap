"""LLM 调用：OpenAI 兼容协议 + 按任务降级 + JSON 修复重试。

为什么不装 instructor：
  它的核心价值是「schema 校验失败 → 把错误喂回去重试」。这段逻辑不到 60 行，
  而它要拖进各家厂商 SDK。BYOK 场景下很多兼容端点并不完整支持
  response_format=json_schema，反而是「提示词要求 JSON + 自己校验 + 带错误重试」
  更稳。以后真想换 instructor，只用改 complete_json 一个函数。

设计文档 §5：主模型报错时按序退下一个；这一个失败不能把抽出来的卡卡死。
"""

from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from .config import Provider, Settings
from .db import utcnow

# 日志里正文截断长度，防止一次大响应把库撑爆
LOG_TEXT_LIMIT = 100_000


class LLMError(RuntimeError):
    def __init__(self, message: str, attempts: list[str] | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    attempts: list[str] = field(default_factory=list)
    # `finish_reason="length"` 说明模型是**被预算腰斩**的，不是写完的。
    # 2026-12-01 之前这里没有这个字段，于是截断完全静默：用户只看到回答说到一半没了，
    # 库里 `tokens_out` 恰好等于预算，没有任何一处提示（真实库 message#170/#176/#178）。
    finish_reason: str | None = None
    truncated: bool = False
    max_tokens: int = 0


# 各家的「写满了」用词：OpenAI/兼容端点多是 `length`，Anthropic 风格是 `max_tokens`。
TRUNCATION_FINISH = frozenset({"length", "max_tokens", "MAX_TOKENS"})


def is_truncated(finish_reason: str | None, tokens_out: int, max_tokens: int) -> bool:
    """这一轮是不是被 max_tokens 截断了。

    主判据是 `finish_reason`；有的兼容端点不回这个字段，退一步看
    「输出 token 恰好顶到预算」——正常写完几乎不会刚好等于上限。
    只在 `finish_reason is None` 时用这条退路，免得把「刚好 4000 但 stop」误判。
    """
    if finish_reason in TRUNCATION_FINISH:
        return True
    if finish_reason is None and max_tokens and tokens_out >= max_tokens:
        return True
    return False


# ── 单次调用 ──────────────────────────────────────────────────────────


class _Transient(Exception):
    """可重试的一次性故障（超时、连接失败、429、5xx）。"""


def _mock_call(prov: Provider, task: str, messages: list[dict]) -> dict:
    raw = prov.responses.get(task) or prov.responses.get("default")
    if raw is None:
        raise LLMError(f"mock provider {prov.name!r} 没有为任务 {task!r} 配 responses")
    return {"choices": [{"message": {"role": "assistant", "content": raw}}], "usage": {}}


def _post_openai(
    prov: Provider,
    model: str,
    messages: list[dict],
    *,
    temperature: float,
    max_tokens: int,
    json_mode: bool,
    timeout: float | None,
) -> dict:
    if not prov.base_url:
        raise LLMError(f"provider {prov.name!r} 没配 base_url")
    url = f"{prov.base_url}/chat/completions"
    headers = {"Content-Type": "application/json", **prov.headers}
    if prov.api_key:
        headers["Authorization"] = f"Bearer {prov.api_key}"

    def _send(use_json_mode: bool) -> dict:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = int(max_tokens)
        if use_json_mode:
            payload["response_format"] = {"type": "json_object"}
        client_kwargs: dict[str, Any] = {"timeout": httpx.Timeout(timeout or prov.timeout, connect=15.0)}
        if prov.proxy:
            client_kwargs["proxy"] = prov.proxy
        with httpx.Client(**client_kwargs) as client:
            resp = client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            body = resp.text[:2000]
            if resp.status_code in (429,) or resp.status_code >= 500:
                raise _Transient(f"HTTP {resp.status_code}: {body}")
            raise LLMError(f"{prov.name} HTTP {resp.status_code}: {body}")
        return resp.json()

    try:
        return _send(json_mode)
    except _Transient:
        raise
    except LLMError as exc:
        # 有的兼容端点不认 response_format，退回普通模式再试一次
        if json_mode and "response_format" in str(exc):
            return _send(False)
        raise


def _extract_message(message: dict) -> tuple[str, str | None]:
    """从一条 message 里取出 (正文, 思考)。

    思考**不是**给用户看的正文，但它有用：截断发生时「思考把预算吃光了」和
    「正文写不下了」是两种不同的故障，只有把思考一并取出来才分得清。
    """
    reasoning = message.get("reasoning_content") or message.get("reasoning")
    text = message.get("content")
    if isinstance(text, list):  # 少数端点回的是内容块数组
        text = "".join(
            part.get("text", "") for part in text if isinstance(part, dict)
        )
    return (text or "").strip(), (reasoning.strip() if isinstance(reasoning, str) else None)


def _extract_text(data: dict) -> tuple[str, int, int]:
    choices = data.get("choices") or []
    if not choices:
        raise LLMError(f"响应里没有 choices：{json.dumps(data, ensure_ascii=False)[:500]}")
    text, reasoning = _extract_message(choices[0].get("message") or {})
    if not text:
        consumed = len(reasoning or "")
        hint = f"（这一轮思考了 {consumed} 字符，正文一个字没剩下）" if consumed else ""
        raise LLMError(
            f"模型返回了空内容{hint}（常见原因：max_tokens 太小，额度被思考吃光了）"
        )
    usage = data.get("usage") or {}
    return text, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)


def _log_call(
    conn,
    task: str,
    prov: Provider,
    model: str,
    status: str,
    *,
    error: str | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    latency_ms: int = 0,
    session_id: int | None = None,
    request: list[dict] | None = None,
    response: str | None = None,
) -> None:
    if conn is None:
        return
    try:
        conn.execute(
            """
            INSERT INTO llm_call(task, provider, model, status, error, tokens_in, tokens_out,
                                 latency_ms, session_id, request_json, response_text, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                task,
                prov.name,
                model,
                status,
                error,
                tokens_in,
                tokens_out,
                latency_ms,
                session_id,
                json.dumps(request, ensure_ascii=False)[:LOG_TEXT_LIMIT] if request else None,
                (response or "")[:LOG_TEXT_LIMIT] or None,
                utcnow(),
            ),
        )
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        # 记账失败**不能**影响主流程，但也绝不能像 2026-12-01 之前那样静默吞掉：
        # 当时截断状态写成 `truncated`，被 0001 的 CHECK 拦下，异常在这里消失，
        # 于是一整轮真实截断在账本里一行都没有，排查时完全看不见。
        # 至少往 stderr 留一声，别再让「记账坏了」装成「什么都没发生」。
        print(
            f"[llm] 记账失败（{task} {status}）：{type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )


# ── 对外接口 ──────────────────────────────────────────────────────────


def _mock_finish(prov: Provider, task: str) -> str:
    """mock provider 默认 `stop`；测试要模拟截断时在 responses 里加
    `"<task>_finish" = "length"`。"""
    return str(prov.responses.get(f"{task}_finish") or "stop")


def complete(
    task: str,
    messages: list[dict],
    settings: Settings,
    *,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    json_mode: bool = False,
    timeout: float | None = None,
    conn=None,
    session_id: int | None = None,
) -> LLMResult:
    """按任务配置的候选模型依次尝试。全失败才抛 LLMError。

    `max_tokens=None`（默认）表示**交给配置决定**（§5 `[llm]`）。调用点不再各自
    写死数字：聊天写死 4000 就是这一次用户炸锅的原因。
    """
    budget = settings.token_budget(task, max_tokens)
    errors: list[str] = []
    candidates = settings.candidates(task)
    for prov, model in candidates:
        for attempt in range(2):
            started = time.perf_counter()
            try:
                if prov.is_mock:
                    data = _mock_call(prov, task, messages)
                    finish = _mock_finish(prov, task)
                else:
                    data = _post_openai(
                        prov,
                        model,
                        messages,
                        temperature=temperature,
                        max_tokens=budget,
                        json_mode=json_mode,
                        timeout=timeout,
                    )
                    choices = data.get("choices") or [{}]
                    finish = choices[0].get("finish_reason")
                text, tin, tout = _extract_text(data)
                latency = int((time.perf_counter() - started) * 1000)
                cut = is_truncated(finish, tout, budget)
                if cut:
                    # 截断**不能**记成 ok：真实库里 message#170 的正文断在半句，
                    # 这一行却写着 status=ok、tokens_out=4000，事后完全查不出来。
                    print(
                        f"[llm] {task} 被截断：finish_reason={finish!r} "
                        f"tokens_out={tout}/{budget}——把 [llm].{task} 调大",
                        flush=True,
                    )
                _log_call(
                    conn,
                    task,
                    prov,
                    model,
                    "truncated" if cut else "ok",
                    error=(
                        f"finish_reason={finish!r}，输出 {tout} token 顶到上限 {budget}"
                        if cut else None
                    ),
                    tokens_in=tin,
                    tokens_out=tout,
                    latency_ms=latency,
                    session_id=session_id,
                    request=messages,
                    response=text,
                )
                return LLMResult(
                    text=text,
                    provider=prov.name,
                    model=model,
                    tokens_in=tin,
                    tokens_out=tout,
                    latency_ms=latency,
                    attempts=errors,
                    finish_reason=finish,
                    truncated=cut,
                    max_tokens=budget,
                )
            except _Transient as exc:
                errors.append(f"{prov.name}/{model}: {exc}")
                if attempt == 0:
                    time.sleep(1.5)
                    continue
            except Exception as exc:  # noqa: BLE001 —— 任何失败都要能退到下一个候选
                errors.append(f"{prov.name}/{model}: {exc}")
                _log_call(
                    conn,
                    task,
                    prov,
                    model,
                    "error",
                    error=str(exc)[:2000],
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    session_id=session_id,
                    request=messages,
                )
                break

    raise LLMError(
        "所有候选模型都失败了：\n" + "\n".join(f"  - {e}" for e in errors), attempts=errors
    )


_FENCE_RE = re.compile(r"^\s*```(?:json|JSON)?\s*|\s*```\s*$")


def parse_json_loose(text: str) -> Any:
    """模型爱在 JSON 外面裹代码块或客套话，这里做宽容解析。"""
    cleaned = _FENCE_RE.sub("", text.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end > start:
            snippet = cleaned[start : end + 1]
            try:
                return json.loads(snippet)
            except json.JSONDecodeError:
                continue
    raise ValueError("输出里找不到合法 JSON")


def complete_json(
    task: str,
    messages: list[dict],
    settings: Settings,
    *,
    validate: Callable[[Any], None] | None = None,
    repair_attempts: int = 1,
    retry_truncated: bool = True,
    **kwargs: Any,
) -> tuple[Any, LLMResult]:
    """要求 JSON 输出；不合格就把错误喂回去重来。

    `retry_truncated`：被 max_tokens 腰斩时要不要重来一次。**重试不换模型、不加大
    预算**——同样的输入、同样的上限，重来一次大概率还是断在同一处。真正管用的是
    把预算调大（配置 `[llm].<task>`），所以这里重试只是给「这次碰巧话说长了」兜底。
    """
    convo = list(messages)
    last_error: Exception | None = None
    for _ in range(repair_attempts + 1):
        result = complete(task, convo, settings, json_mode=True, **kwargs)
        try:
            obj = parse_json_loose(result.text)
            if validate is not None:
                validate(obj)
            return obj, result
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if result.truncated and not retry_truncated:
                raise LLMError(
                    f"输出被 max_tokens={result.max_tokens} 截断，JSON 不完整：{exc}"
                ) from exc
            convo = list(messages) + [
                {"role": "assistant", "content": result.text[:6000]},
                {
                    "role": "user",
                    "content": (
                        f"上面的输出不能直接用：{exc}\n"
                        "请重新输出，**只给合法 JSON**：不要 markdown 代码块、不要任何解释文字、"
                        "不要省略字段。"
                    ),
                },
            ]
    raise LLMError(f"JSON 输出连续不合格：{last_error}")


# ── 流式 ──────────────────────────────────────────────────────────────


def _stream_one(
    prov: Provider,
    model: str,
    messages: list[dict],
    temperature: float,
    max_tokens: int,
    timeout: float | None,
):
    """往上游发一次流式请求，逐块吐出 {model, content, reasoning, usage}。

    末尾会多吐一个 `{"finish_reason": ...}` 块（没有内容，只有收尾信息）：
    流式路径同样要能认出「被 max_tokens 腰斩」，否则用户看到的就是话说到一半
    没有下文，而日志里什么异常都没有。
    """
    if prov.is_mock:
        raw = prov.responses.get("chat") or prov.responses.get("default") or ""
        yield {"model": "mock", "content": raw, "reasoning": None, "usage": None}
        yield {"finish_reason": _mock_finish(prov, "chat")}
        return

    url = f"{prov.base_url}/chat/completions"
    headers = {"Content-Type": "application/json", **prov.headers}
    if prov.api_key:
        headers["Authorization"] = f"Bearer {prov.api_key}"
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if max_tokens:
        payload["max_tokens"] = int(max_tokens)

    client_kwargs: dict[str, Any] = {"timeout": httpx.Timeout(timeout or prov.timeout, connect=15.0)}
    if prov.proxy:
        client_kwargs["proxy"] = prov.proxy

    yield {"model": model, "content": None, "reasoning": None, "usage": None}
    finish_reason: str | None = None
    with httpx.Client(**client_kwargs) as client:
        with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                body = resp.read().decode("utf-8", "replace")[:500]
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise _Transient(f"HTTP {resp.status_code}: {body}")
                raise LLMError(f"{prov.name} HTTP {resp.status_code}: {body}")
            for line in resp.iter_lines():
                if not line:
                    continue
                if line.startswith("data:"):
                    data = line[5:].strip()
                else:
                    data = line.strip()
                if data == "[DONE]":
                    break
                if not data.startswith("{"):
                    continue
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or []
                choice = choices[0] if choices else {}
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                delta = choice.get("delta") or {}
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                content = delta.get("content")
                usage = obj.get("usage")
                if reasoning or content or usage:
                    yield {"model": model, "content": content, "reasoning": reasoning, "usage": usage}
    yield {"finish_reason": finish_reason}


def stream(
    task: str,
    messages: list[dict],
    settings: Settings,
    *,
    temperature: float = 0.6,
    max_tokens: int | None = None,
    timeout: float | None = None,
):
    """流式调用。候选模型按序试；一旦开始吐字就不再换人（换人会重复内容）。

    `max_tokens=None`（默认）交给配置（`Settings.token_budget`），与 `complete` 一致。
    """
    budget = settings.token_budget(task, max_tokens)
    errors: list[str] = []
    for prov, model in settings.candidates(task):
        started = False
        try:
            for chunk in _stream_one(prov, model, messages, temperature, budget, timeout):
                if chunk.get("content") or chunk.get("reasoning"):
                    started = True
                yield chunk
            return
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{prov.name}/{model}: {type(exc).__name__}: {str(exc)[:200]}")
            if started:
                raise LLMError("流式过程中断了：" + "；".join(errors)) from exc
            continue
    raise LLMError("所有候选模型都失败了：\n" + "\n".join(f"  - {e}" for e in errors))
