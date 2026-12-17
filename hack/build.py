#!/usr/bin/env python3
"""构建汉化 ROM（原理见 docs/HACK.md）。

    python3 hack/build.py --mode zh        --out build/zh.nes      正式中文版
    python3 hack/build.py --mode identity  --out build/msg.nes     恒等：原文按新编码重写，应与原版逐像素一致
    python3 hack/build.py --mode stress    --out build/stress.nes  压力恒等：每个字都强制走页标记
    --stage 1  只做扩容 + ExRAM 工作内存重定位
    --stage 2  再加扩展属性渲染（文本不动）
    --stage 3  全部（默认）
"""
import os, sys, subprocess, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import codemap as T
from d6502 import ORIG

HACK = os.path.join(ROOT, "hack")
BUILD = os.path.join(ROOT, "build")
PRG_BANKS, CHR_4K = 128, 256          # 扩到 PRG 1MB / CHR 1MB（MMC5 上限）
NEW_CODE_BANK = 64                    # 新代码所在 PRG bank

class Rom:
    def __init__(self, path=ORIG):
        d = open(path, "rb").read()
        self.hdr = bytearray(d[:16])
        self.prg = bytearray(d[16:16+0x80000]) + bytearray(b"\xFF" * 0x80000)
        self.chr = bytearray(d[16+0x80000:]) + bytearray(0x80000)
        assert len(self.prg) == PRG_BANKS*0x2000 and len(self.chr) == CHR_4K*0x1000
    def off(self, bank, cpu):          # (bank, CPU 地址) -> PRG 偏移
        return bank*0x2000 + (cpu & 0x1FFF)
    def patch(self, bank, cpu, new, old=None):
        o = self.off(bank, cpu); new = bytes(new)
        if old is not None:
            assert bytes(self.prg[o:o+len(old)]) == bytes(old), \
                f"补丁点 {bank}:{cpu:04X} 原字节不符: {self.prg[o:o+len(old)].hex()} != {bytes(old).hex()}"
        self.prg[o:o+len(new)] = new
    def save(self, path):
        self.prg[127*0x2000:] = self.prg[63*0x2000:64*0x2000]   # 上电时 $E000 映射末 bank，须与 bank63 一致
        self.hdr[4] = PRG_BANKS // 2; self.hdr[5] = CHR_4K // 2
        open(path, "wb").write(bytes(self.hdr) + bytes(self.prg) + bytes(self.chr))

def assemble():
    os.makedirs(BUILD, exist_ok=True)
    o = os.path.join(BUILD, "ram.o"); b = os.path.join(BUILD, "ram.bin"); m = os.path.join(BUILD, "ram.map")
    subprocess.run(["ca65", "-g", "-o", o, os.path.join(HACK, "ram.s")], check=True)
    subprocess.run(["ld65", "-C", os.path.join(HACK, "msg.cfg"), "-o", b, "-m", m, "-Ln", os.path.join(BUILD, "ram.lbl"), o], check=True)
    syms = {}
    for ln in open(os.path.join(BUILD, "ram.lbl")):
        _, addr, name = ln.split(); syms[name.lstrip(".")] = int(addr, 16)
    return open(b, "rb").read(), syms

def relocate_exram(rom):
    """原版把 MMC5 ExRAM 当工作内存（$5104=2）。汉化要把 ExRAM 让给「逐格字库页」，
    所以把所有 $5B00-$5FFF 的访问整体 +$2000 搬到卡带 RAM $7B00-$7FFF。"""
    sites = T.exram_sites()
    for b, a, v in sites:
        o = rom.off(b, a)
        assert rom.prg[o+1] | rom.prg[o+2] << 8 == v
        rom.prg[o+2] += 0x20
    rom.patch(61, 0x8B21, [0xA9, 0x7D], [0xA9, 0x5D])     # 用立即数拼出的指针 $5D24 -> $7D24
    return len(sites)

FONT_BASE = 128                       # 扩展属性模式下的「第 0 页」= 原字库 bank0 的副本；第 p 页 = FONT_BASE+p
NPAGES = 12

def jmp(a): return [0x4C, a & 255, a >> 8]
def jsr(a): return [0x20, a & 255, a >> 8]

