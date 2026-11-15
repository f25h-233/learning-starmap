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


def _extract_text(data: dict) -> tuple[str, int, int]:
    choices = data.get("choices") or []
    if not choices:
        raise LLMError(f"响应里没有 choices：{json.dumps(data, ensure_ascii=False)[:500]}")
    message = choices[0].get("message") or {}
    text = message.get("content")
    if isinstance(text, list):  # 少数端点回的是内容块数组
        text = "".join(
            part.get("text", "") for part in text if isinstance(part, dict)
        )
    text = (text or "").strip()
    if not text:
        raise LLMError("模型返回了空内容（常见原因：max_tokens 太小，额度被思考吃光了）")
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
    except Exception:
        # 记账失败绝不能影响主流程
        pass


# ── 对外接口 ──────────────────────────────────────────────────────────


def complete(
    task: str,
    messages: list[dict],
    settings: Settings,
    *,
    temperature: float = 0.3,
    max_tokens: int = 4000,
    json_mode: bool = False,
    timeout: float | None = None,
    conn=None,
    session_id: int | None = None,
) -> LLMResult:
    """按任务配置的候选模型依次尝试。全失败才抛 LLMError。"""
    errors: list[str] = []
    candidates = settings.candidates(task)
    for prov, model in candidates:
        for attempt in range(2):
            started = time.perf_counter()
            try:
                data = (
                    _mock_call(prov, task, messages)
                    if prov.is_mock
                    else _post_openai(
                        prov,
                        model,
                        messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        json_mode=json_mode,
                        timeout=timeout,
                    )
                )
                text, tin, tout = _extract_text(data)
                latency = int((time.perf_counter() - started) * 1000)
                _log_call(
                    conn,
                    task,
                    prov,
                    model,
                    "ok",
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
    **kwargs: Any,
) -> tuple[Any, LLMResult]:
    """要求 JSON 输出；不合格就把错误喂回去重来。"""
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
    """往上游发一次流式请求，逐块吐出 {model, content, reasoning, usage}。"""
    if prov.is_mock:
        raw = prov.responses.get("chat") or prov.responses.get("default") or ""
        yield {"model": "mock", "content": raw, "reasoning": None, "usage": None}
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
                delta = (choices[0].get("delta") or {}) if choices else {}
                reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                content = delta.get("content")
                usage = obj.get("usage")
                if reasoning or content or usage:
                    yield {"model": model, "content": content, "reasoning": reasoning, "usage": usage}


def stream(
    task: str,
    messages: list[dict],
    settings: Settings,
    *,
    temperature: float = 0.6,
    max_tokens: int = 4000,
    timeout: float | None = None,
):
    """流式调用。候选模型按序试；一旦开始吐字就不再换人（换人会重复内容）。"""
    errors: list[str] = []
    for prov, model in settings.candidates(task):
        started = False
        try:
            for chunk in _stream_one(prov, model, messages, temperature, max_tokens, timeout):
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
