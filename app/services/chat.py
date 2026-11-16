"""内置聊天（BYOK）。

主界面就是它——设计 §11.1：形态对齐现有 AI 客户端的肌肉记忆，
左栏会话列表 + 中间聊天区。三种「皮」（树/图/星图）是二级视图。

提示词缓存：system 提示词每次逐字相同，历史消息按原顺序拼接，
不塞时间戳、不重排、不注入随机 ID——缓存命中与未命中的价差在 50 倍以上（设计 §5）。
"""

from __future__ import annotations

import base64
import mimetypes
import time
from pathlib import Path
from typing import Any, Iterator

from .. import prompts, store
from ..config import Settings
from ..llm import complete, stream as llm_stream
from . import indexer

MAX_HISTORY_MESSAGES = 24
MAX_HISTORY_CHARS = 24_000


def _history_for_llm(conn, session_id: int) -> list[dict]:
    messages = store.list_messages(conn, session_id)[-MAX_HISTORY_MESSAGES:]
    out: list[dict] = []
    total = 0
    for message in reversed(messages):
        if message["role"] not in ("user", "assistant"):
            continue
        content = (message.get("content") or "").strip()
        if not content:
            continue
        if total + len(content) > MAX_HISTORY_CHARS:
            break
        out.append({"role": message["role"], "content": content})
        total += len(content)
    out.reverse()
    return out


def _image_part(path: str) -> dict | None:
    file = Path(path)
    if not file.is_file():
        return None
    mime = mimetypes.guess_type(file.name)[0] or "image/png"
    data = base64.b64encode(file.read_bytes()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def _auto_title(conn, session_id: int, text: str) -> None:
    session = store.get_session(conn, session_id)
    if session is None or session.get("title") not in (None, "", "新会话"):
        return
    title = text.strip().replace("\n", " ")[:24]
    if title:
        conn.execute("UPDATE session SET title = ? WHERE id = ?", (title, session_id))
        conn.commit()


def send_turn(
    conn,
    settings: Settings,
    session_id: int,
    text: str,
    *,
    image_paths: list[str] | None = None,
    temperature: float | None = None,
) -> dict:
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")

    parts: list[dict] = []
    if image_paths:
        # 只允许读 data/images 下的文件，防止把任意路径塞进来
        root = settings.images_dir.resolve()
        for path in image_paths:
            resolved = Path(path).resolve()
            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise ValueError(f"图片不在 data/images 下：{path}") from exc
            part = _image_part(str(resolved))
            if part:
                parts.append(part)

    user_message = store.add_message(
        conn,
        session_id,
        "user",
        text,
        parts=parts or None,
    )
    indexer.index_message(conn, settings, user_message)
    _auto_title(conn, session_id, text or "（图片）")

    messages: list[dict] = [{"role": "system", "content": prompts.load("chat_system")}]
    messages.extend(_history_for_llm(conn, session_id))
    if parts:
        # 当前这一轮带图；历史里的图不再重复上传（省 token）
        content: Any = [{"type": "text", "text": text}] + parts
        messages[-1] = {"role": "user", "content": content}

    # 文本和图片对模型是等价的输入，同一条消息、同一个模型，不另开「视觉」通道
    result = complete(
        "chat",
        messages,
        settings,
        temperature=0.6 if temperature is None else temperature,
        max_tokens=4000,
        conn=conn,
        session_id=session_id,
    )

    assistant = store.add_message(
        conn,
        session_id,
        "assistant",
        result.text,
        model=result.model,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
    )
    indexer.index_message(conn, settings, assistant)
    return {"message": assistant, "model": result.model, "latency_ms": result.latency_ms}


def _image_parts(paths: list[str], settings: Settings) -> tuple[list[dict], list[dict]]:
    """一张图两套 parts：给模型看的是 data URL，存进消息里的是 /media/xxx 路径。"""
    root = settings.images_dir.resolve()
    llm_parts: list[dict] = []
    stored_parts: list[dict] = []
    for raw in paths:
        resolved = Path(raw).resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"图片不在 data/images 下：{raw}") from exc
        part = _image_part(str(resolved))
        if part:
            llm_parts.append(part)
            stored_parts.append({"type": "image", "path": f"/media/{resolved.name}"})
    return llm_parts, stored_parts


def stream_turn(
    conn,
    settings: Settings,
    session_id: int,
    text: str,
    *,
    image_paths: list[str] | None = None,
    temperature: float | None = None,
) -> Iterator[dict]:
    """流式一轮：边收边吐。最后一个事件是 done，里面带落库后的 message_id。"""
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")

    llm_parts, stored_parts = _image_parts(image_paths or [], settings)
    user_message = store.add_message(conn, session_id, "user", text, parts=stored_parts or None)
    indexer.index_message(conn, settings, user_message)
    _auto_title(conn, session_id, text or "（图片）")
    yield {"type": "user", "message_id": int(user_message["id"])}

    messages: list[dict] = [{"role": "system", "content": prompts.load("chat_system")}]
    messages.extend(_history_for_llm(conn, session_id))
    if llm_parts:
        messages[-1] = {"role": "user", "content": [{"type": "text", "text": text}] + llm_parts}

    started = time.time()
    content_buf: list[str] = []
    reasoning_buf: list[str] = []
    model = ""
    usage: dict[str, Any] = {}

    for chunk in llm_stream(
        "chat",
        messages,
        settings,
        temperature=0.6 if temperature is None else temperature,
        max_tokens=4000,
    ):
        if chunk.get("model"):
            model = chunk["model"]
        if chunk.get("usage"):
            usage = chunk["usage"]
        if chunk.get("reasoning"):
            reasoning_buf.append(chunk["reasoning"])
            yield {"type": "reasoning", "delta": chunk["reasoning"]}
        if chunk.get("content"):
            content_buf.append(chunk["content"])
            yield {"type": "content", "delta": chunk["content"]}

    elapsed_ms = int((time.time() - started) * 1000)
    answer = "".join(content_buf)
    meta = {
        "reasoning": "".join(reasoning_buf) or None,
        "elapsed_ms": elapsed_ms,
    }
    message = store.add_message(
        conn,
        session_id,
        "assistant",
        answer,
        model=model or None,
        tokens_in=usage.get("prompt_tokens"),
        tokens_out=usage.get("completion_tokens"),
        meta=meta,
    )
    indexer.index_message(conn, settings, message)
    yield {
        "type": "done",
        "message_id": int(message["id"]),
        "model": model,
        "elapsed_ms": elapsed_ms,
    }
