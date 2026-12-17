#!/usr/bin/env python3
"""文本系统解码（按引擎例程 $F01D/$EF96/$EFB9 的实际算法写，不靠猜）。

三张「库」表，每项 3 字节，基址写在 PRG 开头 12 字节里（$EECE 载入）：
  PRG[0..2]   起始脚本指针
  PRG[3..5]   库0 (bank, lo, hi)  —— 脚本/菜单入口
  PRG[6..8]   库1                 —— 句子 -> 块串指针
  PRG[9..11]  库2                 —— 块 -> PPU 串
  表项地址：t = 序号*3 + (hi<<8|lo)；bank = 基bank + (t>>13)；偏移 = t & $1FFF
库0/库1 表项 (b0,b1,b2) -> 指针 bank=b0, 地址=$A000+((b2<<8)|b1)
库2 表项 -> bank=b0&$3F, 地址=$A000+((b2&$1F)<<8|b1), 长度=((b0>>6)<<3)|(b2>>5)
  PPU 串首字节为 0 时是「特殊串」：缓冲 = [串[1]|$80] + 串[2 : 2+长度]
块串：字节 <$80 为单字节块或控制码，>=$80 为双字节块 ((b&$7F)<<8|下一字节)，0 结束。
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from d6502 import ORIG

CTRL2 = {0x05, 0x07, 0x0B, 0x0C, 0x13, 0x14, 0x16, 0x18}   # 带 1 字节参数的控制码
CTRL3 = {0x0F, 0x10, 0x12, 0x17}                           # 带 2 字节参数

class Text:
    def __init__(self, rom=ORIG):
        d = open(rom, "rb").read()
        self.p = d[16:16 + d[4]*16384]
        h = self.p[:12]
        self.lib = [(h[3+3*i] & 0x7F, h[4+3*i] | h[5+3*i] << 8) for i in range(3)]

    def entry(self, lib, idx):
        bank, base = self.lib[lib]
        o = bank*0x2000 + base + idx*3
        return self.p[o:o+3], o

    def ptr(self, lib, idx):            # 库0/库1 -> PRG 偏移
        (b0, b1, b2), _ = self.entry(lib, idx)
        if not (b0 | b1 | b2): return None
        return (b0 & 0x7F)*0x2000 + (b2 << 8 | b1)

    def block(self, idx):
        """-> (special, bytes)：引擎放进 $0469 缓冲的内容（不含首个计数字节）。"""
        (b0, b1, b2), _ = self.entry(2, idx)
        o = (b0 & 0x3F)*0x2000 + ((b2 & 0x1F) << 8 | b1)
        n = ((b0 >> 6) << 3) | (b2 >> 5)
        if self.p[o] == 0:
            return True, bytes([self.p[o+1]]) + self.p[o+2:o+2+n]
        return False, self.p[o:o+n]

    def sentence(self, idx):
        """-> [('c', bytes) 控制码 | ('b', 块号)]；idx 为引擎的 0 起句号"""
        o = self.ptr(1, idx); out = []
        if o is None: return out
        while True:
            b = self.p[o]
            if b == 0: break
            if b in CTRL3: out.append(("c", self.p[o:o+3])); o += 3
            elif b in CTRL2: out.append(("c", self.p[o:o+2])); o += 2
            elif b >= 0x80: out.append(("b", (b & 0x7F) << 8 | self.p[o+1])); o += 2
            else: out.append(("b", b)); o += 1
        return out

if __name__ == "__main__":
    T = Text()
    print("库基址:", [(b, hex(o)) for b, o in T.lib], "头:", T.p[:12].hex(" "))
    from collections import Counter
    sp = Counter(); used = Counter()
    for i in range(2781):
        for k, v in T.sentence(i):
            if k == "b": used[v] += 1
    print("用到的块数", len(used), "最大块号", hex(max(used)))
    spec = {}
    for b in sorted(used):
        s, d = T.block(b)
        if s: spec[b] = d
    print("特殊块", len(spec))
    for b, d in spec.items(): print(f"  {b:04X} x{used[b]:4d}  {d.hex(' ')}")


# ---------------------------- 句子骨架 ----------------------------
def block_info(T, b):
    """-> dict(kind, chars, nops, cmd)。kind: 'text' 普通字块 / 'cmd' 特殊块"""
    s, d = T.block(b)
    if not s: return dict(kind="text", chars=d)
    c = d[0] & 0x7F
    return dict(kind="cmd", chars=d[1:1+c], nops=d[1+c], cmd=d[2+c], rest=d[3+c:5+c])

def skeleton(T, idx, _cache={}):
    """句子 -> [(块号, 操作数bytes, info)]，操作数个数由特殊块自己声明（不再硬编码控制码表）。"""
    o = T.ptr(1, idx); out = []
    if o is None: return out
    p = T.p
    while True:
        b = p[o]
        if b == 0: break
        if b >= 0x80: blk = (b & 0x7F) << 8 | p[o+1]; o += 2
        else: blk = b; o += 1
        if blk not in _cache: _cache[blk] = block_info(T, blk)
        info = _cache[blk]; ops = b""
        if info["kind"] == "cmd" and info["nops"]:
            ops = p[o:o+info["nops"]]; o += info["nops"]
        out.append((blk, ops, info))
    return out
