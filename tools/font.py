#!/usr/bin/env python3
"""把像素字体渲染成 NES tile。原版字库的像素约定：底色=3，笔画=1
（即 plane0 全 1，plane1 在笔画处为 0）。"""
import os, sys
from PIL import Image, ImageDraw, ImageFont
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT8 = os.path.join(ROOT, "fonts", "fusion-pixel-8px-monospaced-zh_hans.otf")
_f = None

def bitmap(ch, size=8):
    """-> 8 行，每行 8 个 0/1"""
    global _f
    if _f is None: _f = ImageFont.truetype(FONT8, size)
    im = Image.new("L", (16, 16), 0)
    ImageDraw.Draw(im).text((0, 0), ch, fill=255, font=_f)
    px = im.load()
    rows = [[1 if px[x, y] >= 128 else 0 for x in range(8)] for y in range(8)]
    return rows

def has(ch):
    global _f
    if _f is None: _f = ImageFont.truetype(FONT8, 8)
    from fontTools.ttLib import TTFont
    if not hasattr(has, "cmap"): has.cmap = TTFont(FONT8).getBestCmap()
    return ord(ch) in has.cmap

def tile(ch):
    rows = bitmap(ch)
    p0 = bytes([0xFF] * 8)
    p1 = bytes((~sum(b << (7 - x) for x, b in enumerate(r))) & 0xFF for r in rows)
    return p0 + p1

if __name__ == "__main__":
    for ch in sys.argv[1] if len(sys.argv) > 1 else "艾莉娜忠梓，g":
        print(ch, has(ch)); print("\n".join("".join("#" if b else "." for b in r) for r in bitmap(ch)))
