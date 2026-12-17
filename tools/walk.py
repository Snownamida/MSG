#!/usr/bin/env python3
"""自动游玩 + 监视：让游戏自己往下玩，同时盯着补丁有没有出问题。

玩法：看游戏内存判断现在是「等翻页」还是「菜单空闲」（判据见 docs/ENGINE.md 第 8 节）。
等翻页就翻；在菜单里就伪随机选一项，有子菜单就继续往下选。每个场景的选项被反复选到，
直到剧情推进。随机数种子固定，所以原版和汉化版会走出同一条路，可以直接对比。

    python3 tools/walk.py <rom> <标签> [--maxf 帧数] [--shots] [--leak pc|any|off] [--no-audit] [--save-scene 14]

结果在 build/walk/<标签>/：log.txt 和截图。log.txt 里值得看的行：
  SCENES / SENTENCES   到过的场景、显示过的句子序号（拿原版和汉化版的两份对比）
  LEAK    游戏代码访问了 ExRAM——工作内存搬家有漏网
  NOEX    某张 nametable 上有页标记，翻页那一刻它却没在用扩展属性显示（中文会显示成原字库的字）
  BADEX   ExRAM 里某格的页号，和「它上面那格是不是页标记」对不上
  STALL   等了 3000 帧既没有翻页提示也没有菜单（长过场会有几条，一直刷就是卡住了）
"""
import os, sys, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu import run, ROOT

