#!/usr/bin/env python3
"""找出原版代码里所有访问 MMC5 ExRAM 的指令（把工作内存搬出 ExRAM 时用）。

做法：对代码 bank 59–63 做递归下降反汇编，弄清哪些字节是指令。
  1. 确定的代码：从中断向量和 CDL（一次实际游玩记录下的「执行过的字节」）出发，顺着跳转/调用走。
  2. 推测的代码：CDL 没执行过的部分，从「终止指令后的下一个字节」和「指针表的目标」出发试探，
     整段都能合法反汇编才算数。
  3. 还剩下的零星候选（形如「绝对寻址指令 + ExRAM 地址」的字节）：从它自己出发试探，合法才收。
     人工逐条看过，唯一的误报记在 EXCLUDE。

bank 59–62 都以 $8000 为基址运行（经 $5114 换入），bank 63 固定在 $E000。

    python3 tools/codemap.py        打印各 bank 的代码覆盖率和 ExRAM 访问点统计
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from d6502 import decode, prg, ORIG, ROOT

CODE_BANKS = [59, 60, 61, 62, 63]
ORG = {59: 0x8000, 60: 0x8000, 61: 0x8000, 62: 0x8000, 63: 0xE000}
CDL = os.path.join(ROOT, "roms", "Metal Slader Glory (Japan).cdl")

INLINE = {0xE270: 2}   # 调用后面跟着内联参数的例程：目标地址 -> 参数字节数

def _run(work, data, cm, bad):
    while work:
        b, pc = work.pop()
        d = data[b]; o = ORG[b]
        while True:
            if not (o <= pc < o+0x2000) or pc in cm[b]: break
            n, m, a, val = decode(d, pc-o, pc)
            if m == "???": bad.append((b, pc)); break
            cm[b][pc] = n
            if m in ("JSR", "JMP") and a == "abs" or a == "rel":
                if val >= 0xE000: work.append((63, val))
                elif 0x8000 <= val < 0xA000 and b != 63: work.append((b, val))
            if m in ("JMP", "RTS", "RTI", "BRK"): break
            pc += n
            if m == "JSR" and val in INLINE: pc += INLINE[val]

def codemap(rom=ORIG, use_cdl=True):
    P = prg(rom)[:0x80000]
    data = {b: P[b*0x2000:(b+1)*0x2000] for b in CODE_BANKS}
    cm = {b: {} for b in CODE_BANKS}
    work = []
    v = data[63]
    for a in (0xFFFA, 0xFFFC, 0xFFFE):
        work.append((63, v[a-0xE000] | v[a-0xE000+1] << 8))
    if use_cdl and os.path.exists(CDL):
        c = open(CDL, "rb").read()
        for b in CODE_BANKS:
            for i in range(0x2000):
                f = c[b*0x2000+i]
                if f & 1 and (i == 0 or not c[b*0x2000+i-1] & 1):   # FCEUX 格式 CDL：bit0=代码；只有连续代码段的首字节确定是指令起点
                    work.append((b, ORG[b]+i))       
    bad = []
    cdl = open(CDL, "rb").read() if use_cdl and os.path.exists(CDL) else None
    while True:
        _run(work, data, cm, bad)
        if not cdl: break
        # CDL 标为代码、却没被走到的字节：它前一字节若是已走指令的末尾（或不是代码），它就是新入口
        for b in CODE_BANKS:
            cover = set()
            for a, n in cm[b].items(): cover.update(range(a, a+n))
            o = ORG[b]
            for a in range(o, o+0x2000):
                if cdl[b*0x2000+a-o] & 1 and a not in cover and (a-1 in cover or a == o or not cdl[b*0x2000+a-1-o] & 1):
                    work.append((b, a))
        if not work: break
    return cm, data, bad

# ---------------- 推测性扩展：把 CDL 没执行过的代码也找出来 ----------------
def _spec(b, start, data, cm, cover):
    """从 start 试探性递归下降。合法 -> 返回 {pc: len}；撞非法指令/切进已有指令中间 -> None"""
    d = data[b]; o = ORG[b]; new = {}; ncov = set(); work = [start]
    while work:
        pc = work.pop()
        while True:
            if pc in cm[b] or pc in new: break
            if not (o <= pc < o+0x2000): return None
            if pc in cover or pc in ncov: return None          # 落在别的指令中间
            n, m, a, val = decode(d, pc-o, pc)
            if m in ("???", "BRK"): return None
            if any((pc+k) in cover or (pc+k) in ncov for k in range(1, n)): return None
            new[pc] = n; ncov.update(range(pc, pc+n))
            if m in ("JSR", "JMP") and a == "abs" or a == "rel":
                if 0x8000 <= val < 0xA000 and b != 63: work.append(val)
                elif val >= 0xE000 and b == 63: work.append(val)
                elif val < 0x8000 and m != "JSR" or (0xA000 <= val < 0xE000): return None
                elif val < 0x5000 and m == "JSR": return None
            if m in ("JMP", "RTS", "RTI"): break
            pc += n
            if m == "JSR" and val in INLINE: pc += INLINE[val]
    return new

def codemap_full(rom=ORIG):
    """CDL 追踪 + 推测性扩展（终止指令后的紧邻字节、指针表目标）。返回 (cm, data, 推测加入的集合)"""
    cm, data, _ = codemap(rom)
    spec = {b: set() for b in CODE_BANKS}
    changed = True
    while changed:
        changed = False
        for b in CODE_BANKS:
            d = data[b]; o = ORG[b]
            cover = set()
            for a, n in cm[b].items(): cover.update(range(a, a+n))
            cands = set()
            for a, n in cm[b].items():                       # 终止指令之后
                if a+n not in cover and o <= a+n < o+0x2000: cands.add(a+n)
            for i in range(3, 0x2000):                        # 未覆盖区内 RTS / JMP abs 字节之后
                if (o+i) not in cover and (d[i-1] == 0x60 or d[i-3] == 0x4C): cands.add(o+i)
            i = 0
            while i < 0x1FFE:                                 # 指针表：连续 >=3 个指向本 bank 的字
                a = o+i
                if a in cover: i += 1; continue
                j = i; tg = []
                while j < 0x1FFE and (o+j) not in cover and (o+j+1) not in cover:
                    w = d[j] | d[j+1] << 8
                    if not (o <= w < o+0x2000): break
                    tg.append(w); j += 2
                if len(tg) >= 3:
                    cands.update(t for t in tg if t not in cover); i = j
                else: i += 1
            for c in sorted(cands):
                if c in cm[b] or c in cover: continue
                new = _spec(b, c, data, cm, cover)
                if new and len(new) >= 2:
                    cm[b].update(new); spec[b].update(new)
                    for a, n in new.items(): cover.update(range(a, a+n))
                    changed = True
    return cm, data, spec


# ---------------- 访问 ExRAM 的指令 ----------------
ABS_OPS = None
EXCLUDE = {(61, 0x9CB8)}       # 人工核对：数据（递增字节表），不是指令
EX_LO, EX_HI = 0x5B00, 0x5FFF  # 含 $5BFF,X 这类以 ExRAM 前一页为基址的变址访问

def exram_sites(rom=ORIG):
    """返回 [(bank, cpu地址, 操作数)]：所有以绝对寻址访问 ExRAM 的指令。
    来源 = 追踪到的代码 + 残余候选里「从该处试探反汇编完全合法」者（人工逐条核对过，见 EXCLUDE）。"""
    global ABS_OPS
    from d6502 import OPS
    ABS_OPS = {op for op, (m, a) in OPS.items() if a in ("abs", "abx", "aby", "ind")}
    cm, data, spec = codemap_full(rom)
    out = []
    for b in CODE_BANKS:
        d = data[b]; o = ORG[b]
        cover = set()
        for a, n in cm[b].items(): cover.update(range(a, a+n))
        for i in range(0x1FFE):
            a = o+i; v = d[i+1] | d[i+2] << 8
            if d[i] not in ABS_OPS or not (EX_LO <= v <= EX_HI): continue
            if a in cm[b]: out.append((b, a, v)); continue
            if a in cover or (b, a) in EXCLUDE: continue
            new = _spec(b, a, data, cm, cover)
            if new and len(new) >= 2:
                cm[b].update(new)
                for x, n in new.items(): cover.update(range(x, x+n))
                out.append((b, a, v))
    return out

if __name__ == "__main__":
    cm, data, spec = codemap_full()
    for b in CODE_BANKS:
        cov = sum(cm[b].values())
        print(f"bank {b}: {len(cm[b])} 条指令，{cov} 字节（{cov*100//0x2000}%），其中推测得到 {len(spec[b])} 条")
    s = exram_sites()
    from collections import Counter
    print(f"访问 ExRAM 的指令 {len(s)} 处，按 bank：{sorted(Counter(b for b, _, _ in s).items())}")
    print(f"操作数范围 ${min(v for _, _, v in s):04X}-${max(v for _, _, v in s):04X}")
