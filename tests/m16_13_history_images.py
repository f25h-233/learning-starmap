#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T13：历史里的图片跟着原消息回放（多轮看图不再失忆）。

**这个 bug 的真实形态**（2026-11-30 实测，会话 20）：
  第 1 轮用户贴了题目截图问「这个怎么做」→ 模型答得对（当轮看得见）；
  第 2 轮用户答「A；B / CD；CD / 4次」→ 模型回「你没贴题目，我手里没有原图」。
根因：`_history_for_llm` 只重建 `content` 文本，`parts_json` 里的图一个字节都不读。
模型的「记得」全在输入 token 里，图不发过去，它就真的看不见。

**为什么之前全绿**：`m16_04` 的 ⑪ 只抓 messages 断言状态块，图片路径零覆盖。
这个文件补的就是那条路，而且**从 HTTP 入口打进去**——直调 `build_messages`
测不出 `stream_turn` 里 `_image_parts` 与 `build_messages` 的接线。

⚠️ 三条容易写空的守卫（都踩过）：
  ① 必须断言**第 2 轮**的 messages 里有图，只断言第 1 轮有图等于没测——
     第 1 轮本来就走 `image_parts` 参数，跟历史回放无关。
  ② 必须断言图**挂在原来那条消息**上（位置），只数总数会把「全塞到最后一条」
     的实现也判过——那样 prefix 每轮都变，缓存直接失效。
  ③ 必须有一条「图文件被删」的夹具：回放是补材料，坏图不许把整轮打成 500。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness

settings = harness.temp_settings()
client = harness.client(settings)

from PIL import Image

from app import db, store
from app.services import chat as chat_svc

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])

STEP = ("【当前板块】换元\n【本步目标】把 dx 换成 du\n【请执行】1. 令 u=x+1\n"
        "【合格标准】你能写出 du=dx\n")


def _make_image(name: str, size: tuple[int, int] = (2048, 1536), color: str = "white") -> Path:
    """造一张和各处一致的大图：2048x1536，走的是真实尺寸路径（不是 8x8 的小图）。"""
    settings.images_dir.mkdir(parents=True, exist_ok=True)
    path = settings.images_dir / name
    Image.new("RGB", size, color).save(path)
    return path


captured: list[list[dict]] = []
_orig_complete = chat_svc.complete
_orig_stream = chat_svc.llm_stream


def _capture(task, msgs, *args, **kwargs):
    captured.append(msgs)
    return _orig_complete(task, msgs, *args, **kwargs)


def _capture_stream(task, msgs, *args, **kwargs):
    """流式走的是 `llm_stream`，不是 `complete`——只拦 complete 的话 ⑧ 永远是空守卫。

    返回**生成器**而不是调用原函数：`stream_turn` 是 `for chunk in llm_stream(...)`，
    把 messages 记下来再原样转发，一个 chunk 都不吞。
    """
    captured.append(msgs)
    return _orig_stream(task, msgs, *args, **kwargs)


chat_svc.complete = _capture
chat_svc.llm_stream = _capture_stream


def _turn(session_id: int, text: str, reply: str, image_paths: list[str] | None = None) -> dict:
    harness.set_mock_response(settings, "chat", reply)
    payload: dict = {"text": text, "extract": False}
    if image_paths:
        payload["image_paths"] = image_paths
    resp = client.post(f"/api/chat/{session_id}/turn", json=payload)
    assert resp.status_code == 200, resp.text[:400]
    return resp.json()


def _parts_of(message: dict) -> list[dict]:
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [p for p in content if p.get("type") == "image_url"]


