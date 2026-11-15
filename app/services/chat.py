"""内置聊天（BYOK）。

主界面就是它——设计 §11.1：形态对齐现有 AI 客户端的肌肉记忆，
左栏会话列表 + 中间聊天区。三种「皮」（树/图/星图）是二级视图。

提示词缓存：system 提示词每次逐字相同，历史消息按原顺序拼接，
不塞时间戳、不重排、不注入随机 ID——缓存命中与未命中的价差在 50 倍以上（设计 §5）。
"""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

from .. import prompts, store
from ..config import Settings
from ..llm import complete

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

    store.add_message(
        conn,
        session_id,
        "user",
        text,
        parts=parts or None,
    )
    _auto_title(conn, session_id, text or "（图片）")

    messages: list[dict] = [{"role": "system", "content": prompts.load("chat_system")}]
    messages.extend(_history_for_llm(conn, session_id))
    if parts:
        # 当前这一轮带图；历史里的图不再重复上传（省 token）
        content: Any = [{"type": "text", "text": text}] + parts
        messages[-1] = {"role": "user", "content": content}

    # 有图就走能看图的模型：文本和图片对它是等价的输入，不需要先转写
    task = "vision" if parts else "chat"
    result = complete(
        task,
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
    return {"message": assistant, "model": result.model, "latency_ms": result.latency_ms}