def exattr_hooks(rom, sym):
    """阶段二：对话区用 MMC5 扩展属性模式渲染，逐格字库页由 ram.s 维护。"""
    NOP = 0xEA
    rom.patch(63, 0xE9C3, jmp(sym["nmi_entry"]) + [NOP]*3, [0x85, 0xB3, 0x86, 0xB5, 0x84, 0xB4])
    rom.patch(63, 0xEBBB, jmp(sym["nmi_tail"]), [0xEE, 0x4C, 0x04])
    rom.patch(63, 0xF986, jsr(sym["irq_d4"]) + [NOP]*2, [0xA0, 0x04, 0x20, 0xD7, 0xFF])
    rom.patch(63, 0xF999, jsr(sym["irq_d7"]) + [NOP]*2, [0xA0, 0x07, 0x20, 0xD7, 0xFF])
    rom.patch(63, 0xFF8D, [0xAC, 0x35, 0x06] + jsr(sym["irq_mode"]) + [NOP]*2,
                          [0xA0, 0x03, 0x20, 0xD5, 0xFF, 0xAC, 0x35, 0x06])
    rom.patch(63, 0xE5C4, jsr(sym["w2_wrap"]), [0x20, 0xE5, 0xE6])
    rom.patch(63, 0xE69D, jsr(sym["w2_wrap"]), [0x20, 0xE5, 0xE6])
    rom.patch(63, 0xE384, jmp(sym["w3_row"]), [0xAE, 0x26, 0x06])
    base = bytes(rom.chr[0:0x1000])
    for p in range(NPAGES + 1):
        rom.chr[(FONT_BASE+p)*0x1000:(FONT_BASE+p+1)*0x1000] = base

MARK_LO, VBLK = 0xF0, 0x0C            # 与 ram.s 一致
TEXT_BANK0 = 65                       # 新块串从 PRG bank 65 起存放
SLOT_LO, SLOT_HI = 0x20, 0xEF         # 每页可放字形的 tile 码范围（其余码位保持与第 0 页相同）

def text_hooks(rom, sym):
    """阶段三：排版例程识别页标记；对话框影子缓冲改用标记数组；块->PPU串 走钩子（虚拟字块）。"""
    NOP = 0xEA
    def rel(frm, to):                 # 分支指令（位于 frm，2 字节）到 to 的偏移
        d = to - (frm + 2); assert -128 <= d <= 127; return d & 0xFF
    im = jsr(sym["is_mark"])
    rom.patch(62, 0x92F4, jsr(sym["e1_mark"]) + [0x90, rel(0x92F7, 0x9322)] + jmp(0x92E7),
                          [0xC9, 0x0E, 0xD0, 0x13, 0x85, 0x27, 0x20, 0x48])
    rom.patch(62, 0x99ED, im + [0x90, rel(0x99F0, 0x99F9), 0x85, 0x27, 0xB0, rel(0x99F4, 0x99E0)] + [NOP]*3,
                          [0xC9, 0x0E, 0xF0, 0x04, 0xC9, 0x0F, 0xD0, 0x04, 0x85, 0x27, 0xF0, 0xE7])
    rom.patch(63, 0xF146, im + [0xB0, rel(0xF149, 0xF13B)] + [NOP]*3,
                          [0xC9, 0x0E, 0xF0, 0xF1, 0xC9, 0x0F, 0xF0, 0xED])
    rom.patch(63, 0xF16A, im + [0x90, rel(0xF16D, 0xF176), 0x85, 0x27, 0xB0, rel(0xF171, 0xF15A)] + [NOP]*3,
                          [0xC9, 0x0E, 0xF0, 0x04, 0xC9, 0x0F, 0xD0, 0x04, 0x85, 0x27, 0xF0, 0xE4])
    rom.patch(61, 0x8E45, im + [0x90, rel(0x8E48, 0x8E51), 0x85, 0x58, 0xB0, rel(0x8E4C, 0x8E38)] + [NOP]*3,
                          [0xC9, 0x0E, 0xF0, 0x04, 0xC9, 0x0F, 0xD0, 0x04, 0x85, 0x58, 0xF0, 0xE7])
    rom.patch(62, 0x93A4, jsr(sym["redraw_marks"]) + jmp(0x93BD), [0xA5, 0x13, 0x0A, 0x0A, 0x48, 0xAA])
    rom.patch(62, 0x943D, jsr(sym["scroll_marks"]) + jmp(0x9460), [0xA2, 0x00, 0xA0, 0x04, 0xB9, 0xD7])
    rom.patch(62, 0x94A3, jsr(sym["clear_marks"]) + [NOP]*10,
                          [0xA9, 0x00, 0xA2, 0x0F, 0x9D, 0xD7, 0x05, 0x9D, 0xE7, 0x05, 0xCA, 0x10, 0xF7])
    rom.patch(63, 0xEFB9, jmp(sym["blk_hook"]), [0x86, 0x80, 0x84])

