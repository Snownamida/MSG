#!/usr/bin/env python3
"""把译文（translation/struct_full.tsv）编码成游戏里的句子数据。原理见 docs/HACK.md 第 3.5 节。

译文每行是「行号<TAB>内容」，内容里除了文字还有这些记号：
  ~HEX~   带操作数的命令块（块号 + 操作数，十六进制），如停顿、变色
  /       换行（块 $02）
  {sHH}   不显示字符的命令块 HH
  {gHH}   只显示空格的说话人块 HH（续行缩进）
  名字 「…」   说话人和引号，对应原版的说话人块（带颜色、头像参数）和引号块

编码办法：译文和原版句子都按上面前四种「结构记号」切成段，两边的记号序列必须一模一样；
然后逐段把译文文字填回原版句子。段内的 「 和 」 按出现顺序对应原版的说话人块 / 引号块，
块号照抄原版——同一个说话人有好几个变体块，参数各不相同。

    python3 tools/zh.py          编码统计与告警（改了译文先跑这个）
    python3 tools/zh.py width    列出「译文最长行比原文最长行还长」的句子
"""
import os, re, sys, unicodedata
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from text import Text, skeleton, block_info, NSENT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TSV = os.path.join(ROOT, "translation", "struct_full.tsv")

# ---- 字的编码方式（build.py 把这几个数同时传给 ram.s） ----
NPAGES = 12                    # 字库页数（第 1..NPAGES 页；第 0 页是原字库）
MARK_LO = 0xF0                 # 页标记 tile 码：MARK_LO+p-1 表示第 p 页
VBLK = 0x0C                    # 虚拟字块：块号高字节 VBLK = 第 0 页 / 原样字节，VBLK+p = 第 p 页
SLOT_LO, SLOT_HI = 0x20, 0xEF  # 每页里能放新字形的 tile 码范围；其余码位各页都和第 0 页相同
PER_PAGE = SLOT_HI - SLOT_LO + 1

# ---- 第 0 页（原字库）里现成的字：tile 码 = 下标 ----
BASE = ("(00) (01) (02) (03) (04) ！ ‼ ？ ⁉ (冒汗) % / ー ‥ ゛ ゜ . 「 」 “ ” (特1) (特2) | (特3) (爱心) ★ (音符) "
        "方 本 名 明 0 1 2 3 4 5 6 7 8 9 A B C D E F G H I J K L M N O P Q R S T U V W X Y Z "
        "ァ ィ ェ ォ ッ ャ ュ ョ っ ゃ ゅ ょ あ い う え お か き く け こ さ し す せ そ た ち つ て と な に ぬ ね の は ひ ふ "
        "へ ほ ま み む め も や ゆ よ ら り る れ ろ わ を ん 目 夜 ア イ ウ エ オ カ キ ク ケ コ サ シ ス セ ソ タ チ ツ テ ト ナ ニ "
        "ヌ ネ ノ ハ ヒ フ ヘ ホ マ ミ ム メ モ ヤ ユ ヨ ラ リ ル レ ロ ワ ヲ ン").split()
# 译文里的字 -> 第 0 页 tile。汉字不在其中：一律用新字库的字形，风格才统一。
BASE_CODE = {c: i for i, c in enumerate(BASE) if not c.startswith("(0") and c not in "方本名明目夜"}
BASE_CODE.update({" ": 0xFE, "　": 0xFE, "!": 0x05, "?": 0x07, "—": 0x0C, "―": 0x0C, "…": 0x0D, "．": 0x10, "％": 0x0A})
ICONS = sorted([c for c in BASE_CODE if c.startswith("(")], key=len, reverse=True)      # (爱心) 这类图标记号
JP = dict(enumerate(BASE)); JP.update({0x7F: "夜", 0xD9: "小", 0xCF: "子", 0xEA: "忠"})     # 认说话人名字用
NAMES = {"忠": "忠", "エリナ": "艾莉娜", "あずさ": "梓", "チャーミー": "查米", "ゲン": "阿源", "シルキーヌ": "希尔琪奴",
         "キャティ": "凯蒂", "エンカイ": "恩凯", "やよい": "弥生", "ウェイトレス": "女服务员", "ジフ": "吉夫", "小夜子": "小夜子"}

# 密语：各存档点教给玩家的假名短句（译文第 3–14 行是带引号的展示版，第 25–40 行是密语本体）。
# CONTINUE 屏只能输入假名，所以这些句保留原文不译。（第 154 行的译文里密语也写成了假名。）
KEEP_ORIG = {n - 1 for n in list(range(3, 15)) + list(range(25, 41))}

TOK = re.compile(r"~([0-9A-Fa-f]+)~|\{([sg])([0-9A-Fa-f]{2})\}|(/)")

