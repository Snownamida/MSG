#!/usr/bin/env python3
"""由原版 ROM 构建汉化 ROM。原理见 docs/HACK.md。

    python3 hack/build.py                    中文版 -> build/zh.nes
    python3 hack/build.py --mode identity    恒等版：原文按新编码重写一遍，画面应与原版逐像素一致（回归用）
    python3 hack/build.py --mode stress      压力恒等版：同上，但每个字都强制走字库页
    python3 hack/build.py --stage 1          只做第一步（扩容 + 工作内存搬家），查「漏网访问」用
    python3 hack/build.py --stage 2          做到第二步（再加扩展属性渲染，文本不动）

三步分别对应 docs/HACK.md 的 3.3 / 3.4 / 3.5 节。
"""
import os, sys, subprocess, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import codemap, text, zh, font
from d6502 import ORIG
from zh import NPAGES, MARK_LO, VBLK, SLOT_LO, SLOT_HI

HACK = os.path.join(ROOT, "hack")
BUILD = os.path.join(ROOT, "build")

PRG_BANKS, CHR_BANKS = 128, 256       # 8KB 的 PRG bank 数 / 4KB 的 CHR bank 数：各 1MB，MMC5 的上限
CODE_BANK = 64                        # 引导段 + 卡带 RAM 代码的镜像
TEXT_BANK = 65                        # 新的句子数据从这个 bank 起
FONT_BANK = 128                       # 字库第 0 页所在的 CHR bank；第 p 页 = FONT_BANK + p
RAM_ORG = 0x6000                      # 卡带 RAM 代码的运行地址
NOP = 0xEA

def jmp(a): return [0x4C, a & 255, a >> 8]
def jsr(a): return [0x20, a & 255, a >> 8]
def rel(frm, to):
    """位于 frm 的 2 字节分支指令跳到 to 的偏移量"""
    d = to - (frm + 2); assert -128 <= d <= 127; return d & 0xFF

class Rom:
    """原版 ROM 扩容后的可改写镜像"""
    def __init__(self, path=ORIG):
        d = open(path, "rb").read()
        self.hdr = bytearray(d[:16])
        self.prg = bytearray(d[16:16+0x80000]) + bytearray(b"\xFF" * 0x80000)
        self.chr = bytearray(d[16+0x80000:]) + bytearray(0x80000)
        assert len(self.prg) == PRG_BANKS*0x2000 and len(self.chr) == CHR_BANKS*0x1000

    def patch(self, bank, cpu, new, old):
        """在 (PRG bank, CPU 地址) 处写入 new；old 是那里原来应有的字节，不符就报错（防止补错地方）"""
        o = bank*0x2000 + (cpu & 0x1FFF)
        assert bytes(self.prg[o:o+len(old)]) == bytes(old), \
            f"补丁点 {bank}:${cpu:04X} 的原字节不符：{self.prg[o:o+len(old)].hex()} != {bytes(old).hex()}"
        self.prg[o:o+len(new)] = bytes(new)

    def tile(self, page, t):
        """字库第 page 页第 t 个 tile 在 CHR 里的切片"""
        o = (FONT_BANK + page)*0x1000 + t*16
        return slice(o, o + 16)

    def save(self, path):
        # 上电时 MMC5 把最后一个 PRG bank 映射到 $E000，复位向量从那里读，所以它必须是 bank 63 的副本
        self.prg[127*0x2000:] = self.prg[63*0x2000:64*0x2000]
        self.hdr[4] = PRG_BANKS // 2; self.hdr[5] = CHR_BANKS // 2
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        open(path, "wb").write(bytes(self.hdr) + bytes(self.prg) + bytes(self.chr))

def assemble():
    """汇编 ram.s -> (bank 64 的 8KB 镜像, 符号表)。字的编码常数从这里传给汇编器，只在 tools/zh.py 定义一次。"""
    os.makedirs(BUILD, exist_ok=True)
    p = lambda name: os.path.join(BUILD, name)
    defs = [f"-D{k}={v}" for k, v in dict(NPAGES=NPAGES, MARK_LO=MARK_LO, VBLK=VBLK).items()]
    subprocess.run(["ca65", "-g", *defs, "-o", p("ram.o"), os.path.join(HACK, "ram.s")], check=True)
    subprocess.run(["ld65", "-C", os.path.join(HACK, "msg.cfg"), "-o", p("ram.bin"), "-m", p("ram.map"),
                    "-Ln", p("ram.lbl"), p("ram.o")], check=True)
    sym = {}
    for ln in open(p("ram.lbl")):
        _, addr, name = ln.split(); sym[name.lstrip(".")] = int(addr, 16)
    return bytearray(open(p("ram.bin"), "rb").read()), sym

