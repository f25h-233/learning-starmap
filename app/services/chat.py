"""内置聊天（BYOK）。

主界面就是它——设计 §11.1：形态对齐现有 AI 客户端的肌肉记忆，
左栏会话列表 + 中间聊天区。三种「皮」（树/图/星图）是二级视图。

提示词缓存：system 提示词每次逐字相同，历史消息按原顺序拼接，
不塞时间戳、不重排、不注入随机 ID——缓存命中与未命中的价差在 50 倍以上（设计 §5）。
"""

from __future__ import annotations

import base64
import json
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
        # 顺序要紧：先落 assistant 消息（evidence 行要它的 id）→ 再写 evidence
        # （`persist` 内部「先写行、再推进水位」）→ 最后把**已推进**的状态写进 meta。
        # 反过来（先 dump 进 meta、再 persist）meta 里存的是旧水位，下一轮 fold 读回来
        # 会把握过的事件再写一遍 evidence（实测 3 轮 = 2 行）。
        # 也不许「先推进水位再写 evidence」：persist 抛错时那批事件会被永久标记成
        # 已写，证据就静默丢了。所以 meta 必须是 persist 之后才更新。
        assistant = store.add_message(
            conn, session_id, "assistant", clean or result.text,
            model=result.model, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
        )
        tutor.persist(conn, new_state, session_id=session_id, message_id=int(assistant["id"]))
        # ⚠️ 键名只能是 `tutor` / `notes`：`store.latest_tutor_meta` 用
        #    `meta_json LIKE '%"tutor"%'` 做**子串匹配**，任何名字里带 tutor 的
        #    其它键（如 tutor_notes）都会让它误命中到没有状态的消息上（R14）。
        _write_meta(conn, int(assistant["id"]), {"tutor": new_state.dump(), "notes": notes})
        assistant = store.one(conn, "SELECT * FROM message WHERE id = ?", (int(assistant["id"]),))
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


def _write_meta(conn, message_id: int, extra: dict) -> None:
    """把 `extra` 并进这条消息已有的 meta_json（不覆盖已有的 reasoning 等键）。

    为什么不直接 `add_message(..., meta=...)`：状态里的水位必须**在 evidence 写成功之后**
    才落进 meta，而 evidence 行又需要这条 assistant 消息的 id。所以只能分两步：
    先落消息、再写证据、最后回填 meta。
    """
    row = store.one(conn, "SELECT meta_json FROM message WHERE id = ?", (message_id,))
    try:
        meta = json.loads((row or {}).get("meta_json") or "{}")
    except Exception:
        meta = {}
    meta.update(extra)
    with conn:
        conn.execute(
            "UPDATE message SET meta_json = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), message_id),
        )


def _prereq_for(conn, session: dict, state: tutor.TutorState) -> dict | None:
    """只有在 DIAGNOSE（还没开步）时查前置；开步之后不再改目标。

    ⚠️ 已知限制（M1.6 不做，见 task-8-report §6 与 spec §6.7.6）：`session` 表
    里**没有目标节点字段**（M1.6 不新增列，那会牵动 0009 之外的 schema 决定）。
    学生没指定目标节点时，锚点只能取「本学科最近一张 primary 卡挂的节点」——
    所以他刚说完「我要学第一换元法」而最近那张卡挂在「直接积分法」上时，
    会拿错锚点。真正精确的实现要等 M2 闸门有 `problem` 表数据（题目自带 node）。
    """
    if state.phase not in ("INIT", "DIAGNOSE"):
        return None
    subject_id = session.get("subject_id")
    if subject_id is None:
        return None
    node = store.one(
        conn,
        "SELECT n.id FROM card_node cn JOIN node n ON n.id = cn.node_id "
        "WHERE cn.role = 'primary' AND n.subject_id = ? "
        "ORDER BY cn.created_at DESC LIMIT 1",
        (int(subject_id),),
    )
    # 学生没指定目标节点时，用最近一张卡挂的节点当锚点；连锚点都没有就 None
    anchor = int(node["id"]) if node else None
    return tutor.prereq_gap(conn, int(subject_id), anchor)


def user_escape(
    conn,
    settings: Settings,
    session_id: int,
    action: str,
    *,
    reason: str = "",
    goal: str = "",
) -> dict:
    """用户点「跳过 / 暂停 / 换目标」。**不调模型**，服务端直接驱动状态机。

    落库方式与 `send_turn` 一致：状态塞进一条 assistant 消息的 `meta.tutor`，
    下一轮 `tutor.fold()` 读到它。`content` 是一句如实说明——它是系统写的，
    不带模型署名，免得看起来像老师说的话。

    ⚠️ 顺序与 `send_turn` 一样是三步，**不能合成一步**（T4 的 concern C1）：
    先落消息（evidence 行要它的 id）→ `persist`（内部先写成功、再推进水位）
    → 最后把**已推进**的状态写回 meta。brief 的示例把 `tutor` 直接塞进
    `add_message(meta=...)`，等于「先 dump 再 persist」——meta 里存的是旧水位，
    下一次任何出口/回合都会把握过的 skip 再写一遍（实测 2 行证据）。
    """
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")

    cfg, _errors = tutor.load_config(conn)
    if not cfg.enabled:
        raise ValueError("引导模式没开。")
    state = tutor.fold(conn, session_id)
    seq = int(store.scalar(conn, "SELECT COALESCE(MAX(id), 0) FROM message", (), 0))
    new_state, note = tutor.user_escape(
        state, action, reason=reason, goal=goal, seq=seq + 1, cfg=cfg,
    )
    # 键名只能是 `tutor` / `notes`：`latest_tutor_meta` 是子串匹配（R14）。
    message = store.add_message(
        conn, session_id, "assistant", f"（{note}）",
        meta={"notes": [note], "system_note": True},
    )
    tutor.persist(conn, new_state, session_id=session_id, message_id=int(message["id"]))
    _write_meta(conn, int(message["id"]), {"tutor": new_state.dump(), "notes": [note]})
    # 与 `send_turn` / `stream_turn` 一致：落库的消息都要进增量索引，
    # 否则第三个入口写的消息在检索里查不到（审查 I3）。
    indexer.index_message(conn, settings, message)
    return {"ok": True, "note": note, "phase": new_state.phase,
            "message_id": int(message["id"]), "goal": new_state.goal}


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
        # T4 报告 §5-9 把这一处交接给 T8：前端只走 `/stream`（`static/app.js:462`），
        # 这里不接的话前置分支在产品路径上是死代码——`send_turn` 只有测试在用。
        prereq = _prereq_for(conn, session, state)
        new_state, notes = tutor.apply_actions(
            state, actions, text=raw, user_text=text,
            has_images=bool(llm_parts), seq=int(user_message["id"]), prereq=prereq, cfg=cfg,
        )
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
        # 先写 evidence、promote 水位，再回填 meta（理由同 send_turn）
        tutor.persist(conn, new_state, session_id=session_id, message_id=int(message["id"]))
        # 键名只能是 tutor / notes（R14：latest_tutor_meta 是子串匹配）
        _write_meta(conn, int(message["id"]), {"tutor": new_state.dump(), "notes": notes})
        message = store.one(conn, "SELECT * FROM message WHERE id = ?", (int(message["id"]),))
    indexer.index_message(conn, settings, message)
    yield {
        "type": "done",
        "message_id": int(message["id"]),
        "model": model,
        "elapsed_ms": elapsed_ms,
        "tutor": tutor_meta,
    }