def font_pages(rom):
    """第 0 页 = 原字库，但把页标记码位抹成空白；第 1..N 页先整页复制第 0 页。"""
    b0 = FONT_BASE*0x1000
    blank = bytes(rom.chr[0xFE*16:0xFE*16+16])
    rom.chr[b0:b0+0x1000] = rom.chr[0:0x1000]
    for t in range(MARK_LO, MARK_LO+NPAGES):
        rom.chr[b0+t*16:b0+t*16+16] = blank
        # 原 bank0 也抹掉：分屏 IRQ 重新打开渲染后的第一条扫描线，MMC5 还没进入 in-frame，
        # 头 3 格取不到扩展属性，会按普通模式从 bank0 取 tile——那里的页标记也必须是空白
        rom.chr[t*16:t*16+16] = blank
    for p in range(1, NPAGES+1):
        rom.chr[(FONT_BASE+p)*0x1000:(FONT_BASE+p+1)*0x1000] = rom.chr[b0:b0+0x1000]

def set_glyph(rom, page, tile, data16):
    o = (FONT_BASE+page)*0x1000 + tile*16; rom.chr[o:o+16] = data16

class TextWriter:
    """把块串写进新 PRG bank，并改写库1 表项。"""
    def __init__(self, rom, T):
        self.rom, self.T = rom, T; self.bank = TEXT_BANK0; self.pos = 0
    def put(self, idx, data):
        data = bytes(data) + b"\x00"
        if self.pos + len(data) > 0x2000: self.bank += 1; self.pos = 0
        assert self.bank < 127
        o = self.bank*0x2000 + self.pos
        self.rom.prg[o:o+len(data)] = data
        _, e = self.T.entry(1, idx)
        self.rom.prg[e:e+3] = bytes([self.bank, self.pos & 0xFF, self.pos >> 8])
        self.pos += len(data)

def blk_code(b):                      # 块号 -> 块串字节
    return [b] if b < 0x80 else [0x80 | b >> 8, b & 0xFF]

def identity_text(rom, stress=False):
    """恒等测试：把原版每句按「虚拟字块」重新编码（文字不变）。用于验证整条新渲染链
    与原版逐像素一致——原文里码位 $F0-$FB 的 12 个汉字挪到第 1 页，其余字节原样。"""
    import text as TX
    T = TX.Text()
    for k in range(NPAGES):
        set_glyph(rom, 1, SLOT_LO+k, rom.chr[(MARK_LO+k)*16:(MARK_LO+k)*16+16])
    W = TextWriter(rom, T); n = 0
    for idx in range(2781):
        sk = TX.skeleton(T, idx)
        if not sk and T.ptr(1, idx) is None: continue
        out = []
        pend = False                      # 前一个字节是浊点标记：下一个字必须留在第 0 页
        for blk, ops, info in sk:
            if info["kind"] == "cmd": out += blk_code(blk) + list(ops)
            else:
                for b in info["chars"]:
                    if MARK_LO <= b < MARK_LO+NPAGES: out += [0x80 | (VBLK+1), SLOT_LO + b - MARK_LO]
                    elif stress and not pend and SLOT_LO+NPAGES <= b <= SLOT_HI:
                        out += [0x80 | (VBLK + 1 + b % NPAGES), b]   # 压力模式：每个字都走页标记（各页此码位=第0页副本）
                    else: out += [0x80 | VBLK, b]
                    pend = b in (0x0E, 0x0F)
        W.put(idx, out); n += 1
    print(f"恒等重编码 {n} 句，用到 PRG bank {TEXT_BANK0}..{W.bank}")