# ------------------------------------------------------------------ 第一步
def boot_and_relocate(rom, sym):
    """复位流程末尾转去引导段；原版放在 ExRAM 的工作内存整体搬到卡带 RAM。"""
    assert sym["boot"] == 0xA000
    # 原：LDA #$C0 / STA $4017 / JMP $EC12   改：LDA #$C0 / STA $5115（bank 64 -> $A000）/ JMP $A000
    rom.patch(63, 0xE9BB, [0xA9, 0xC0, 0x8D, 0x15, 0x51, 0x4C, 0x00, 0xA0],
                          [0xA9, 0xC0, 0x8D, 0x17, 0x40, 0x4C, 0x12, 0xEC])
    sites = codemap.exram_sites()
    for bank, cpu, operand in sites:              # 绝对寻址的 $5B00-$5FFF -> $7B00-$7FFF：操作数高字节 +$20
        o = bank*0x2000 + (cpu & 0x1FFF)
        assert rom.prg[o+1] | rom.prg[o+2] << 8 == operand
        rom.prg[o+2] += 0x20
    rom.patch(61, 0x8B21, [0xA9, 0x7D], [0xA9, 0x5D])     # 唯一一处用立即数拼出来的指针：$5D24 -> $7D24
    print(f"工作内存搬家：改了 {len(sites) + 1} 处")

# ------------------------------------------------------------------ 第二步
def render_hooks(rom, sym):
    """NMI、分屏 IRQ、三条写屏路径的钩子。各钩子做什么见 ram.s。"""
    rom.patch(63, 0xE9C3, jmp(sym["nmi_entry"]) + [NOP]*3, [0x85, 0xB3, 0x86, 0xB5, 0x84, 0xB4])
    rom.patch(63, 0xEBBB, jmp(sym["nmi_tail"]), [0xEE, 0x4C, 0x04])
    # 下面三处替换的是原版的延时循环，钩子里的周期数与原版严格相等
    rom.patch(63, 0xF986, jsr(sym["irq_d4"]) + [NOP]*2, [0xA0, 0x04, 0x20, 0xD7, 0xFF])
    rom.patch(63, 0xF999, jsr(sym["irq_d7"]) + [NOP]*2, [0xA0, 0x07, 0x20, 0xD7, 0xFF])
    rom.patch(63, 0xFF8D, [0xAC, 0x35, 0x06] + jsr(sym["irq_mode"]) + [NOP]*2,
                          [0xA0, 0x03, 0x20, 0xD5, 0xFF, 0xAC, 0x35, 0x06])
    rom.patch(63, 0xE5C4, jsr(sym["w2_wrap"]), [0x20, 0xE5, 0xE6])
    rom.patch(63, 0xE69D, jsr(sym["w2_wrap"]), [0x20, 0xE5, 0xE6])
    rom.patch(63, 0xE384, jmp(sym["w3_row"]), [0xAE, 0x26, 0x06])
    for p in range(NPAGES + 1):                   # 字库页先全部填成原字库，保证画面不变
        rom.chr[(FONT_BANK+p)*0x1000:(FONT_BANK+p+1)*0x1000] = rom.chr[0:0x1000]

# ------------------------------------------------------------------ 第三步
def text_hooks(rom, sym):
    """排版例程认页标记；对话框的标记影子改成数组；取块走钩子（虚拟字块、中文名字）。"""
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
    """第 0 页 = 原字库去掉页标记那几个码位的字形；第 1..N 页先整页复制第 0 页。"""
    blank = bytes(rom.chr[0xFE*16:0xFE*16+16])
    rom.chr[rom.tile(0, 0).start:rom.tile(1, 0).start] = rom.chr[0:0x1000]
    for t in range(MARK_LO, MARK_LO + NPAGES):
        rom.chr[rom.tile(0, t)] = blank
        # 原 bank 0 里也要抹掉：分屏 IRQ 重新打开渲染后的第一条扫描线，MMC5 头 3 格取不到扩展属性，
        # 会按普通模式从 bank 0 取 tile，那里的页标记不抹掉就会闪出半行原来的汉字
        rom.chr[t*16:t*16+16] = blank
    page0 = bytes(rom.chr[rom.tile(0, 0).start:rom.tile(1, 0).start])
    for p in range(1, NPAGES + 1):
        rom.chr[rom.tile(p, 0).start:rom.tile(p, 0).start + 0x1000] = page0

class SentenceWriter:
    """把新的块串依次写进 TEXT_BANK 起的 PRG bank，并改写库1 里该句的指针"""
    def __init__(self, rom, T):
        self.rom, self.T = rom, T; self.bank = TEXT_BANK; self.pos = 0
    def put(self, idx, data):
        data = bytes(data) + b"\x00"
        if self.pos + len(data) > 0x2000: self.bank += 1; self.pos = 0     # 块串不能跨 bank
        assert self.bank < 127
        o = self.bank*0x2000 + self.pos
        self.rom.prg[o:o+len(data)] = data
        _, e = self.T.entry(1, idx)
        self.rom.prg[e:e+3] = bytes([self.bank, self.pos & 0xFF, self.pos >> 8])
        self.pos += len(data)

