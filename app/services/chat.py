"""内置聊天（BYOK）。

主界面就是它——设计 §11.1：形态对齐现有 AI 客户端的肌肉记忆，
左栏会话列表 + 中间聊天区。三种「皮」（树/图/星图）是二级视图。

提示词缓存：system 提示词每次逐字相同，历史消息按原顺序拼接，
不塞时间戳、不重排、不注入随机 ID——缓存命中与未命中的价差在 50 倍以上（设计 §5）。

历史里的图片：**跟着原消息一起重发**，位置不动。
不这么做的话，模型只有「当轮」看得见图，下一轮就只剩一句「这个怎么做」——
实测后果是它先说了一整套嵌套循环的步骤，下一轮却说「你没贴题目，我手里没有原图」。
而挂回原位（而不是只挂最新一张）是为了 prefix 逐字不变：改一处，缓存价位差 50 倍。
"""

from __future__ import annotations

import base64
import io
import json
import mimetypes
import time
from pathlib import Path
from typing import Any, Iterator

from .. import prompts, store
from ..config import Settings
from ..llm import complete, is_truncated, stream as llm_stream
from . import chatmode, gate as gate_svc
from . import indexer, tutor

MAX_HISTORY_MESSAGES = 24
MAX_HISTORY_CHARS = 24_000
# 图片回放的预算。本机截图实测 2048x1536（3.15 MP），按约 750 token/百万像素估
# 单张约 2.4k token——这只是**估算**，各家的图像计费口径并不公开且不一致。
# 直接把历史全量重发，翻了几页截图的会话每轮就多付一万多 token；所以两道闸：
#   ① 一轮最多带几张；② 整个历史最多带几张（从最近往前数）。
# 只限张数、不按种子哈希抽样：同一份历史必须算出同一组图，否则 prefix 每轮都变（GC5）。
MAX_IMAGES_PER_MESSAGE = 4
MAX_HISTORY_IMAGES = 6

# 发图前统一缩到这个长边（像素）。同一份实测样本（d5f81812…jpg）：
# 2048x1536 / 1122 KB → 1280x960 / 318 KB，约 0.92 MP。
# 文字仍然清楚：把题目区裁出来放大 1.5 倍逐字核对过，
# `以上语句的执行结果` 这一行在缩后版本里完全可辨（对照图在 .cache/imgcheck/）。
# **当轮与历史走同一个变换**——同一张图两轮字节不同，prefix 就对不上，缓存白费。
IMAGE_MAX_EDGE = 1280
IMAGE_QUALITY = 85


def _encode_image(data: bytes, mime: str) -> dict:
    """图片字节 → 模型能吃的 data URL part。缩放 + 重编码都在这里，**唯一入口**。

    当轮新发的图和历史回放的图必须走同一函数、同一参数：Pillow 的缩放与 JPEG
    编码是确定性的，同一份字节输入永远得到同一个 data URL，prefix 才能逐字不变。

    压不动（没有 Pillow、格式不认、坏图）就原字节发出去：少省一点 token，
    好过这一轮报错。记住这里是「尽力」而不是「必须」。
    """
    try:
        from PIL import Image  # noqa: PLC0415  Pillow 是可选加速路径

        with Image.open(io.BytesIO(data)) as image:
            image.load()
            if max(image.size) > IMAGE_MAX_EDGE:
                image.thumbnail((IMAGE_MAX_EDGE, IMAGE_MAX_EDGE))
            buf = io.BytesIO()
            image.convert("RGB").save(buf, format="JPEG", quality=IMAGE_QUALITY)
        data = buf.getvalue()
        mime = "image/jpeg"
    except Exception:
        pass
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}


def _stored_image_paths(message: dict) -> list[str]:
    """从一条消息里取出存的图片引用（原顺序）。

    现在只存 `/media/<name>`；`image_url` 是早期版本存 base64 的遗留格式，
    也一并认（见 `main.py:_enrich` 的同一段兼容逻辑）。
    """
    raw = message.get("parts_json")
    if not raw:
        return []
    try:
        parts = json.loads(raw)
    except Exception:
        return []
    if not isinstance(parts, list):
        return []
    out: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "image" and part.get("path"):
            out.append(str(part["path"]))
        elif part.get("type") == "image_url":
            url = (part.get("image_url") or {}).get("url")
            if url:
                out.append(str(url))
    return out