def zh_text(rom, code, sym):
    """正式汉化：译文填回原版骨架，新字形渲染进字库页，说话人名字块换成中文。"""
    import text as TX, zh as ZH, font as F
    T = TX.Text(); tr = ZH.load()
    # 说话人块：同名的块共用一个名字串模板，但每个块的参数（说话人号/颜色）不同 -> 每块一槽不够用，
    # 所以槽里只放「字符部分」相同的内容，按 (名字, 列数, 参数) 去重
    names = {}
    for b in range(0x20, 0x80):
        info = TX.block_info(T, b)
        if info["kind"] != "cmd": continue
        jp = ZH.speaker_name(info)
        if jp: names[b] = (ZH.NAMES[jp], info)
    E = ZH.Encoder(T, tr, extra="".join(n for n, _ in names.values()))
    for ch, (pg, t) in E.code.items():
        assert F.has(ch), f"字体缺字 {ch!r}"
        set_glyph(rom, pg, t, F.tile(ch))
    # 名字槽
    slots = {}; idx_o = sym["name_idx"] - 0x6000 + RAM_LOAD; dat_o = sym["name_dat"] - 0x6000 + RAM_LOAD
    for b, (cn, info) in sorted(names.items()):
        cols = sum(1 for c in info["chars"] if c not in (0x0E, 0x0F))
        pad = cols - len(cn) - 1; assert pad >= 0, (hex(b), cn)
        lead = pad // 2; chars = [0xFE]*lead
        for ch in cn:
            pg, t = E.code[ch]; chars += [MARK_LO + pg - 1, t]
        chars += [0xFE]*(pad - lead) + [0x11]
        buf = bytes([0x80 | len(chars)] + chars + [0x00, info["cmd"]]) + bytes(info["rest"])
        assert len(buf) <= 24 and len(buf) < 32
        if buf not in slots:
            slots[buf] = len(slots); assert len(slots) <= 24, "名字槽不够"
            o = dat_o + slots[buf]*32; code[o] = len(buf); code[o+1:o+1+len(buf)] = buf
        code[idx_o + b] = slots[buf] + 1
    W = TextWriter(rom, T)
    for i in sorted(E.plan): W.put(i, E.bytes_for(i))
    print(f"汉化 {len(E.plan)} 句，新字形 {len(E.code)} 个（{max(p for p, _ in E.code.values())} 页），"
          f"名字块 {len(names)} 个/{len(slots)} 槽，PRG bank {TEXT_BANK0}..{W.bank}，告警 {len(E.warn)}")
    return E

RAM_LOAD = 0                          # RAMCODE 段在 bank 镜像里的偏移（assemble 后填）

def build(out, stage=99, mode="identity"):
    rom = Rom()
    code, sym = assemble(); code = bytearray(code)
    global RAM_LOAD; RAM_LOAD = sym["__RAMCODE_LOAD__"] - 0xA000
    # 复位末尾转去引导段（bank 64 @ $A000）
    rom.patch(63, 0xE9BB, [0xA9, 0xC0, 0x8D, 0x15, 0x51, 0x4C, 0x00, 0xA0],
                          [0xA9, 0xC0, 0x8D, 0x17, 0x40, 0x4C, 0x12, 0xEC])
    assert sym["boot"] == 0xA000
    n = relocate_exram(rom)
    print(f"ExRAM 重定位 {n} 处")
    if stage >= 2: exattr_hooks(rom, sym)
    if stage >= 3:
        text_hooks(rom, sym); font_pages(rom)
        if mode == "zh": zh_text(rom, code, sym)
        else: identity_text(rom, stress=(mode == "stress"))
    rom.prg[NEW_CODE_BANK*0x2000:(NEW_CODE_BANK+1)*0x2000] = code
    rom.save(out)
    print("->", out)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(BUILD, "msg.nes"))
    ap.add_argument("--stage", type=int, default=99)
    ap.add_argument("--mode", default="identity", choices=["identity", "stress", "zh"])
    a = ap.parse_args()
    build(a.out, a.stage, a.mode)
