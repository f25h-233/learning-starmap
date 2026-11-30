#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""M1.6-T14：抽卡路径不许丢图（自动抽卡也要看得见截图）。

**这个 bug 与聊天失忆同源、但更隐蔽**：
  `extract_from_turn` 的 `image_parts` 参数只有**手动划重点**（`main.py:871`）会传；
  自动抽卡（`main.py:97/708`）不传。而 `format_transcript` 只读 `content` 文本，
  有图无字的消息被整条跳过。结果：截图提问的会话，抽出来的卡跟题目无关。

两层都要守，缺一不可：
  ① **文本层**：transcript 里必须留下「这一轮发了图」的痕迹，
     否则抽卡模型连「他发过截图」都不知道；
  ② **模态层**：图本身要以 image part 送进 `complete_json`，
     否则模型只能猜。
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
from app.services import cards as cards_svc

conn = db.connect(settings.db_path)
math = store.get_subject(conn, "math")
mid = int(math["id"])
settings.images_dir.mkdir(parents=True, exist_ok=True)


def _make_image(name: str, color: str = "white") -> Path:
    path = settings.images_dir / name
    Image.new("RGB", (2048, 1536), color).save(path)
    return path


print("① format_transcript：有图无字的消息不许被跳过")
msg_img = {"role": "user", "content": "", "parts_json": '[{"type": "image", "path": "/media/a.jpg"}]'}
text = cards_svc.format_transcript([msg_img])
harness.check("纯图消息留下了痕迹", "只发了图片" in text, text[:80])
harness.check("没有整条消失", text.strip() != "", repr(text))

print("② format_transcript：有字有图时两者都在")
msg_both = {"role": "user", "content": "这题咋做", "parts_json": '[{"type": "image", "path": "/media/a.jpg"}]'}
text2 = cards_svc.format_transcript([msg_both])
harness.check("原话还在", "这题咋做" in text2, text2[:80])
harness.check("标了图的数量", "1 张图片" in text2, text2[:80])

print("③ format_transcript：多图计数正确 + 早期 base64 形状也认")
msg_multi = {
    "role": "user", "content": "两张",
    "parts_json": '[{"type":"image","path":"/media/a.jpg"},{"type":"image","path":"/media/b.jpg"}]',
}
harness.check("两张图", "2 张图片" in cards_svc.format_transcript([msg_multi]), "")
msg_legacy = {"role": "user", "content": "老格式", "parts_json": '[{"type":"image_url","image_url":{"url":"data:image/png;base64,AA"}}]'}
harness.check("早期 image_url 形状也计数", "1 张图片" in cards_svc.format_transcript([msg_legacy]), "")

print("④ format_transcript：坏 json 不许炸")
msg_bad = {"role": "user", "content": "正文在", "parts_json": "{不是合法json"}
harness.check("坏 json 不抛异常", "正文在" in cards_svc.format_transcript([msg_bad]), "")

print("⑤ 自动抽卡真的把图送进了模型（端到端，抓 complete_json 入参）")
# ⚠️ 关键：图必须和被抽卡的那一轮**同一轮**。`store.last_turn` 只取最后一段
#    「用户问 + 助手答」（store.py:394），第 1 轮发的图不会进第 2 轮的抽卡。
#    第一版把图放第 1 轮、抽第 2 轮的卡，断言必红——是测试设计错，不是代码错。
captured: list = []
_orig = cards_svc.complete_json


def _cap(task, messages, *args, **kwargs):
    captured.append(messages)
    return _orig(task, messages, *args, **kwargs)


cards_svc.complete_json = _cap
try:
    sid = store.create_session(conn, mid, title="抽卡带图")
    _make_image("extract-a.png", color="yellow")
    harness.set_mock_response(settings, "chat", "先写下 m 的取值。")
    resp = client.post(
        f"/api/chat/{sid}/turn",
        json={"text": "这个怎么做", "extract": False,
              "image_paths": [str(settings.images_dir / "extract-a.png")]},
    )
    harness.check("这一轮 200", resp.status_code == 200, resp.text[:200])
    turn = store.last_turn(conn, sid)
    harness.check("被抽卡的那一轮里确实带图",
                  any(m.get("parts_json") for m in turn), str([bool(m.get('parts_json')) for m in turn]))
    captured.clear()

    # 模拟自动抽卡入口：不传 image_parts（这正是 main.py:97 的调用形状）
    cards_svc.extract_from_turn(conn, settings, sid)
    harness.check("抽卡调用了一次", len(captured) == 1, str(len(captured)))
    content = captured[0][-1]["content"] if captured else None
    harness.check("content 是 parts 数组（不是纯字符串）",
                  isinstance(content, list), type(content).__name__)
    image_parts = [p for p in content if isinstance(p, dict) and p.get("type") == "image_url"] \
        if isinstance(content, list) else []
    harness.check("自动抽卡把图送进去了", len(image_parts) == 1, str(len(image_parts)))
    harness.check("送的是 data URL", bool(image_parts) and
                  image_parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"),
                  str(image_parts)[:80])
    text_part = "".join(p.get("text", "") for p in content if isinstance(p, dict)) \
        if isinstance(content, list) else str(content or "")
    harness.check("文本里也标了这一轮有图", "张图片" in text_part, text_part[:120])
finally:
    cards_svc.complete_json = _orig

print("⑥ 手动传了 image_parts 时以调用方为准（不许被自动读盘覆盖）")
captured.clear()
cards_svc.complete_json = _cap
try:
    fake = {"type": "image_url", "image_url": {"url": "data:image/png;base64,FAKE"}}
    cards_svc.extract_from_turn(conn, settings, sid, image_parts=[fake])
    content2 = captured[0][-1]["content"]
    got = [p for p in content2 if isinstance(p, dict) and p.get("type") == "image_url"]
    harness.check("用的是调用方给的那张", len(got) == 1 and "FAKE" in got[0]["image_url"]["url"],
                  str(got)[:80])
finally:
    cards_svc.complete_json = _orig

print("⑦ 图文件被删：抽卡照常进行，不 500")
captured.clear()
cards_svc.complete_json = _cap
try:
    (settings.images_dir / "extract-a.png").unlink()
    result = cards_svc.extract_from_turn(conn, settings, sid)
    harness.check("抽卡没有抛异常", isinstance(result, dict), str(type(result)))
    content3 = captured[0][-1]["content"] if captured else ""
    imgs3 = [p for p in content3 if isinstance(p, dict) and p.get("type") == "image_url"] \
        if isinstance(content3, list) else []
    harness.check("坏图不送，但请求照发", len(imgs3) == 0, str(len(imgs3)))
    text3 = "".join(p.get("text", "") for p in content3 if isinstance(p, dict)) \
        if isinstance(content3, list) else str(content3 or "")
    harness.check("文本痕迹仍在（模型知道原本有图）", "张图片" in text3 or "只发了图片" in text3,
                  text3[:120])
finally:
    cards_svc.complete_json = _orig

print("⑧ 张数上限（翻很多页截图的会话抽卡不爆 token）")
many = {
    "role": "user", "content": "一堆图",
    "parts_json": "[" + ",".join(
        f'{{"type":"image","path":"/media/m{i}.jpg"}}' for i in range(10)) + "]",
}
for i in range(10):
    _make_image(f"m{i}.jpg", color="gray")
parts = cards_svc._turn_image_parts([many], settings)
harness.check("不超过上限", len(parts) <= 6, str(len(parts)))
harness.check("确实取到了图", len(parts) >= 1, str(len(parts)))

raise SystemExit(harness.finish("M1.6-T14 抽卡带图"))