def identity_text(rom, stress):
    """恒等版：每句的文字不变，只是改用虚拟字块重新编码。
    原文里正好占着页标记码位的 12 个汉字挪到第 1 页；压力模式下其余的字也都分散到各页。"""
    T = text.Text()
    for k in range(NPAGES):
        rom.chr[rom.tile(1, SLOT_LO + k)] = rom.chr[(MARK_LO+k)*16:(MARK_LO+k)*16+16]
    W = SentenceWriter(rom, T); n = 0
    for idx in range(text.NSENT):
        sk = text.skeleton(T, idx)
        if not sk and T.ptr(1, idx) is None: continue
        out = []; after_mark = False              # 前一个字节是浊点标记时，这个字必须留在第 0 页
        for blk, ops, info in sk:
            if info["kind"] == "cmd":
                out += ([blk] if blk < 0x80 else [0x80 | blk >> 8, blk & 0xFF]) + list(ops)
                continue
            for b in info["chars"]:
                if MARK_LO <= b < MARK_LO + NPAGES: out += [0x80 | (VBLK+1), SLOT_LO + b - MARK_LO]
                elif stress and not after_mark and SLOT_LO + NPAGES <= b <= SLOT_HI:
                    out += [0x80 | (VBLK + 1 + b % NPAGES), b]      # 各页这个码位都还是原字形
                else: out += [0x80 | VBLK, b]
                after_mark = b in (0x0E, 0x0F)
        W.put(idx, out); n += 1
    print(f"恒等重编码 {n} 句，用到 PRG bank {TEXT_BANK}..{W.bank}")

def zh_text(rom, code, sym):
    """中文版：译文编码进句子数据，新字形画进字库页，说话人名字换成中文。"""
    T = text.Text()
    # 带名字的说话人块 -> 中文名
    names = {}
    for b in range(0x20, 0x80):
        info = text.block_info(T, b)
        jp = zh.speaker_name(info) if info["kind"] == "cmd" else None
        if jp: names[b] = (zh.NAMES[jp], info)
    E = zh.Encoder(T, zh.load(), extra="".join(cn for cn, _ in names.values()))
    for ch, (page, t) in E.code.items():
        assert font.has(ch), f"字体里没有这个字：{ch!r}"
        rom.chr[rom.tile(page, t)] = font.tile(ch)
    # 中文名字串放进 RAM 代码镜像里的名字槽（每槽 32 字节：[长度][串]；内容相同的块共用一槽）
    ram = sym["__RAMCODE_LOAD__"] - 0xA000 - RAM_ORG          # RAM 地址 -> 镜像内偏移
    slots = {}
    for b, (cn, info) in sorted(names.items()):
        cols = sum(1 for c in info["chars"] if c not in (0x0E, 0x0F))     # 原名字块占几列
        pad = cols - len(cn) - 1; assert pad >= 0, (hex(b), cn)           # 列数不变：名字居中，「 留在最后一列
        chars = [0xFE] * (pad // 2)
        for ch in cn:
            page, t = E.code[ch]; chars += [MARK_LO + page - 1, t]
        chars += [0xFE] * (pad - pad // 2) + [0x11]
        buf = bytes([0x80 | len(chars)] + chars + [0x00, info["cmd"]]) + bytes(info["rest"])
        assert len(buf) <= 24                                             # 引擎的块缓冲只有 24 字节
        if buf not in slots:
            slots[buf] = len(slots); assert len(slots) <= 24, "名字槽不够"
            o = sym["name_dat"] + ram + slots[buf]*32
            code[o] = len(buf); code[o+1:o+1+len(buf)] = buf
        code[sym["name_idx"] + ram + b] = slots[buf] + 1
    W = SentenceWriter(rom, T)
    for i in sorted(E.plan): W.put(i, E.bytes_for(i))
    print(f"汉化 {len(E.plan)} 句，新字形 {len(E.code)} 个（{max(p for p, _ in E.code.values())} 页），"
          f"名字块 {len(names)} 个/{len(slots)} 槽，PRG bank {TEXT_BANK}..{W.bank}，告警 {len(E.warn)}")

def build(out, mode="zh", stage=3):
    rom = Rom()
    code, sym = assemble()
    boot_and_relocate(rom, sym)
    if stage >= 2: render_hooks(rom, sym)
    if stage >= 3:
        text_hooks(rom, sym); font_pages(rom)
        if mode == "zh": zh_text(rom, code, sym)
        else: identity_text(rom, stress=(mode == "stress"))
    rom.prg[CODE_BANK*0x2000:(CODE_BANK+1)*0x2000] = code
    rom.save(out)
    print("->", out)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", default="zh", choices=["zh", "identity", "stress"])
    ap.add_argument("--stage", type=int, default=3, choices=[1, 2, 3])
    ap.add_argument("--out", help="输出路径，默认 build/<mode>.nes（--stage 1/2 时为 build/stage<N>.nes）")
    a = ap.parse_args()
    out = a.out or os.path.join(BUILD, f"stage{a.stage}.nes" if a.stage < 3 else f"{a.mode}.nes")
    build(out, a.mode, a.stage)
