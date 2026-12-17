#!/usr/bin/env python3
"""把像素字体里的字画成游戏用的 8×8 tile。

原版字库的像素约定：底色 = 颜色 3，笔画 = 颜色 1（两个位平面里，plane0 全 1，plane1 在笔画处为 0）。

    python3 tools/font.py 艾梓      在终端里看这几个字画出来的样子
"""
import os, sys
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = os.path.join(ROOT, "fonts", "fusion-pixel-8px-monospaced-zh_hans.otf")

@lru_cache(None)
def _font(): return ImageFont.truetype(FONT, 8)

@lru_cache(None)
def _cmap(): return TTFont(FONT).getBestCmap()

def has(ch):
    """字体里有没有这个字"""
    return ord(ch) in _cmap()

def bitmap(ch):
    """-> 8 行，每行 8 个 0/1（1 = 笔画）"""
    im = Image.new("L", (16, 16), 0)
    ImageDraw.Draw(im).text((0, 0), ch, fill=255, font=_font())
    px = im.load()
    return [[1 if px[x, y] >= 128 else 0 for x in range(8)] for y in range(8)]

def tile(ch):
    """-> 16 字节的 tile 数据"""
    plane1 = bytes((~sum(b << (7 - x) for x, b in enumerate(r))) & 0xFF for r in bitmap(ch))
    return bytes([0xFF] * 8) + plane1

if __name__ == "__main__":
    for ch in sys.argv[1] if len(sys.argv) > 1 else "艾莉娜忠梓":
        print(ch, "" if has(ch) else "（字体里没有）")
        print("\n".join("".join("#" if b else "." for b in r) for r in bitmap(ch)))
