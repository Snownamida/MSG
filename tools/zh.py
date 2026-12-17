#!/usr/bin/env python3
"""译文（translation/struct_full.tsv）与原版句子骨架的对齐。

译文的记号（沿用旧导出格式）：
  ~HEX~   带操作数的命令块（块号+操作数的十六进制）
  /       块 $02（换行）
  {sHH}   无字符的命令块      {gHH}  字符全是空格的说话人块（缩进/空隙）
  其余    文字。其中 「…」与说话人名字对应原版的「带字符的命令块」（说话人块带颜色/头像参数）
对齐办法：两边按结构记号切段，逐段把译文文字填回原版骨架；段内的 「/」 按出现顺序
对应原版的说话人块/引号块，从而保留原块号（同一说话人有多个变体块，参数不同）。
"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from text import Text, skeleton
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TSV = os.path.join(ROOT, "translation", "struct_full.tsv")
TOK = re.compile(r"~([0-9A-Fa-f]+)~|\{([sg])([0-9A-Fa-f]{2})\}|(/)")

def load(path=TSV):
    tr = {}
    for l in open(path, encoding="utf-8"):
        l = l.rstrip("\n")
        if "\t" not in l or l.startswith("#"): continue
        n, s = l.split("\t", 1)
        if n.strip().isdigit(): tr[int(n) - 1] = s          # 文件是 1 起句号，引擎是 0 起
    return tr

def classify(blk, ops, info):
    """-> ('S', 记号) 结构记号 | ('T', 块号, info) 文字性块"""
    if info["kind"] == "text": return ("T", blk, info)
    ch = info["chars"]
    if info["nops"]: return ("S", "~" + bytes([blk]).hex().upper() + ops.hex().upper() + "~")
    if blk == 0x02: return ("S", "/")
    if not ch: return ("S", "{s%02X}" % blk)
    if all(c == 0xFE for c in ch): return ("S", "{g%02X}" % blk)
    return ("T", blk, info)

def split_orig(sk):
    """-> (结构记号列表, 段列表)；段 = 文字性块列表，段数 = 记号数+1"""
    toks, segs = [], [[]]
    for it in sk:
        c = classify(*it)
        if c[0] == "S": toks.append(c[1]); segs.append([])
        else: segs[-1].append(c[1:])
    return toks, segs

def split_tr(s):
    toks, segs, pos = [], [], 0
    for m in TOK.finditer(s):
        segs.append(s[pos:m.start()]); pos = m.end()
        if m.group(1): toks.append("~" + m.group(1).upper() + "~")
        elif m.group(4): toks.append("/")
        else: toks.append("{%s%s}" % (m.group(2), m.group(3).upper()))
    segs.append(s[pos:])
    return toks, segs

if __name__ == "__main__":
    T = Text(); tr = load()
    from collections import Counter
    ok = bad = 0; st = Counter(); ex = []
    for i in range(2781):
        sk = skeleton(T, i)
        ot, osg = split_orig(sk); tt, tsg = split_tr(tr.get(i, ""))
        if ot != tt:
            bad += 1
            if len(ex) < 8: ex.append((i+1, ot[:12], tt[:12]))
            continue
        ok += 1
        for a, b in zip(osg, tsg):
            oq = sum(1 for blk, info in a if info["kind"] == "cmd" and 0x11 in info["chars"])
            oc = sum(1 for blk, info in a if blk == 0x09)
            st["open_eq" if oq == b.count("「") else "open_ne"] += 1
            st["close_eq" if oc == b.count("」") else "close_ne"] += 1
    print("结构记号一致", ok, "不一致", bad); print(st)
    for e in ex: print(e)


# ============================ 编码 ============================
import unicodedata
MARK_LO, VBLK, NPAGES, SLOT_LO, SLOT_HI = 0xF0, 0x0C, 12, 0x20, 0xEF
# 第 0 页（原字库）里能直接用的字：tile 码 = 下标
BASE = ("(00) (01) (02) (03) (04) ！ ‼ ？ ⁉ (冒汗) % / ー ‥ ゛ ゜ . 「 」 “ ” (特1) (特2) | (特3) (爱心) ★ (音符) "
        "方 本 名 明 0 1 2 3 4 5 6 7 8 9 A B C D E F G H I J K L M N O P Q R S T U V W X Y Z "
        "ァ ィ ェ ォ ッ ャ ュ ョ っ ゃ ゅ ょ あ い う え お か き く け こ さ し す せ そ た ち つ て と な に ぬ ね の は ひ ふ "
        "へ ほ ま み む め も や ゆ よ ら り る れ ろ わ を ん 目 夜 ア イ ウ エ オ カ キ ク ケ コ サ シ ス セ ソ タ チ ツ テ ト ナ ニ "
        "ヌ ネ ノ ハ ヒ フ ヘ ホ マ ミ ム メ モ ヤ ユ ヨ ラ リ ル レ ロ ワ ヲ ン").split()
BASE_CODE = {c: i for i, c in enumerate(BASE) if not c.startswith("(0")}
for c in "方本名明目夜": del BASE_CODE[c]            # 汉字一律用新字库的字形，风格统一
BASE_CODE.update({" ": 0xFE, "　": 0xFE, "!": 0x05, "?": 0x07, "—": 0x0C, "―": 0x0C, "…": 0x0D, "．": 0x10, "％": 0x0A})
ICONS = sorted([c for c in BASE_CODE if c.startswith("(")], key=len, reverse=True)
NAMES = {"忠": "忠", "エリナ": "艾莉娜", "あずさ": "梓", "チャーミー": "查米", "ゲン": "阿源", "シルキーヌ": "希尔琪奴",
         "キャティ": "凯蒂", "エンカイ": "恩凯", "やよい": "弥生", "ウェイトレス": "女服务员", "ジフ": "吉夫", "小夜子": "小夜子"}
JPFULL = dict(enumerate(BASE)); JPFULL.update({0x7F: "夜", 0xD9: "小", 0xCF: "子", 0xEA: "忠"})

# 密语：各存档点教给玩家的假名短句（句 3-14 带引号的展示版，句 25-40 是密语本体）。
# CONTINUE 屏只能输入假名，所以这些句必须保留原文——译成中文玩家就不知道该输什么了。
# （句 154 的译文里也把密语保留成了假名。）这里的数字是译文文件的 1 起行号。
KEEP_ORIG = {n - 1 for n in list(range(3, 15)) + list(range(25, 41))}

def norm(ch):
    o = ord(ch)
    if 0xFF01 <= o <= 0xFF5E and ch not in "！？％．": return chr(o - 0xFEE0)   # 全角字母数字 -> 半角
    return ch.upper() if ch.isascii() and ch.isalpha() and ch.upper() in BASE_CODE and False else ch

def units(s):
    """文字串 -> 显示单元列表（图标记号算一个单元）"""
    out, i = [], 0
    while i < len(s):
        for ic in ICONS:
            if s.startswith(ic, i): out.append(ic); i += len(ic); break
        else: out.append(norm(s[i])); i += 1
    return out

def speaker_name(info):
    """说话人块里的名字（日文），无名字（只有 「 或符号）返回 None"""
    jp, mark = "", ""
    for c in info["chars"]:
        if c in (0x0E, 0x0F): mark = "\u3099" if c == 0x0E else "\u309a"; continue
        if c in (0xFE, 0x11): continue
        jp += unicodedata.normalize("NFC", JPFULL.get(c, "?") + mark); mark = ""
    return jp if jp in NAMES else None

class Encoder:
    def __init__(self, T, tr, extra=""):
        self.T, self.tr = T, tr
        self.warn = []; self.plan = {}; self.freq = {c: 10**6 for c in extra}   # extra：名字用字，排最前
        for i in range(2781):
            sk = skeleton(T, i)
            if not sk: continue
            self.plan[i] = self._sentence(i, sk)
        chars = sorted(self.freq, key=lambda c: -self.freq[c])
        assert len(chars) <= NPAGES * (SLOT_HI - SLOT_LO + 1), f"字数 {len(chars)} 超出字库页容量"
        per = SLOT_HI - SLOT_LO + 1
        self.code = {c: (1 + k // per, SLOT_LO + k % per) for k, c in enumerate(chars)}

    def _glyphs(self, s):
        """文字 -> [('g', 字)]，并统计字频"""
        out = []
        for u in units(s):
            if u in BASE_CODE: out.append(("b", BASE_CODE[u])); continue
            d = unicodedata.normalize("NFD", u)
            if len(d) == 2 and d[0] in BASE_CODE and d[1] in "゙゚":     # 浊音/半浊音假名
                out.append(("b", 0x0E if d[1] == "゙" else 0x0F)); out.append(("b", BASE_CODE[d[0]])); continue
            self.freq[u] = self.freq.get(u, 0) + 1
            out.append(("g", u))
        return out

    def _sentence(self, i, sk):
        """-> [('k', 块号, 操作数) | ('b', tile) | ('g', 字) | ('o', 原块info)]"""
        ident = [("k", blk, ops) if info["kind"] == "cmd" else ("o", info) for blk, ops, info in sk]
        if i in KEEP_ORIG: return ident
        if i not in self.tr: self.warn.append((i, "无译文")); return ident
        ot, osg = split_orig(sk); tt, tsg = split_tr(self.tr[i])
        if ot != tt: self.warn.append((i, "结构记号不一致")); return ident
        out = []; st = iter(sk)
        def struct_item():                  # 取骨架里下一个结构块（原样保留）
            for blk, ops, info in st:
                if classify(blk, ops, info)[0] == "S": return ("k", blk, ops)
        for k, (a, b) in enumerate(zip(osg, tsg)):
            if k: out.append(struct_item())
            if any(blk == 0x0D for blk, info in a):          # 输入栏占位（ーーー）：整段照搬原版
                out += [("k", blk, b"") if info["kind"] == "cmd" else ("o", info) for blk, info in a]
                continue
            opens = [(blk, info) for blk, info in a if info["kind"] == "cmd" and 0x11 in info["chars"]]
            closes = [blk for blk, info in a if blk == 0x09]
            pend = ""
            for ch in b:
                if ch == "「" and opens:
                    blk, info = opens.pop(0); jp = speaker_name(info)
                    names = [NAMES[jp]] if jp else [JPFULL[c] for c in info["chars"] if c in (0x19, 0x1A, 0x1B)]
                    for nm in names:
                        m = re.search(r"\s*" + re.escape(nm) + r"\s*$", pend)
                        if m: pend = pend[:m.start()]; break
                    else:
                        if jp or names: pend = pend.rstrip(" 　")
                        elif all(c == 0x11 for c in info["chars"]): pass
                        else: pend = pend.rstrip(" 　")
                    out += self._glyphs(pend); pend = ""; out.append(("k", blk, b""))
                elif ch == "」" and closes:
                    out += self._glyphs(pend); pend = ""; out.append(("k", closes.pop(0), b""))
                else: pend += ch
            out += self._glyphs(pend)
            if opens or closes:
                self.warn.append((i, f"引号数不符：原版多出 「x{len(opens)} 」x{len(closes)}"))
                out += [("k", blk, b"") for blk, _ in opens] + [("k", blk, b"") for blk in closes]
        return out

    def bytes_for(self, i):
        """句子 i 的新块串（不含结尾 0）"""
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

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "enc":
    T = Text(); E = Encoder(T, load())
    print("句数", len(E.plan), "新字形", len(E.code), "告警", len(E.warn))
    from collections import Counter
    print(Counter(w for _, w in E.warn).most_common(8))
    print("非汉字的新字形:", "".join(sorted(c for c in E.code if not ("一" <= c <= "鿿"))))


# ============================ 行宽检查 ============================
def line_widths(E, i, T):
    """按换行块($02)切行，返回每行的列数（原版骨架 / 译文编码结果 各一份）。
    说话人块按其字符列数计；页标记、浊点不占列。"""
    def cols_of(info): return sum(1 for c in info["chars"] if c not in (0x0E, 0x0F))
    def walk(items):
        w = [0]
        for it in items:
            if it[0] == "k":
                if it[1] == 0x02: w.append(0); continue
                if it[1] in (0x06, 0x52): w.append(0); continue          # 清屏/等待后另起
                info = block_info(T, it[1])
                if info["kind"] == "cmd": w[-1] += cols_of(info)
            elif it[0] in ("b",): w[-1] += 0 if it[1] in (0x0E, 0x0F) else 1
            elif it[0] == "g": w[-1] += 1
            else: w[-1] += cols_of(it[1])
        return w
    orig = [("k", blk, ops) if info["kind"] == "cmd" else ("o", info) for blk, ops, info in skeleton(T, i)]
    return walk(orig), walk(E.plan[i])

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "width":
    from text import block_info
    T = Text(); tr = load(); E = Encoder(T, tr)
    from collections import Counter
    # 引擎会自动折行（说话人块另起一行、行满自动换行），所以这里不判绝对宽度，
    # 只找「译文某句的最长行比原文同句的最长行还长」的句子——那才是译文引入的排版风险。
    worse = []
    for i in sorted(E.plan):
        a, b = line_widths(E, i, T)
        if max(b) > max(a): worse.append((i+1, max(a), max(b)))
    print(f"译文最长行超过原文最长行的句子：{len(worse)} / {len(E.plan)}")
    for n, a, b in worse[:60]: print(f"  句 {n}: 原文 {a} 列 -> 译文 {b} 列")