LUA = r"""
local NT = emu.memType.nesNametableRam
local EX = emu.memType.nesMapperRam
local frame = 0

-- ---------- 监视 ----------
-- LEAKMODE "pc"  每次访问 ExRAM 都查 PC，排除补丁自己的代码。准，但补丁写 ExRAM 多的场面会把模拟拖得很慢
--          "any" 任何访问都算漏网。给 --stage 1 的构建用（那里补丁自己不碰 ExRAM），几乎没有开销
--          "off" 不监视
local leaks = {}; local nleak = 0
local function leak_cb(kind) return function(addr, val)
  if LEAKMODE == "any" then
    if frame < 5 then return end                 -- 引导段清零 ExRAM
    nleak = nleak + 1
    if nleak > 40 then return end
  end
  local pc = emu.getState()["cpu.pc"]
  if LEAKMODE == "pc" and ((pc >= 0x6000 and pc < 0x8000) or (pc >= 0xA000 and pc < 0xC000)) then return end
  local k = string.format("%s $%04X pc=%04X", kind, addr, pc)
  if not leaks[k] then leaks[k] = true; log("LEAK %s frame=%d scene=%02X", k, frame, rd(0x450)) end
end end
if HACKED and LEAKMODE ~= "off" then
  emu.addMemoryCallback(leak_cb("R"), emu.callbackType.read, 0x5C00, 0x5FFF)
  emu.addMemoryCallback(leak_cb("W"), emu.callbackType.write, 0x5C00, 0x5FFF)
end

local sents = {}; local nsent = 0; local cursent = -1
emu.addMemoryCallback(function()                -- 引擎查句子表的地方：$80/$81 = 句子序号
  cursent = rd(0x80) + rd(0x81) * 256
  if cursent < 2781 and not sents[cursent] then sents[cursent] = true; nsent = nsent + 1 end
end, emu.callbackType.exec, 0xEF9C, 0xEF9C)

local warned = {}
local function warn_once(key, detail)
  if warned[key] then return end
  warned[key] = true; log("%s frame=%d sent=%d %s", key, frame, cursent, detail); shot("W" .. frame)
end
local function audit()                          -- 翻页前核对：页标记、ExRAM、扩展属性开关三者是否一致
  if not AUDIT then return end
  local act, rb, top, m1 = rd(EX_ACT), rd(RB_ROW), rd(NT_TOP), rd(EXMODE + 1)
  for pg = (rd(0x450) == 0) and 0 or 1, 1 do    -- NT0 平时是 CG（里面的 $F0-$FB 不是页标记），场景 bank=0 时才是文字
    local marks, bad = 0, 0
    for i = 32, 959 do
      local up = emu.read(pg * 0x400 + i - 32, NT)
      if up >= MARK_LO and up < MARK_LO + NPAGES then
        marks = marks + 1
        if pg == act and rb >= 30 and emu.read(i, EX) % 64 ~= up - MARK_LO + 1 then bad = bad + 1 end
      end
    end
    if marks > 0 then
      local shown = pg == act and rb >= 30 and ((pg == 1 and m1 == 1) or top == pg)
      if not shown then
        warn_once(string.format("NOEX nt=%d scene=%02X layout=%02X/%02X", pg, rd(0x450), rd(0x44D), rd(0x44E)),
                  string.format("marks=%d act=%d rb=%d top=%02X m1=%d", marks, act, rb, top, m1))
      end
      if bad > 0 then warn_once(string.format("BADEX nt=%d scene=%02X", pg, rd(0x450)), string.format("bad=%d/%d", bad, marks)) end
    end
  end
end

-- ---------- 判断游戏状态、按键 ----------
local pad = {}
local inc_run = 0; local last17 = -1            -- $17 连续递增了多少帧
local function fa()                             -- 过一帧
  press(pad); coroutine.yield()
  local v = rd(0x17)
  if v == (last17 + 1) % 256 then inc_run = inc_run + 1 else inc_run = 0 end
  last17 = v
end
local function tap(b) pad = {[b] = true}; fa(); fa(); pad = {}; fa(); fa() end
local function prompt() local y = rd(0x0200); return rd(0x0201) == 0xFF and (y == 0xDF or y == 0xF0) end
local function menu_ready() return inc_run >= 12 end

local stall = 0; local npage = 0; local nshot = 0
local function page()                           -- 翻一页
  npage = npage + 1
  audit()
  if SHOTS then nshot = nshot + 1; shot(string.format("%05d_s%04d_%02X", nshot, cursent, rd(0x450))) end
  tap("a")
  local w = 0
  while prompt() and w < 30 do fa(); w = w + 1 end      -- 等这次提示消失，免得同一页按两次
end
local LETTERS = {"up", "right", "up", "right", "up", "a"}  -- 字母输入栏里乱输一串（输错三次游戏会给答案）
local function wait_menu()                      -- 一路翻页，直到菜单空闲。超时返回 false
  local w = 0
  while not menu_ready() do
    if prompt() then page(); w = 0
    else
      fa(); w = w + 1
      -- 既没提示也没菜单：可能是长过场，也可能停在字母输入栏。每 5 秒试着输一串
      if w % 300 == 0 then for _, b in ipairs(LETTERS) do tap(b); fa(); fa() end end
    end
    if w > 3000 then
      stall = stall + 1
      log("STALL frame=%d scene=%02X stall=%d $17=%02X $15=%02X", frame, rd(0x450), stall, rd(0x17), rd(0x15))
      shot("S" .. frame); return false
    end
  end
  stall = 0; return true
end
local function menu_tap(b) wait_menu(); tap(b); for _ = 1, 3 do fa() end end

-- ---------- 选菜单 ----------
local seed = 20261217
local function rnd(n) seed = (seed * 1103515245 + 12345) % 2147483648; return math.floor(seed / 65536) % n end
local hidden = {}
local function menu_size()                      -- 按「下」直到光标回到原位，数出有几项
  local start = rd(0x2C); local n = 0
  repeat menu_tap("down"); wait_menu(); n = n + 1 until rd(0x2C) == start or n > 9
  return n
end
local function pick_once()
  if not wait_menu() then return end
  local sc = rd(0x450); local path = ""
  while true do
    -- 伪随机选，不轮流：同一个场景号下可能有多个视角共用菜单结构，轮流会让某个视角永远轮不到某些子项
    local idx = rnd(menu_size())
    if sc == 0 then idx = 0 end                 -- 场景 00 是「再叫醒 / 就这么睡」：选睡就得输密语才能继续，所以总选第 1 项
    local t = 0
    while rd(0x2C) ~= idx and t < 12 do menu_tap("down"); wait_menu(); t = t + 1 end
    local depth = rd(0x21); local p0 = npage
    log("PICK scene=%02X %s%d frame=%d", sc, path, idx, frame)
    tap("a"); for _ = 1, 20 do fa() end
    if not wait_menu() then return end
    if rd(0x450) ~= sc then return end
    if rd(0x21) > depth then path = path .. idx .. "."      -- 进了子菜单，接着选
    elseif npage == p0 then
      -- 没出对话、层数也没变：是不走 $2C/$21 的那种列表。每次往下多挪一格再选
      local key = sc .. "/" .. path .. idx; local k = hidden[key] or 0; hidden[key] = k + 1
      for _ = 1, k % 4 do menu_tap("down") end
      menu_tap("a"); for _ = 1, 20 do fa() end
      wait_menu(); break
    else break end
  end
  local t = 0                                   -- 退回顶层菜单
  while rd(0x21) > 0 and t < 6 do wait_menu(); tap("b"); for _ = 1, 8 do fa() end; t = t + 1 end
end

-- ---------- 主流程 ----------
local done = false
local co = coroutine.create(function()
  for k = 1, 60 do tap(k % 2 == 0 and "a" or "start"); for _ = 1, 8 do fa() end end     -- 跳过开场，选 NEW GAME
  while stall < 40 do pick_once() end
  log("ABORT 连续 40 次超时：走到头了，或者卡死了")
  done = true
end)
local scenes = {}; local lastscene = -1; local saved = false
on_frame(function(f)
  frame = f
  local sc = rd(0x450)
  if sc ~= lastscene then lastscene = sc; scenes[sc] = true; log("SCENE %02X frame=%d", sc, f) end
  if SAVESCENE and not saved and sc == SAVESCENE and menu_ready() then saved = true; save_state("scene"); log("SAVED scene %02X frame=%d", sc, f) end
  if f % 20000 == 0 then log("PROGRESS frame=%d scene=%02X sentences=%d", f, sc, nsent) end
  if not done then
    local ok, err = coroutine.resume(co)
    if not ok then log("CORO_ERR %s", tostring(err)); done = true end
  end
  if done or f >= MAXF then
    local t = {} for k in pairs(scenes) do t[#t+1] = string.format("%02X", k) end table.sort(t)
    log("SCENES %d: %s", #t, table.concat(t, " "))
    local s = {} for n = 0, 2780 do if sents[n] then s[#s+1] = tostring(n) end end
    log("SENTENCES %d: %s", nsent, table.concat(s, " "))
    log("END frame=%d", f)
    shot("final"); finish()
  end
end)
"""

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rom"); ap.add_argument("tag")
    ap.add_argument("--maxf", type=int, default=300000, help="跑多少帧（默认 30 万，约 20 分钟）")
    ap.add_argument("--shots", action="store_true", help="每翻一页截一张图")
    ap.add_argument("--leak", default="pc", choices=["pc", "any", "off"], help="ExRAM 漏网监视方式（见脚本内说明）")
    ap.add_argument("--no-audit", action="store_true", help="不核对 ExRAM 页号（没有扩展属性的 --stage 1 构建要加）")
    ap.add_argument("--save-scene", help="第一次在该场景（十六进制）进入菜单时存档到 <结果目录>/scene.mss")
    a = ap.parse_args()
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from zh import MARK_LO, NPAGES
    hacked = os.path.getsize(a.rom) > 1100000
    audit = hacked and not a.no_audit
    b = lambda v: "true" if v else "false"
    pre = (f"HACKED={b(hacked)}\nAUDIT={b(audit)}\nSHOTS={b(a.shots)}\nLEAKMODE='{a.leak}'\nMAXF={a.maxf}\n"
           f"MARK_LO={MARK_LO}\nNPAGES={NPAGES}\nSAVESCENE={('0x' + a.save_scene) if a.save_scene else 'nil'}\n")
    if audit:                                   # 补丁变量的地址取自最近一次构建的符号表
        lbl = {l.split()[2].lstrip("."): int(l.split()[1], 16) for l in open(os.path.join(ROOT, "build", "ram.lbl"))}
        pre += f"EX_ACT={lbl['ex_act']}\nRB_ROW={lbl['rb_row']}\nNT_TOP={lbl['nt_top']}\nEXMODE={lbl['exmode']}\n"
    out = os.path.join(ROOT, "build", "walk", a.tag); os.makedirs(out, exist_ok=True)
    r = run(a.rom, pre + LUA, outdir=out, timeout=max(600, a.maxf // 100))
    if "scene" in r.states: open(os.path.join(out, "scene.mss"), "wb").write(r.states["scene"])
    open(os.path.join(out, "log.txt"), "w").write("\n".join(r.out) + "\n")
    for l in r.out:
        k = l.split(" ")[0]
        if k in ("LEAK", "NOEX", "BADEX", "ABORT", "CORO_ERR", "SAVED", "END"): print(l)
        if k in ("SCENES", "SENTENCES"): print(l.split(":")[0] if k == "SENTENCES" else l)
    print(f"STALL {sum(l.startswith('STALL') for l in r.out)} 次；截图 {len(r.shots)} 张 -> {out}")

if __name__ == "__main__":
    main()