def _history_image_part(source: str, settings: Settings) -> dict | None:
    """历史里的一条图片引用 → `_encode_image` 的 part。

    读不到（文件被删、路径越界、不是图片）返回 None：**只丢这一张**。
    回放历史是「补材料」，不是这一轮的必要输入——一张坏图不能把整轮打成 500。
    """
    if source.startswith("data:"):
        # 早期版本已经把 base64 存进库里了，原样发（无法再压，只能认）
        return {"type": "image_url", "image_url": {"url": source}}
    name = source[len("/media/"):] if source.startswith("/media/") else source
    if not name or Path(name).name != name:
        return None
    path = settings.images_dir / name
    try:
        path.resolve().relative_to(settings.images_dir.resolve())
        data = path.read_bytes()
    except Exception:
        return None
    return _encode_image(data, mimetypes.guess_type(path.name)[0] or "image/png")


def _history_for_llm(conn, session_id: int, settings: Settings) -> list[dict]:
    """重建给模型的历史。**图片跟着原消息回放**，位置不动（保 prefix、保缓存）。

    两道预算同时算：字符数与图片张数。图片从最近往前分配（越近越可能还在讲），
    同一条消息内保留前几张（那批图是一起发的，没有先后）。

    最后一条按契约是本轮 user 消息（调用方随后会把它弹掉换成带状态块的版本）。
    但它的图**照样编码**、照样从这里带出去：`build_messages` 弹掉最后一条时，
    会把这批图原封不动接回去，那样两轮之间的 prefix 才逐字不变。
    """
    messages = store.list_messages(conn, session_id)[-MAX_HISTORY_MESSAGES:]
    out: list[dict] = []
    total = 0
    images_left = MAX_HISTORY_IMAGES
    for message in reversed(messages):
        if message["role"] not in ("user", "assistant"):
            continue
        content = (message.get("content") or "").strip()
        sources = _stored_image_paths(message)[:MAX_IMAGES_PER_MESSAGE]
        if not content and not sources:
            continue
        if total + len(content) > MAX_HISTORY_CHARS:
            break
        image_parts: list[dict] = []
        for source in sources:
            if images_left <= 0:
                break
            part = _history_image_part(source, settings)
            if part:
                image_parts.append(part)
                images_left -= 1
        if not content and not image_parts:
            continue  # 只发图的那轮、图又全都读不回来 → 没有可发的内容
        if image_parts:
            # 有图没字的情况下也给一个 text part：模型得知道「这一轮用户只发了图」，
            # 否则一个只有图片的 content 数组在它眼里没有可回应的文字锚点。
            text = content or "（这一轮只发了图，没有文字）"
            out.append({"role": message["role"],
                        "content": [{"type": "text", "text": text}, *image_parts]})
        else:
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
    mode: str | None = None,
    prev_mode: str | None = None,
    state_block: str = "",
    image_parts: list[dict] | None = None,
) -> list[dict]:
    """拼这一轮的 messages。

    GC27：状态块拼在**最后一条 user 消息正文的最前面**，不进 system。
    system 必须逐字稳定（GC5：缓存命中与未命中的价差 50 倍以上）。

    **三档人设各自独立**（2026-12-04 定答疑/专家，2026-12-13 加教学）：
    答疑 → `chat_qa.md`，教学 → `chat_teach.md`，专家 → `chat_system.md`，
    不抽公共片段。答疑与教学共用同一条实现路径，差别只在提示词。

    答疑轮一律不注入状态块：那一档没有相位，模型看到相位却没有人设解释它，
    正是「半开」的毛病（旧 `enabled=False` 分支同一条理由）。
    """
    mode = chatmode.resolve(conn, mode)
    system_prompt = prompts.load(chatmode.PROMPT.get(mode, "chat_system"))
    if mode != chatmode.MODE_TUTOR:
        state_block = ""

    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    messages.extend(_history_for_llm(conn, session_id, settings))
    # ⚠️ 本轮 user 消息在调用本函数**之前**就已落库 → `_history_for_llm` 会把它当成
    #    历史的最后一条带上来。弹掉且**只弹这一条**，再用带状态块的正文补回去。
    #    必须用 `if` 不用 `while`：`while` 会一路弹掉前几轮的 user 消息
    #    （连说两句同一个问题时，真实历史就被静默吃掉了）。这是本函数最容易错的地方。
    #
    #    本轮**已经编码好的图**要顺手接过来：不接的话，这一轮要么重读一遍磁盘
    #    （多一次编解码），要么与历史里的那次不一致（prefix 变形、缓存失效）。
    current_images: list[dict] = []
    if messages and messages[-1]["role"] == "user":
        popped = messages.pop()
        if isinstance(popped.get("content"), list):
            current_images = [p for p in popped["content"][1:] if p.get("type") == "image_url"]
    # 档位横幅（GC27：拼进 user 正文，绝不进 system）。顺序固定为
    # **状态块 → 横幅 → 用户正文**：既有的四条断言以「【当前板块】」开头
    # （m16_04 ⑤/⑪/⑪b、m16_12 ⑦），横幅放后面它们全部保持绿。
    banner = chatmode.banner(mode)
    if prev_mode and prev_mode != mode:
        row = store.latest_tutor_meta(conn, session_id) or {}
        note = chatmode.switch_note(prev_mode, mode, **chatmode.plan_position_meta(row.get("tutor")))
        if note:
            banner = banner + "\n" + note
    head = "\n\n".join(part for part in (state_block, banner) if part)
    body = (head + "\n\n" + text).strip() if head else text
    if image_parts:
        # 调用方明确传了图（走非流式的 send_turn、或历史里读不到）→ 以它为准
        current_images = list(image_parts)
    if current_images:
        messages.append({"role": "user", "content": [{"type": "text", "text": body}, *current_images]})
    else:
        messages.append({"role": "user", "content": body})
    return messages