def _text_of(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") for p in content if p.get("type") == "text")


try:
    print("① 第 2 轮的请求里必须还看得见第 1 轮那张图（bug 的正面复现）")
    sid = store.create_session(conn, mid, title="历史图片")
    _make_image("hist-a.png", color="yellow")
    captured.clear()
    _turn(sid, "emm，这个怎么做", STEP + "@@TUTOR action=plan step=1",
          image_paths=[str(settings.images_dir / "hist-a.png")])
    harness.check("第 1 轮抓到了调用", len(captured) == 1, str(len(captured)))
    captured_round1 = captured[0]
    first_user = [m for m in captured_round1 if m["role"] == "user"][-1]
    harness.check("第 1 轮当轮带图", len(_parts_of(first_user)) == 1, str(len(_parts_of(first_user))))

    captured.clear()
    _turn(sid, "1.A；B 2.CD；CD 3.4次", "【核查结果】通过\n【原因】对\n@@TUTOR action=verify verdict=通过")
    harness.check("第 2 轮抓到了调用", len(captured) == 1, str(len(captured)))
    second_round = captured[0]
    users = [m for m in second_round if m["role"] == "user"]
    harness.check("第 2 轮有两条 user（历史那条 + 本轮那条）", len(users) == 2,
                  str([_text_of(m)[:16] for m in users]))
    # ⚠️ 这条是本次 bug 的致命断言：第 1 轮那条 user 上必须挂着图。
    harness.check("第 2 轮的历史 user 上仍然带图（这就是原 bug）",
                  len(_parts_of(users[0])) == 1,
                  f"parts={len(_parts_of(users[0]))} text={_text_of(users[0])[:30]}")
    harness.check("本轮那条不重复带图（图挂在原来的位置）",
                  len(_parts_of(users[-1])) == 0,
                  f"本轮 parts={len(_parts_of(users[-1]))}")
    harness.check("第 2 轮状态块仍在最后一条 user 正文最前",
                  _text_of(users[-1]).startswith("【当前板块】"), _text_of(users[-1])[:40])

    print("② 同一张图两轮字节必须逐字相同（prompt 缓存的硬要求）")
    # ⚠️ 不许写成 `_parts_of(...)[0]` 直接索引：修好的实现永远有图，但**一旦回滚成旧实现
    #    就会在这里 IndexError，后面 ③–⑧ 一条都不跑**——测试只在第一次失败处停住，
    #    看不出还剩多少条坏的。实测注入变异时正是这样。所以这里容错取，失败继续跑。
    first_parts, replay_parts = _parts_of(first_user), _parts_of(users[0])
    round1_url = first_parts[0]["image_url"]["url"] if first_parts else ""
    round2_url = replay_parts[0]["image_url"]["url"] if replay_parts else ""
    harness.check("两条都有图可取（否则下面无从比较）", bool(round1_url and round2_url),
                  f"round1={len(round1_url)} round2={len(round2_url)}")
    harness.check("当轮与回放编码结果完全一致", round1_url == round2_url and bool(round1_url),
                  f"len={len(round1_url)} vs {len(round2_url)}")

    print("②b 逐字节对账：第 2 轮的历史部分必须与第 1 轮的请求 prefix 完全相同")
    # ② 只比了**那一张图**。但缓存的单位是整个 prefix：只要有一条消息的内容形状变了
    # （比如状态块被挪位置、空轮被跳过、张数预算分配变了），缓存照样全废。
    # 所以要逐项比对「第 1 轮请求」与「第 2 轮请求的历史部分」。
    #
    # ⚠️ 不能直接 `json.dumps(messages) == ...`：一张图是几十万字节的 base64，
    #    断言失败时 `detail` 会把整张图倒进日志。这里换成**摘要比对**。
    def _image_hashes(messages: list[dict]) -> list[list[str]]:
        """每一条消息的图片指纹（按顺序）。**只比图，不比文字**——原因见下。"""
        out: list[list[str]] = []
        for m in messages:
            content = m.get("content")
            hashes = []
            if isinstance(content, list):
                for part in content:
                    if part.get("type") == "image_url":
                        hashes.append(hashlib.sha256(
                            part["image_url"]["url"].encode("ascii")).hexdigest()[:16])
            out.append(hashes)
        return out

    import hashlib

    # ⚠️ 这里**不能**断言「第 1 轮请求整体 == 第 2 轮的 prefix」。
    #    实测差异必然出在本轮那条 user 上：第 1 轮它是「状态块 + 原文」，
    #    历史里存的是**剥掉状态块的原文**（GC27：状态块是每轮现拼的，不落库）。
    #    所以整条 prefix 逐字相同在设计上就不成立，拿它当断言会**永远红**。
    #    真正该守、且我的改动能保证的不变量，是**图片字节与位置在同一条消息上逐轮不变**。
    r1_hashes = _image_hashes(captured_round1)
    r2_hashes = _image_hashes(second_round)
    harness.check("第 1 轮恰好一条消息带图", sum(1 for h in r1_hashes if h) == 1, str(r1_hashes))
    harness.check("第 2 轮的历史部分图片指纹与第 1 轮逐条相同",
                  r2_hashes[:len(r1_hashes)] == r1_hashes,
                  f"差异项={[i for i, (x, y) in enumerate(zip(r1_hashes, r2_hashes)) if x != y]}")
    harness.check("第 2 轮的图仍在索引 1 那条 user 上（位置没挪）",
                  len(r2_hashes) > 1 and bool(r2_hashes[1]), str([len(h) for h in r2_hashes]))

    print("②c 历史里存的是剥掉状态块的原文（不许把上一轮的状态块带回去）")
    hist_text = _text_of(users[0])
    harness.check("历史 user 正文就是原话", hist_text == "emm，这个怎么做", hist_text[:60])
    harness.check("历史 user 正文不含任何状态块标记",
                  "【当前板块】" not in hist_text and "【本步目标】" not in hist_text,
                  hist_text[:60])

    print("③ 大图会被缩小（token 与库体积的双重闸）")
    harness.check("回放的图是 JPEG（重编码过的）", round2_url.startswith("data:image/jpeg;base64,"),
                  round2_url[:40])
    import base64
    import io

    side = (0, 0)
    if round2_url.startswith("data:") and "," in round2_url:
        raw = base64.b64decode(round2_url.split(",", 1)[1])
        with Image.open(io.BytesIO(raw)) as im:
            side = im.size
    harness.check("长边不超过上限", side != (0, 0) and max(side) <= chat_svc.IMAGE_MAX_EDGE, str(side))
    harness.check("确实缩了（原图 2048）", side != (0, 0) and max(side) < 2048, str(side))

    print("④ 只发图不说话的那一轮，历史里不能被整条吞掉")
    # 库里真有这种轮次（id=103/150/154 正文为空）。旧实现 `if not content: continue`
    # 把它丢得干干净净——比「记得但不发图」更糟，模型连「他发过一张图」都不知道。
    sid2 = store.create_session(conn, mid, title="纯图轮")
    _make_image("hist-b.png", color="skyblue")
    _turn(sid2, "这一轮有话", STEP + "@@TUTOR action=plan step=1")
    captured.clear()
    _turn(sid2, "", "（看到了）", image_paths=[str(settings.images_dir / "hist-b.png")])
    harness.check("纯图轮本身带图发出去",
                  len(_parts_of([m for m in captured[0] if m["role"] == "user"][-1])) == 1, "")
    captured.clear()
    _turn(sid2, "继续", "接着讲")
    users2 = [m for m in captured[0] if m["role"] == "user"]
    harness.check("下一轮里那条纯图轮还在", len(users2) == 3,
                  str([_text_of(m)[:14] for m in users2]))
    harness.check("纯图轮带占位文字 + 图都保留",
                  len(_parts_of(users2[1])) == 1 and "只发了图" in _text_of(users2[1]),
                  f"text={_text_of(users2[1])[:30]} parts={len(_parts_of(users2[1]))}")

    print("⑤ 图文件被删：只丢这一张，整轮不许 500")
    sid3 = store.create_session(conn, mid, title="坏图")
    gone = _make_image("hist-gone.png", color="pink")
    _turn(sid3, "看图", STEP + "@@TUTOR action=plan step=1", image_paths=[str(gone)])
    gone.unlink()
    captured.clear()
    resp = client.post(f"/api/chat/{sid3}/turn", json={"text": "继续", "extract": False})
    harness.check("HTTP 200（坏图不打挂整轮）", resp.status_code == 200, resp.text[:300])
    users3 = [m for m in captured[0] if m["role"] == "user"] if captured else []
    harness.check("丢了图但文字还在", len(users3) == 2 and "看图" in _text_of(users3[0]),
                  str([_text_of(m)[:12] for m in users3]))

    print("⑥ 图片张数有上限（翻很多页截图的会话不爆 token）")
    sid4 = store.create_session(conn, mid, title="多图")
    names = [f"hist-many-{i}.png" for i in range(9)]
    for name in names:
        _make_image(name, size=(640, 480), color="gray")
    _turn(sid4, "一批图", STEP + "@@TUTOR action=plan step=1",
          image_paths=[str(settings.images_dir / n) for n in names[:9]])
    captured.clear()
    _turn(sid4, "然后呢", "接着讲")
    users4 = [m for m in captured[0] if m["role"] == "user"]
    total_images = sum(len(_parts_of(m)) for m in users4)
    harness.check("所有 user 消息里的图加起来不超过上限",
                  total_images <= chat_svc.MAX_HISTORY_IMAGES, str(total_images))
    harness.check("单条消息里的图不超过上限",
                  all(len(_parts_of(m)) <= chat_svc.MAX_IMAGES_PER_MESSAGE for m in users4),
                  str([len(_parts_of(m)) for m in users4]))

    print("⑦ 引导关掉时同样回放（图片和多模态跟引导模式无关）")
    from app.services import tutor as tutor_svc

    tutor_svc.set_enabled(conn, False)
    sid5 = store.create_session(conn, mid, title="关引导")
    _make_image("hist-off.png", color="orange")
    _turn(sid5, "这题咋做", "先看看条件。", image_paths=[str(settings.images_dir / "hist-off.png")])
    captured.clear()
    _turn(sid5, "然后呢", "再想想。")
    users5 = [m for m in captured[0] if m["role"] == "user"]
    harness.check("关引导时历史图仍然在", len(users5) == 2 and len(_parts_of(users5[0])) == 1,
                  str([len(_parts_of(m)) for m in users5]))
    harness.check("关引导时没有状态块", "【当前板块】" not in _text_of(users5[-1]),
                  _text_of(users5[-1])[:40])
    tutor_svc.set_enabled(conn, True)

    print("⑧ 流式入口也走同一条路（前端只走 /stream，这条不测等于没修）")
    sid6 = store.create_session(conn, mid, title="流式历史图")
    _make_image("hist-stream.png", color="green")
    _turn(sid6, "第一轮", STEP + "@@TUTOR action=plan step=1",
          image_paths=[str(settings.images_dir / "hist-stream.png")])
    captured.clear()
    harness.set_mock_response(settings, "chat", "接着讲")
    with client.stream("POST", f"/api/chat/{sid6}/stream",
                       json={"text": "继续", "extract": False}) as resp:
        harness.check("流式 200", resp.status_code == 200, str(resp.status_code))
        list(resp.iter_lines())
    harness.check("流式路径抓到了 messages", len(captured) == 1, str(len(captured)))
    users6 = [m for m in captured[0] if m["role"] == "user"] if captured else []
    harness.check("流式第 2 轮历史里仍然带图",
                  len(users6) >= 2 and len(_parts_of(users6[0])) == 1,
                  str([len(_parts_of(m)) for m in users6]))
finally:
    chat_svc.complete = _orig_complete
    chat_svc.llm_stream = _orig_stream

raise SystemExit(harness.finish("M1.6-T13 历史图片回放"))
