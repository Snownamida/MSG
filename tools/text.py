#!/usr/bin/env python3
"""原版文本数据的解码，照着引擎例程（$F01D / $EF96 / $EFB9）的算法写。格式说明见 docs/ENGINE.md 第 5 节。

    python3 tools/text.py        打印三张库表的基址，以及句子里用到的全部特殊块
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from d6502 import ORIG

NSENT = 2781      # 句子总数（库1 的项数；引擎从 0 数）

class Text:
    def __init__(self, rom=ORIG):
        d = open(rom, "rb").read()
        self.p = d[16:16 + d[4]*16384]
        h = self.p[:12]                    # PRG 开头 12 字节：起始脚本指针 + 三张库表的 (bank, 基址低, 基址高)
        self.lib = [(h[3+3*i] & 0x7F, h[4+3*i] | h[5+3*i] << 8) for i in range(3)]

    def entry(self, lib, idx):
        """-> (3 字节表项, 它在 PRG 里的偏移)"""
        bank, base = self.lib[lib]
        o = bank*0x2000 + base + idx*3
        return self.p[o:o+3], o

    def ptr(self, lib, idx):
        """库0 / 库1 的表项 -> 它指向的 PRG 偏移；全 0 的空项返回 None"""
        (b0, b1, b2), _ = self.entry(lib, idx)
        if not (b0 | b1 | b2): return None
        return (b0 & 0x7F)*0x2000 + (b2 << 8 | b1)

    def block(self, idx):
        """库2：块 -> (是否特殊块, 字节)。
        普通块的字节就是要显示的 PPU 串；特殊块的字节是 [字符数][字符…][操作数个数][命令号][参数…]"""
        (b0, b1, b2), _ = self.entry(2, idx)
        o = (b0 & 0x3F)*0x2000 + ((b2 & 0x1F) << 8 | b1)
        n = ((b0 >> 6) << 3) | (b2 >> 5)
        if self.p[o] == 0:
            return True, bytes([self.p[o+1]]) + self.p[o+2:o+2+n]
        return False, self.p[o:o+n]

def block_info(T, b):
    """-> dict。kind='text'：普通字块，chars=PPU 串。
    kind='cmd'：特殊块，chars=它显示的字符，nops=块串里紧跟的操作数个数，cmd=命令号，rest=命令后的 2 字节参数"""
    special, d = T.block(b)
    if not special: return dict(kind="text", chars=d)
    c = d[0] & 0x7F
    return dict(kind="cmd", chars=d[1:1+c], nops=d[1+c], cmd=d[2+c], rest=d[3+c:5+c])

def skeleton(T, idx, _cache={}):
    """句子 idx（从 0 数）-> [(块号, 操作数, block_info)]。空句返回 []。"""
    o = T.ptr(1, idx); out = []
    if o is None: return out
    p = T.p
    while p[o]:
        b = p[o]
        if b >= 0x80: blk = (b & 0x7F) << 8 | p[o+1]; o += 2
        else: blk = b; o += 1
        if blk not in _cache: _cache[blk] = block_info(T, blk)
        info = _cache[blk]; ops = b""
        if info["kind"] == "cmd" and info["nops"]:
            ops = p[o:o+info["nops"]]; o += info["nops"]
        out.append((blk, ops, info))
    return out

if __name__ == "__main__":
    T = Text()
    print("库表 (bank, 基址):", [(b, f"${o:04X}") for b, o in T.lib])
    used = {}
    for i in range(NSENT):
        for blk, ops, info in skeleton(T, i): used[blk] = used.get(blk, 0) + 1
    print(f"句子里用到 {len(used)} 种块，最大块号 ${max(used):04X}")
    print("特殊块（块号 次数 字符 | 操作数个数 命令号 参数）:")
    for b in sorted(used):
        info = block_info(T, b)
        if info["kind"] == "cmd":
            print(f"  {b:02X} x{used[b]:<5d} {info['chars'].hex(' '):24s} | {info['nops']} {info['cmd']:02X} {info['rest'].hex(' ')}")