def load(path=TSV):
    """-> {句子序号(从 0 数): 译文}。文件行号从 1 数，所以减 1。"""
    tr = {}
    for l in open(path, encoding="utf-8"):
        l = l.rstrip("\n")
        if "\t" not in l or l.startswith("#"): continue
        n, s = l.split("\t", 1)
        if n.strip().isdigit(): tr[int(n) - 1] = s
    return tr

def classify(blk, ops, info):
    """原版句子里的一个块 -> ('S', 结构记号) 或 ('T', 块号, info)（文字性的块）"""
    if info["kind"] == "text": return ("T", blk, info)
    if info["nops"]: return ("S", "~" + bytes([blk]).hex().upper() + ops.hex().upper() + "~")
    if blk == 0x02: return ("S", "/")
    if not info["chars"]: return ("S", "{s%02X}" % blk)
    if all(c == 0xFE for c in info["chars"]): return ("S", "{g%02X}" % blk)
    return ("T", blk, info)

def split_orig(sk):
    """原版句子 -> (结构记号列表, 段列表)。段 = 两个记号之间的文字性块，段数 = 记号数 + 1"""
    toks, segs = [], [[]]
    for it in sk:
        c = classify(*it)
        if c[0] == "S": toks.append(c[1]); segs.append([])
        else: segs[-1].append(c[1:])
    return toks, segs

def split_tr(s):
    """译文 -> (结构记号列表, 段列表)。段 = 两个记号之间的文字"""
    toks, segs, pos = [], [], 0
    for m in TOK.finditer(s):
        segs.append(s[pos:m.start()]); pos = m.end()
        if m.group(1): toks.append("~" + m.group(1).upper() + "~")
        elif m.group(4): toks.append("/")
        else: toks.append("{%s%s}" % (m.group(2), m.group(3).upper()))
    segs.append(s[pos:])
    return toks, segs

def units(s):
    """文字 -> 显示单元列表：图标记号算一个单元，全角字母数字转半角"""
    out, i = [], 0
    while i < len(s):
        for ic in ICONS:
            if s.startswith(ic, i): out.append(ic); i += len(ic); break
        else:
            ch = s[i]; i += 1
            if 0xFF01 <= ord(ch) <= 0xFF5E and ch not in "！？％．": ch = chr(ord(ch) - 0xFEE0)
            out.append(ch)
    return out

def speaker_name(info):
    """说话人块里的日文名字；没有名字（只有 「、或是 ♥★♪ 这类匿名说话人）返回 None"""
    jp, mark = "", ""
    for c in info["chars"]:
        if c in (0x0E, 0x0F): mark = "゙" if c == 0x0E else "゚"; continue
        if c in (0xFE, 0x11): continue
        jp += unicodedata.normalize("NFC", JP.get(c, "?") + mark); mark = ""
    return jp if jp in NAMES else None

