#!/usr/bin/env python3
"""递归下降反汇编：给代码 bank(59-63) 建立「哪些字节是指令」的映射。

种子 = 中断向量 + CDL 标记的代码字节 + 手工补充的跳转表入口（SEEDS/TABLES）。
bank 59-62 运行于 $8000（经 $5114 换入），bank 63 固定于 $E000。
codemap(rom) -> {bank: {cpu地址: 指令长度}}
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from d6502 import decode, prg, ORIG, ROOT

CODE_BANKS = [59, 60, 61, 62, 63]
ORG = {59: 0x8000, 60: 0x8000, 61: 0x8000, 62: 0x8000, 63: 0xE000}
CDL = os.path.join(ROOT, "roms", "Metal Slader Glory (Japan).cdl")

# 手工种子（逐步由分析补充）：(bank, cpu地址)
INLINE = {0xE270: 2}   # JSR 后跟内联参数的例程：目标 -> 参数字节数
SEEDS = []
# 指针表：(bank, 表起始cpu, 项数, 步长, 指针在项内偏移, 目标bank或None=同bank)
TABLES = []

def load_extra():
    p = os.path.join(ROOT, "tools", "seeds.txt")
    if not os.path.exists(p): return
    for ln in open(p):
        ln = ln.split("#")[0].split()
        if not ln: continue
        if ln[0] == "seed": SEEDS.append((int(ln[1]), int(ln[2], 16)))
        if ln[0] == "table":   # table bank start count step ofs [targetbank] [minus1]
            TABLES.append(tuple(int(x, 16) if i == 1 else int(x) for i, x in enumerate(ln[1:])))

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
    load_extra()
    data = {b: P[b*0x2000:(b+1)*0x2000] for b in CODE_BANKS}
    cm = {b: {} for b in CODE_BANKS}
    work = []
    v = data[63]
    for a in (0xFFFA, 0xFFFC, 0xFFFE):
        work.append((63, v[a-0xE000] | v[a-0xE000+1] << 8))
    work += SEEDS
    for t in TABLES:
        b, start, cnt, step, ofs = t[:5]; tb = t[5] if len(t) > 5 else b; adj = t[6] if len(t) > 6 else 0
        d = data[b]; o = ORG[b]
        for i in range(cnt):
            j = start - o + i*step + ofs
            tgt = (d[j] | d[j+1] << 8) + adj
            if tgt >= 0xE000: work.append((63, tgt))
            elif 0x8000 <= tgt < 0xA000: work.append((tb, tgt))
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

if __name__ == "__main__":
    cm, data, bad = codemap()
    for b in CODE_BANKS:
        cov = sum(cm[b].values()); print(f"bank {b}: {len(cm[b])} 条指令, {cov} 字节 ({cov*100//0x2000}%)")
    print("非法指令落点:", [(b, hex(a)) for b, a in bad][:20])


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


# ---------------- ExRAM 访问点（重定位用） ----------------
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

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "exram":
    s = exram_sites(); print(len(s), "处")
    from collections import Counter
    print(sorted(Counter(b for b, _, _ in s).items()))
    print("操作数范围", hex(min(v for _, _, v in s)), hex(max(v for _, _, v in s)))
    print("基址<5C00:", sorted({hex(v) for _, _, v in s if v < 0x5C00}))
