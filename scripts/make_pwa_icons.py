#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成「添加到桌面」用的图标：static/icons/*.png。

画的是一个知识星图：底部的根节点向上分叉成两层叶节点，节点之间用细线连着。
纯几何绘制，不依赖字体；4 倍超采样后缩到目标尺寸，边缘不毛。

跑法（改完图形要重新跑，产物进仓库）：
    .venv/Scripts/python.exe scripts/make_pwa_icons.py

产物：
    icon-192.png           浏览器 / Android 普通图标
    icon-512.png           应用列表、启动画面
    icon-maskable-512.png  Android 自适应图标（内容缩进中心 80% 安全区）
    apple-touch-icon.png   iOS 主屏幕（180×180，系统自己加圆角）
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "icons"

BG = (15, 118, 110, 255)        # --accent #0f766e
INK = (255, 255, 255, 255)
LINE = (255, 255, 255, 150)

# 1024 画布里的节点：x, y, 半径。先按 1.0 画，再整体缩放。
NODES = [
    (512, 790, 54),   # 根
    (512, 590, 46),   # 主干
    (330, 425, 36),
    (694, 425, 36),
    (215, 275, 27),
    (430, 275, 27),
    (594, 275, 27),
    (809, 275, 27),
]
EDGES = [(0, 1), (1, 2), (1, 3), (2, 4), (2, 5), (3, 6), (3, 7)]

SS = 4  # 超采样倍数


def draw_icon(size: int, content_scale: float) -> Image.Image:
    """画一张 size×size 的方形图标；content_scale 控制图形占画面比例。"""
    canvas = size * SS
    image = Image.new("RGBA", (canvas, canvas), BG)
    draw = ImageDraw.Draw(image)

    cx = cy = canvas / 2
    unit = canvas / 1024  # 1024 坐标系 → 本画布

    pts = []
    for x, y, r in NODES:
        # 先相对中心缩放（content_scale），再换算成画布坐标
        px = cx + (x - 512) * unit * content_scale
        py = cy + (y - 512) * unit * content_scale
        pts.append((px, py, max(2.0, r * unit * content_scale)))

    width = max(2, int(18 * unit * content_scale))
    for a, b in EDGES:
        draw.line([(pts[a][0], pts[a][1]), (pts[b][0], pts[b][1])], fill=LINE, width=width)

    for px, py, pr in pts:
        draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=INK)

    return image.resize((size, size), Image.LANCZOS).convert("RGB")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    # 普通图标内容占画面 ~66%（iOS 主屏上不会显小）；maskable 最远点约 31%，
    # 落在 Android 中心 80% 安全圆（半径 40%）内。
    jobs = [
        ("icon-192.png", 192, 1.05),
        ("icon-512.png", 512, 1.05),
        ("icon-maskable-512.png", 512, 0.78),
        ("apple-touch-icon.png", 180, 1.05),
    ]
    for name, size, scale in jobs:
        path = OUT / name
        draw_icon(size, scale).save(path, format="PNG", optimize=True)
        print(f"写出 {path}（{size}×{size}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