class Encoder:
    """读入全部译文，给每个新字分配 (页, tile)，并能给出每句的新块串。

    plan[i]  句子 i 的编码计划：[('k', 块号, 操作数) 原版的块照抄 | ('b', tile) 第 0 页的字
                                | ('g', 字) 新字库的字 | ('o', info) 原版字块原样保留]
    code[字] (页, tile)
    warn     [(句子序号, 说明)]
    """
    def __init__(self, T, tr, extra=""):
        self.T, self.tr = T, tr
        self.warn = []; self.plan = {}
        self.freq = {c: 10**6 for c in extra}        # extra：名字用字，保证排在最前面
        for i in range(NSENT):
            sk = skeleton(T, i)
            if sk: self.plan[i] = self._sentence(i, sk)
        chars = sorted(self.freq, key=lambda c: -self.freq[c])      # 常用字在前
        assert len(chars) <= NPAGES * PER_PAGE, f"字数 {len(chars)} 超出字库页容量"
        self.code = {c: (1 + k // PER_PAGE, SLOT_LO + k % PER_PAGE) for k, c in enumerate(chars)}

    def _glyphs(self, s):
        out = []
        for u in units(s):
            if u in BASE_CODE: out.append(("b", BASE_CODE[u])); continue
            d = unicodedata.normalize("NFD", u)
            if len(d) == 2 and d[0] in BASE_CODE and d[1] in "゙゚":     # 浊音 / 半浊音假名 = 标记 + 假名
                out += [("b", 0x0E if d[1] == "゙" else 0x0F), ("b", BASE_CODE[d[0]])]; continue
            self.freq[u] = self.freq.get(u, 0) + 1
            out.append(("g", u))
        return out

    def _sentence(self, i, sk):
        keep = [("k", blk, ops) if info["kind"] == "cmd" else ("o", info) for blk, ops, info in sk]
        if i in KEEP_ORIG: return keep
        if i not in self.tr: self.warn.append((i, "无译文")); return keep
        ot, osg = split_orig(sk); tt, tsg = split_tr(self.tr[i])
        if ot != tt: self.warn.append((i, "结构记号不一致")); return keep
        structs = (("k", blk, ops) for blk, ops, info in sk if classify(blk, ops, info)[0] == "S")
        out = []
        for k, (a, b) in enumerate(zip(osg, tsg)):
            if k: out.append(next(structs))
            if any(blk == 0x0D for blk, info in a):          # 输入栏的占位符（ーーー）：整段照搬原版
                out += [("k", blk, b"") if info["kind"] == "cmd" else ("o", info) for blk, info in a]
                continue
            opens = [(blk, info) for blk, info in a if info["kind"] == "cmd" and 0x11 in info["chars"]]
            closes = [blk for blk, info in a if blk == 0x09]
            pend = ""
            for ch in b:
                if ch == "「" and opens:
                    blk, info = opens.pop(0); jp = speaker_name(info)
                    # 说话人块自己会显示名字，所以把译文里 「 前面的名字（或匿名符号）去掉
                    names = [NAMES[jp]] if jp else [JP[c] for c in info["chars"] if c in (0x19, 0x1A, 0x1B)]
                    for nm in names:
                        m = re.search(r"\s*" + re.escape(nm) + r"\s*$", pend)
                        if m: pend = pend[:m.start()]; break
                    else:
                        if names or not all(c == 0x11 for c in info["chars"]): pend = pend.rstrip(" 　")
                    out += self._glyphs(pend); pend = ""; out.append(("k", blk, b""))
                elif ch == "」" and closes:
                    out += self._glyphs(pend); pend = ""; out.append(("k", closes.pop(0), b""))
                else: pend += ch
            out += self._glyphs(pend)
            if opens or closes:                              # 译文少了引号：把原版的块补在段尾，并告警
                self.warn.append((i, f"引号数不符：原版多出 「x{len(opens)} 」x{len(closes)}"))
                out += [("k", blk, b"") for blk, _ in opens] + [("k", blk, b"") for blk in closes]
        return out

    def bytes_for(self, i):
        """句子 i 的新块串（不含结尾的 0）"""
        out = []
        for it in self.plan[i]:
            if it[0] == "k": out += ([it[1]] if it[1] < 0x80 else [0x80 | it[1] >> 8, it[1] & 0xFF]) + list(it[2])
            elif it[0] == "b": out += [0x80 | VBLK, it[1]]
            elif it[0] == "g": p, t = self.code[it[1]]; out += [0x80 | (VBLK + p), t]
            else:
                for c in it[1]["chars"]:
                    assert not (MARK_LO <= c < MARK_LO + NPAGES), f"句 {i+1}：保留的原文里有被页标记占用的汉字码 ${c:02X}"
                    out += [0x80 | VBLK, c]
        return out

    def line_widths(self, i):
        """-> (原文各行列数, 译文各行列数)。只按换行块和清屏块切行，是个粗略估计：
        引擎还会自动折行、说话人块会另起一行，这里都没算。"""
        def cols(info): return sum(1 for c in info["chars"] if c not in (0x0E, 0x0F))
        def walk(items):
            w = [0]
            for it in items:
                if it[0] == "k":
                    if it[1] in (0x02, 0x06, 0x52): w.append(0); continue
                    info = block_info(self.T, it[1])
                    if info["kind"] == "cmd": w[-1] += cols(info)
                elif it[0] == "b": w[-1] += 0 if it[1] in (0x0E, 0x0F) else 1
                elif it[0] == "g": w[-1] += 1
                else: w[-1] += cols(it[1])
            return w
        orig = [("k", blk, ops) if info["kind"] == "cmd" else ("o", info) for blk, ops, info in skeleton(self.T, i)]
        return walk(orig), walk(self.plan[i])

if __name__ == "__main__":
    E = Encoder(Text(), load())
    if sys.argv[1:] == ["width"]:
        worse = [(i + 1, max(a), max(b)) for i in sorted(E.plan) for a, b in [E.line_widths(i)] if max(b) > max(a)]
        print(f"译文最长行超过原文最长行的句子：{len(worse)} / {len(E.plan)}（粗略估计，超过 28 列的值得实际看一眼）")
        for n, a, b in worse: print(f"  第 {n} 行：原文 {a} 列 -> 译文 {b} 列")
    else:
        pages = max(p for p, _ in E.code.values())
        print(f"句子 {len(E.plan)}，新字形 {len(E.code)} 个，占 {pages} 页（上限 {NPAGES} 页 / {NPAGES * PER_PAGE} 字）")
        print("其中不是汉字的：", "".join(sorted(c for c in E.code if not ("一" <= c <= "鿿"))))
        print(f"告警 {len(E.warn)} 条")
        for i, w in E.warn: print(f"  第 {i+1} 行：{w}")
