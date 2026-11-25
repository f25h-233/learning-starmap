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
from . import indexer, tutor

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


def build_messages(
    conn,
    settings: Settings,
    session_id: int,
    text: str,
    *,
    state_block: str = "",
    image_parts: list[dict] | None = None,
) -> list[dict]:
    """拼这一轮的 messages。

    GC27：状态块拼在**最后一条 user 消息正文的最前面**，不进 system。
    system 必须逐字稳定（GC5：缓存命中与未命中的价差 50 倍以上）。

    引导关掉时状态块一律不注入：关掉引导就该**整条链路退回旧行为**，
    留着状态块等于半开——模型会看到相位却没有人设解释它。
    """
    enabled = tutor.get_enabled(conn)
    system_prompt = prompts.load("chat_system" if enabled else "chat_system_min")
    if not enabled:
        state_block = ""

    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    messages.extend(_history_for_llm(conn, session_id))
    # ⚠️ 本轮 user 消息在调用本函数**之前**就已落库 → `_history_for_llm` 会把它当成
    #    历史的最后一条带上来。弹掉且**只弹这一条**，再用带状态块的正文补回去。
    #    必须用 `if` 不用 `while`：`while` 会一路弹掉前几轮的 user 消息
    #    （连说两句同一个问题时，真实历史就被静默吃掉了）。这是本函数最容易错的地方。
    if messages and messages[-1]["role"] == "user":
        messages.pop()
    body = (state_block + "\n\n" + text).strip() if state_block else text
    if image_parts:
        messages.append({"role": "user", "content": [{"type": "text", "text": body}, *image_parts]})
    else:
        messages.append({"role": "user", "content": body})
    return messages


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

    # 状态块必须在**用户消息落库之前**算好：`note_user_turn` 要把这句话计入
    # 失败 / 认领上一轮的零信息，而 `build_messages` 读到的是已落库的历史。
    cfg, _errors = tutor.load_config(conn)
    state = tutor.fold(conn, session_id) if cfg.enabled else tutor.TutorState()
    if cfg.enabled:
        state = tutor.note_user_turn(state, text, has_images=bool(parts))
        state_block = tutor.render_state(state, cfg)
    else:
        state_block = ""

    user_message = store.add_message(
        conn,
        session_id,
        "user",
        text,
        parts=parts or None,
    )
    indexer.index_message(conn, settings, user_message)
    _auto_title(conn, session_id, text or "（图片）")

    messages = build_messages(
        conn, settings, session_id, text, state_block=state_block, image_parts=parts or None
    )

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

    # 落库的是**剥过标记**的正文（标记是给状态机的，不给用户看）；
    # 但 `apply_actions` 拿的是**模型原文**——六段 / 四段都在原文里，且
    # `_parse_labeled` 会自己剔掉标记行（R13），不需要我们再剥一次。
    clean, actions = tutor.split_markers(result.text)
    meta: dict[str, Any] = {}
    if cfg.enabled:
        prereq = _prereq_for(conn, session, state)
        new_state, notes = tutor.apply_actions(
            state, actions, text=result.text, user_text=text,
            has_images=bool(parts), seq=int(user_message["id"]), prereq=prereq, cfg=cfg,
        )
        # 水位必须在 dump **之前**推进，并把旧值交给 persist。
        # 反过来的话（brief 原顺序：先 dump 进 meta、再 persist 推进），meta 里存的是
        # 旧水位 → 下一轮 fold 读回来会把握过的事件再写一遍 evidence（实测 3 轮 = 2 行）。
        since = new_state.persisted
        new_state.persisted = len(new_state.events)
        assistant = store.add_message(
            conn, session_id, "assistant", clean or result.text,
            model=result.model, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
            # ⚠️ 键名只能是 `tutor` / `notes`：`store.latest_tutor_meta` 用
            #    `meta_json LIKE '%"tutor"%'` 做**子串匹配**，任何名字里带 tutor 的
            #    其它键（如 tutor_notes）都会让它误命中到没有状态的消息上（R14）。
            meta={"tutor": new_state.dump(), "notes": notes},
        )
        tutor.persist(
            conn, new_state, session_id=session_id,
            message_id=int(assistant["id"]), since=since,
        )
        meta = {"notes": notes, "phase": new_state.phase}
    else:
        assistant = store.add_message(
            conn, session_id, "assistant", result.text,
            model=result.model, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
        )

    indexer.index_message(conn, settings, assistant)
    return {
        "message": assistant,
        "model": result.model,
        "latency_ms": result.latency_ms,
        "tutor": meta,
    }


def _prereq_for(conn, session: dict, state: tutor.TutorState) -> dict | None:
    """T8 接上真实的前置查询；本任务先返回 None（保持装配点存在）。"""
    return None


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
    # 同 `send_turn`：状态块必须在 user 消息落库**之前**算好。
    cfg, _errors = tutor.load_config(conn)
    if cfg.enabled:
        state = tutor.note_user_turn(
            tutor.fold(conn, session_id), text, has_images=bool(llm_parts)
        )
        state_block = tutor.render_state(state, cfg)
    else:
        state = tutor.TutorState()
        state_block = ""

    user_message = store.add_message(conn, session_id, "user", text, parts=stored_parts or None)
    indexer.index_message(conn, settings, user_message)
    _auto_title(conn, session_id, text or "（图片）")
    yield {"type": "user", "message_id": int(user_message["id"])}

    messages = build_messages(
        conn, settings, session_id, text, state_block=state_block, image_parts=llm_parts or None
    )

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
    raw = "".join(content_buf)
    # 流式路径与 `send_turn` 完全同一套：落库剥标记、状态机吃原文。
    # ⚠️ 前端拿到的是**逐字流**（用户已经看见标记了），这里剥的只是落库正文；
    #    要前端也不显示，得在 SSE 层做缓冲，那是 T5/前端的事，不在本任务。
    clean, actions = tutor.split_markers(raw)
    meta: dict[str, Any] = {
        "reasoning": "".join(reasoning_buf) or None,
        "elapsed_ms": elapsed_ms,
    }
    tutor_meta: dict[str, Any] = {}
    new_state: tutor.TutorState | None = None
    if cfg.enabled:
        new_state, notes = tutor.apply_actions(
            state, actions, text=raw, user_text=text,
            has_images=bool(llm_parts), seq=int(user_message["id"]), prereq=None, cfg=cfg,
        )
        # 水位先进位再 dump，旧值交给 persist（与 send_turn 同一理由，见那边的注释）
        since = new_state.persisted
        new_state.persisted = len(new_state.events)
        # 键名只能是 tutor / notes（R14：latest_tutor_meta 是子串匹配）
        meta["tutor"] = new_state.dump()
        meta["notes"] = notes
        tutor_meta = {"notes": notes, "phase": new_state.phase}
    message = store.add_message(
        conn,
        session_id,
        "assistant",
        (clean or raw) if cfg.enabled else raw,
        model=model or None,
        tokens_in=usage.get("prompt_tokens"),
        tokens_out=usage.get("completion_tokens"),
        meta=meta,
    )
    if new_state is not None:
        tutor.persist(
            conn, new_state, session_id=session_id,
            message_id=int(message["id"]), since=since,
        )
    indexer.index_message(conn, settings, message)
    yield {
        "type": "done",
        "message_id": int(message["id"]),
        "model": model,
        "elapsed_ms": elapsed_ms,
        "tutor": tutor_meta,
    }
