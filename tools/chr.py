#!/usr/bin/env python3
"""看图形数据：tile 与像素互转；把一个 4KB 的 CHR bank（256 个 tile）画成 16×16 的图集。

    python3 tools/chr.py 0 build/bank0.png                    原版字库
    python3 tools/chr.py 129 build/page1.png build/zh.nes     中文版的字库第 1 页
"""
import os, sys
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from d6502 import ORIG

def chr_data(rom=ORIG):
    d = open(rom, "rb").read(); p = 16 + d[4]*16384
    return d[p:p + d[5]*8192]

def tile_pixels(t):          # 16 字节 -> 8x8 的 0..3
    return [[((t[y] >> (7-x)) & 1) | (((t[y+8] >> (7-x)) & 1) << 1) for x in range(8)] for y in range(8)]

def pixels_tile(px):         # 8x8 的 0..3 -> 16 字节
    p0 = bytes(sum(((px[y][x] & 1) << (7-x)) for x in range(8)) for y in range(8))
    p1 = bytes(sum((((px[y][x] >> 1) & 1) << (7-x)) for x in range(8)) for y in range(8))
    return p0 + p1

def atlas(bank, rom=ORIG, scale=3, grid=True):
    c = chr_data(rom)[bank*4096:(bank+1)*4096]
    pal = [(0, 0, 0), (90, 90, 90), (255, 255, 255), (255, 80, 80)]
    cell = 8*scale + (1 if grid else 0)
    im = Image.new("RGB", (16*cell, 16*cell), (40, 40, 120))
    for i in range(256):
        px = tile_pixels(c[i*16:i*16+16])
        for y in range(8):
            for x in range(8):
                col = pal[px[y][x]]
                for sy in range(scale):
                    for sx in range(scale):
                        im.putpixel(((i % 16)*cell + x*scale + sx, (i//16)*cell + y*scale + sy), col)
    return im

if __name__ == "__main__":
    b = int(sys.argv[1], 0); out = sys.argv[2]
    atlas(b, sys.argv[3] if len(sys.argv) > 3 else ORIG).save(out)