def _image_part(path: str) -> dict | None:
    file = Path(path)
    if not file.is_file():
        return None
    mime = mimetypes.guess_type(file.name)[0] or "image/png"
    return _encode_image(file.read_bytes(), mime)


def _auto_title(conn, session_id: int, text: str) -> None:
    session = store.get_session(conn, session_id)
    if session is None or session.get("title") not in (None, "", "新会话"):
        return
    title = text.strip().replace("\n", " ")[:24]
    if title:
        conn.execute("UPDATE session SET title = ? WHERE id = ?", (title, session_id))
        conn.commit()


def _gate_enabled(conn) -> bool:
    """闸门开关。与 tutor 的引导开关**互相独立** —— 闸门是「这个问题我们有
    卡」，和「要不要一步步引导」是两件事。"""
    return (store.get_config(conn, "gate_enabled", "1") or "1").strip() not in ("0", "false", "off")


def send_turn(
    conn,
    settings: Settings,
    session_id: int,
    text: str,
    *,
    mode: str | None = None,
    image_paths: list[str] | None = None,
    temperature: float | None = None,
) -> dict:
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")

    mode = chatmode.resolve(conn, mode)
    prev_mode = store.latest_user_mode(conn, session_id)

    #   ⚠️ 落库的必须是 `/media/<name>` 路径，不是 base64。
    #   旧实现这里存的是 data URL，与 `stream_turn`（走 `_image_parts` 存路径）
    #   不一致：同一个会话两个入口写进去的东西形状不同，后果有三——
    #     ① 库里躺 base64：一张 2048x1536 的截图（1,149,385 字节）原样编码成
    #        data URL 是 1,532,539 字节（约 1.5MB）；存路径的形状只有 74 字节
    #        （`[{"type":"image","path":"/media/<32位hex>.jpg"}]`），差 2 万倍；
    #     ② 历史回放读到 data URL 就**没法再压**，只能原样发；
    #     ③ `/turn` 与 `/stream` 的图在 token 成本上差好几倍。
    #   注：真实库里目前 39 条全是路径形状（旧实现没在这台机器上被 `/turn` 写过），
    #   所以这个 bug 是**潜在**的，不是存量数据污染。
    llm_parts, stored_parts = _image_parts(image_paths or [], settings)

    # ── 闸门（M2）──────────────────────────────────────────────────────
    # 与 `stream_turn` 同一顺序：`decide()` 必须在 `tutor.note_user_turn()`
    # **之前**（它就在下面几行），命中时状态机一个字段都不改。
    #
    # **答疑/教学档整条绕过**（2026-12-04 加答疑，2026-12-13 加教学）：用户
    # 要「直接答」还被拦一句「先想想」，正是这两档要治的病。但**仍然写一行
    # gate_log**（reason 由 chatmode.BYPASS_REASON 决定），否则校准脚本会把
    # 它们误算成「闸门没跑」（GC41 的同一条理由）。
    gate_decision = None
    bypass = chatmode.bypass_reason(mode)
    if bypass:
        # 答疑与教学整条绕过闸门；reason 由 chatmode.BYPASS_REASON 单点定义。
        gate_decision = gate_svc.bypass(conn, bypass)
    elif _gate_enabled(conn):
        gate_decision = gate_svc.decide(
            conn, session_id, text, has_images=bool(llm_parts)
        )

    if gate_decision is not None and gate_decision.matched:
        user_message = store.add_message(
            conn, session_id, "user", text, parts=stored_parts or None,
            meta=chatmode.mark_mode(None, mode),
        )
        indexer.index_message(conn, settings, user_message)
        _auto_title(conn, session_id, text or "（图片）")
        log_id = gate_svc.record(
            conn, gate_decision,
            session_id=session_id, message_id=int(user_message["id"]),
        )
        rendered = gate_svc.render(gate_decision)
        assistant = store.add_message(
            conn, session_id, "assistant", rendered["text"],
            model=None,          # GC40：没调模型，写 model 会渲染成「gate · 0s」
            meta={"gate": {
                "log_id": log_id,
                "node_id": gate_decision.node_id,
                "node_title": gate_decision.node_title,
                "card_id": int(gate_decision.cards[0]["id"]) if gate_decision.cards else None,
                "score": gate_decision.score,
                "strictness": gate_decision.strictness,
            }},
        )
        return {
            "message": assistant,
            "model": None,
            "latency_ms": 0,
            "tutor": {},
            "gate": True,
            "log_id": log_id,
            "node_title": gate_decision.node_title,
            "hint": rendered["hint"],
            "signal": rendered["signal"],
            "signal_label": rendered["signal_label"],
            "card_id": int(gate_decision.cards[0]["id"]) if gate_decision.cards else None,
        }

    # 状态块必须在**用户消息落库之前**算好：`note_user_turn` 要把这句话计入
    # 失败 / 认领上一轮的零信息，而 `build_messages` 读到的是已落库的历史。
    cfg, _errors = tutor.load_config(conn)
    is_tutor = mode == chatmode.MODE_TUTOR
    state = tutor.fold(conn, session_id) if is_tutor else tutor.TutorState()
    if is_tutor:
        state = tutor.note_user_turn(state, text, has_images=bool(llm_parts))
        state_block = tutor.render_state(state, cfg)
    else:
        state_block = ""

    user_message = store.add_message(
        conn,
        session_id,
        "user",
        text,
        parts=stored_parts or None,
        meta=chatmode.mark_mode(None, mode),
    )
    indexer.index_message(conn, settings, user_message)
    _auto_title(conn, session_id, text or "（图片）")
    # GC41：放行也写一行 gate_log（与 `stream_turn` 一致）。
    if gate_decision is not None:
        gate_svc.record(
            conn, gate_decision, session_id=session_id,
            message_id=int(user_message["id"]),
        )

    messages = build_messages(
        conn, settings, session_id, text, mode=mode, prev_mode=prev_mode,
        state_block=state_block, image_parts=llm_parts or None,
    )

    # 文本和图片对模型是等价的输入，同一条消息、同一个模型，不另开「视觉」通道。
    # 预算不写死在这里：`[llm].chat`（默认 16000）——4000 会让思考把正文挤掉。
    result = complete(
        "chat",
        messages,
        settings,
        temperature=0.6 if temperature is None else temperature,
        conn=conn,
        session_id=session_id,
    )

    # 落库的是**剥过标记**的正文（标记是给状态机的，不给用户看）；
    # 但 `apply_actions` 拿的是**模型原文**——六段 / 四段都在原文里，且
    # `_parse_labeled` 会自己剔掉标记行（R13），不需要我们再剥一次。
    clean, actions = tutor.split_markers(result.text)
    # 截断要跟着消息一起落库：刷新页面之后还得能看见「这句是断的」。
    cut_meta = truncation_meta(result)
    meta: dict[str, Any] = dict(cut_meta)
    if is_tutor:
        prereq = _prereq_for(conn, session, state)
        new_state, notes = tutor.apply_actions(
            state, actions, text=result.text, user_text=text,
            has_images=bool(llm_parts), seq=int(user_message["id"]), prereq=prereq, cfg=cfg,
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
        _write_meta(
            conn, int(assistant["id"]),
            {"tutor": new_state.dump(), "notes": notes, **cut_meta},
        )
        assistant = store.one(conn, "SELECT * FROM message WHERE id = ?", (int(assistant["id"]),))
        meta = {"notes": notes, "phase": new_state.phase, **cut_meta}
    else:
        assistant = store.add_message(
            conn, session_id, "assistant", result.text,
            model=result.model, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
            meta=cut_meta or None,
        )

    indexer.index_message(conn, settings, assistant)
    return {
        "message": assistant,
        "model": result.model,
        "latency_ms": result.latency_ms,
        "tutor": meta,
        "truncated": result.truncated,
    }


def truncation_meta(result) -> dict[str, Any]:
    """把「这一轮被截断」写进消息 meta（没截断就是空 dict）。

    落库而不是只在前端临时提示：刷新页面、换设备打开都得还看得见。
    键名用 `truncated` / `max_tokens`，与 `_enrich` 读取的一一对应。
    """
    if not getattr(result, "truncated", False):
        return {}
    return {
        "truncated": True,
        "max_tokens": int(getattr(result, "max_tokens", 0) or 0),
        "finish_reason": getattr(result, "finish_reason", None),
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
    mode: str | None = None,
    image_paths: list[str] | None = None,
    temperature: float | None = None,
) -> Iterator[dict]:
    """流式一轮：边收边吐。最后一个事件是 done，里面带落库后的 message_id。"""
    session = store.get_session(conn, session_id)
    if session is None:
        raise ValueError(f"会话不存在：{session_id}")

    mode = chatmode.resolve(conn, mode)
    prev_mode = store.latest_user_mode(conn, session_id)

    llm_parts, stored_parts = _image_parts(image_paths or [], settings)

    # ── 闸门（M2）──────────────────────────────────────────────────────
    # **必须在下方 `tutor.note_user_turn()` 之前判。** 命中时整轮结束，状态机
    # 一个字段都不改；否则用户问「罗尔定理是啥来着」会被 `is_no_info` 记成
    # 一次零信息失败——那是不对的，他明明提出了一个具体问题。
    #
    # `decide()` 只读、`record()` 才写：前者要赶在落库之前，后者要等 user
    # 消息拿到 id。这两个动作分家就是为了同时满足两条时间线。
    gate_decision = None
    bypass = chatmode.bypass_reason(mode)
    if bypass:
        # 答疑与教学整条绕过闸门；reason 由 chatmode.BYPASS_REASON 单点定义。
        gate_decision = gate_svc.bypass(conn, bypass)
    elif _gate_enabled(conn):
        gate_decision = gate_svc.decide(
            conn, session_id, text, has_images=bool(llm_parts)
        )

    if gate_decision is not None and gate_decision.matched:
        user_message = store.add_message(
            conn, session_id, "user", text, parts=stored_parts or None,
            meta=chatmode.mark_mode(None, mode),
        )
        indexer.index_message(conn, settings, user_message)
        _auto_title(conn, session_id, text or "（图片）")
        yield {"type": "user", "message_id": int(user_message["id"])}

        log_id = gate_svc.record(
            conn, gate_decision,
            session_id=session_id, message_id=int(user_message["id"]),
        )
        rendered = gate_svc.render(gate_decision)
        assistant = store.add_message(
            conn, session_id, "assistant", rendered["text"],
            model=None,          # GC40：没调模型，写 model 会渲染成「gate · 0s」
            meta={"gate": {
                "log_id": log_id,
                "node_id": gate_decision.node_id,
                "node_title": gate_decision.node_title,
                "card_id": int(gate_decision.cards[0]["id"]) if gate_decision.cards else None,
                "score": gate_decision.score,
                "strictness": gate_decision.strictness,
            }},
        )
        # GC40：闸门消息**不进索引** —— 它是模板文案，没有检索价值，
        # 索引它只会让搜「罗尔定理」时冒出一堆「你问的是罗尔定理这块」。
        yield {
            "type": "gate",
            "log_id": log_id,
            "node_title": gate_decision.node_title,
            "hint": rendered["hint"],
            "signal": rendered["signal"],
            "signal_label": rendered["signal_label"],
            "card_id": int(gate_decision.cards[0]["id"]) if gate_decision.cards else None,
        }
        yield {
            "type": "done",
            "message_id": int(assistant["id"]),
            "model": None,
            "elapsed_ms": 0,
            "tutor": {},
            "gate": True,
        }
        return

    # 同 `send_turn`：状态块必须在 user 消息落库**之前**算好。
    cfg, _errors = tutor.load_config(conn)
    is_tutor = mode == chatmode.MODE_TUTOR
    if is_tutor:
        state = tutor.note_user_turn(
            tutor.fold(conn, session_id), text, has_images=bool(llm_parts)
        )
        state_block = tutor.render_state(state, cfg)
    else:
        state = tutor.TutorState()
        state_block = ""

    user_message = store.add_message(
        conn, session_id, "user", text, parts=stored_parts or None,
        meta=chatmode.mark_mode(None, mode),
    )
    indexer.index_message(conn, settings, user_message)
    _auto_title(conn, session_id, text or "（图片）")
    # GC41：放行也写一行 gate_log —— 只记拦截会让校准脚本把「放行」误算成
    # 「没跑」，也会让 observe.gate_uses 退化成「拦了几次」。
    if gate_decision is not None:
        gate_svc.record(
            conn, gate_decision, session_id=session_id,
            message_id=int(user_message["id"]),
        )
    yield {"type": "user", "message_id": int(user_message["id"])}

    messages = build_messages(
        conn, settings, session_id, text, mode=mode, prev_mode=prev_mode,
        state_block=state_block, image_parts=llm_parts or None,
    )

    started = time.time()
    content_buf: list[str] = []
    reasoning_buf: list[str] = []
    model = ""
    usage: dict[str, Any] = {}
    finish_reason: str | None = None

    # 预算由配置决定（`[llm].chat`，默认 16000）。写死 4000 时，思考会把正文挤没。
    budget = settings.token_budget("chat")
    for chunk in llm_stream(
        "chat",
        messages,
        settings,
        temperature=0.6 if temperature is None else temperature,
        conn=conn,
        session_id=session_id,
    ):
        if "finish_reason" in chunk and not (
            chunk.get("content") or chunk.get("reasoning")
        ):
            # 收尾块，没有内容。**不能**当成 delta 往下发。
            # ⚠️ 必须先判「这帧真的没内容」再 continue：有的上游会把
            #    finish_reason 和最后一段正文塞进同一个 delta，无条件跳过
            #    会把最后一段字吃掉（那就成了新的「截断」）。
            finish_reason = chunk.get("finish_reason")
            continue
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
    cut = is_truncated(finish_reason, int(usage.get("completion_tokens") or 0), budget)
    cut_meta: dict[str, Any] = (
        {"truncated": True, "max_tokens": budget, "finish_reason": finish_reason} if cut else {}
    )
    if cut:
        print(
            f"[chat] 回复被截断：finish_reason={finish_reason!r} "
            f"tokens_out={usage.get('completion_tokens')}/{budget}——把 [llm].chat 调大",
            flush=True,
        )
    meta: dict[str, Any] = {
        "reasoning": "".join(reasoning_buf) or None,
        "elapsed_ms": elapsed_ms,
        **cut_meta,
    }
    tutor_meta: dict[str, Any] = {}
    new_state: tutor.TutorState | None = None
    if is_tutor:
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
        (clean or raw) if is_tutor else raw,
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
        # 截断必须让前端知道：以前这一轮和正常写完长得一模一样，
        # 用户只能自己发现「话说一半」。
        "truncated": cut,
        "max_tokens": budget if cut else None,
    }
