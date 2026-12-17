#!/usr/bin/env python3
"""自动通关 + 监视。走法在 walk_route.lua（状态驱动：读游戏内存判断「菜单就绪 / 等翻页」再按键，
所以原版和汉化版都能用同一份走法）。

    python3 tools/walk.py <rom> [标签] [--stages 1-6] [--shots]
输出 build/walk/<标签>/：log.txt（进度、到过的场景、显示过的句子、各类告警）和每页对话截图。

监视项
  LEAK   游戏代码访问了 ExRAM（重定位漏网）
  NOEX   某张 nametable 上有页标记，但翻页那一刻它没在用扩展属性显示（会显示成第 0 页的字）
  BADEX  ExRAM 里某格的页号 ≠ 按「上一格是不是页标记」算出来的页号
  STALL  走法卡住（等菜单/等翻页超时）
"""
import os, sys, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu import run, ROOT

LUA = r"""
local NT = emu.memType.nesNametableRam
local EX = emu.memType.nesMapperRam
local frame = 0
-- ---------- 监视 ----------
local leaks = {}; local nleak = 0
-- LEAKMODE: "pc"  每次访问都查 PC（排除补丁自己的代码）——准，但补丁写 ExRAM 多的场面会很慢
--           "any" 任何访问都算（给 --stage 1 的构建用：那里补丁自己不碰 ExRAM），几乎零开销
--           "off" 不监视
local function cb(kind) return function(addr, val)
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
  emu.addMemoryCallback(cb("R"), emu.callbackType.read, 0x5C00, 0x5FFF)
  emu.addMemoryCallback(cb("W"), emu.callbackType.write, 0x5C00, 0x5FFF)
end
local sents = {}; local nsent = 0; local cursent = -1
emu.addMemoryCallback(function()             -- 库1 查表：$80/$81 = 句子序号
  local n = rd(0x80) + rd(0x81) * 256
  cursent = n
  if n < 2781 and not sents[n] then sents[n] = true; nsent = nsent + 1 end
end, emu.callbackType.exec, 0xEF9C, 0xEF9C)
local scenes = {}; local lastscene = -1
local function is_mark(v) return v >= 0xF0 and v <= 0xFB end
local nshot = 0; local warned = {}
local function audit(tag)
  -- 两张表里有没有页标记；占着 ExRAM 的那张表逐格核对页号
  if not HACKED or NOAUDIT then return end
  local act, rb, top, m1 = rd(EX_ACT), rd(RB_ROW), rd(NT_TOP), rd(EXMODE + 1)
  for pg = (rd(0x450) == 0) and 0 or 1, 1 do      -- NT0 平时是 CG，里面的 $F0-$FB 不是页标记
    local marks, bad = 0, 0
    for i = 32, 959 do
      local up = emu.read(pg * 0x400 + i - 32, NT)
      if is_mark(up) then
        marks = marks + 1
        if pg == act and rb >= 30 then
          local want = up - 0xEF
          if emu.read(i, EX) % 64 ~= want then bad = bad + 1 end
        end
      end
    end
    if marks > 0 then
      local shown = (pg == act and rb >= 30) and ((pg == 1 and m1 == 1) or top == pg)
      if not shown then
        local k = string.format("NOEX nt=%d scene=%02X layout=%02X/%02X", pg, rd(0x450), rd(0x44D), rd(0x44E))
        if not warned[k] then warned[k] = true; log("%s frame=%d sent=%d marks=%d act=%d rb=%d top=%02X m1=%d", k, frame, cursent, marks, act, rb, top, m1); shot("W" .. frame) end
      end
      if bad > 0 then
        local k = string.format("BADEX nt=%d scene=%02X", pg, rd(0x450))
        if not warned[k] then warned[k] = true; log("%s frame=%d sent=%d bad=%d/%d", k, frame, cursent, bad, marks); shot("W" .. frame) end
      end
    end
  end
end
-- ---------- 原语 ----------
-- 两个实测可靠的判据：
--   翻页提示：0 号精灵（tile $FF）的 Y 在 $DF（亮）/$F0（灭）之间闪；不在提示状态时 Y=$FF
--   菜单空闲：$17 每帧 +1（一有输入被接受就回到 1）；对话中 $17 是不动的残留值
local pad = {}
local inc_run = 0; local last17 = -1
local function fa()
  press(pad); coroutine.yield()
  local v = rd(0x17)
  if v == (last17 + 1) % 256 then inc_run = inc_run + 1 else inc_run = 0 end
  last17 = v
end
local function pressb(b) pad = {[b] = true}; fa(); fa(); pad = {}; fa(); fa() end
local function prompt() local y = rd(0x0200); return rd(0x0201) == 0xFF and (y == 0xDF or y == 0xF0) end
local function menu_ready() return inc_run >= 12 end
local stall = 0; local curline = 0
function L(n) curline = n; log("LINE %d frame=%d scene=%02X $2C=%02X $21=%02X", n, frame, rd(0x450), rd(0x2C), rd(0x21)) end
local function note_stall(what)
  stall = stall + 1
  log("STALL %s line=%d frame=%d scene=%02X stall=%d $17=%02X oam0=(%d,%d,%02X) $15=%02X", what, curline, frame, rd(0x450), stall, rd(0x17), rd(0x203), rd(0x200), rd(0x201), rd(0x15))
  shot("S" .. frame)
end
local npage = 0
local function page()                         -- 翻页前：核对 + 截图
  npage = npage + 1
  audit()
  if SHOTS then nshot = nshot + 1; shot(string.format("%05d_s%04d_%02X", nshot, cursent, rd(0x450))) end
  pressb("a")
  local w = 0
  while prompt() and w < 30 do fa(); w = w + 1 end      -- 等这次提示消失，免得同一页按两次
end
-- 等到菜单空闲。途中出现翻页提示就替它翻（走法里的 next_para 次数与实际页数不必精确吻合）
function wait_ready()
  local w = 0; local inp = 0
  while not menu_ready() do
    if prompt() then page(); w = 0
    else
      fa(); w = w + 1
      if rd(0x15) == 0xFF then inp = inp + 1 else inp = 0 end
      if inp > 40 then                          -- 方向键输入字母的画面：故意输错（输错三次游戏会给答案）
        for _, b in ipairs({"up", "right", "up", "right", "up", "a"}) do pressb(b); fa(); fa() end
        inp = 0; w = 0
      end
      if CRAWL and w > 0 and w % 300 == 0 then    -- 没提示也没菜单：可能是长过场，也可能是字母输入栏（$15 不总是 $FF）
        for _, b in ipairs({"up", "right", "up", "right", "up", "a"}) do pressb(b); fa(); fa() end
      end
    end
    if w > 3000 then note_stall("wait_ready"); return false end
  end
  stall = 0; return true
end
function press_opt(b, times) for _ = 1, times do wait_ready(); pressb(b); for _ = 1, 3 do fa() end end end
function next_para(times)
  if type(times) == "number" then
    for _ = 1, times do
      local w = 0
      while not prompt() do
        fa(); w = w + 1
        if menu_ready() and w > 40 then return end       -- 已经回到菜单：这段对话比走法预期的短
        if w > 3000 then note_stall("next_para"); return end
      end
      page()
    end
  else
    wait_ready()                              -- 一路翻页直到菜单出现
  end
end
function option_view(opt, rep, dont_reset)
  for _ = 1, rep do
    local i = 1
    while opt[i] do
      wait_ready(); local tries = 0
      while rd(0x2C) ~= opt[i] - 1 do press_opt("down", 1); wait_ready(); tries = tries + 1; if tries > 12 then break end end
      press_opt("a", 1); i = i + 1
    end
    i = i - 1; next_para("menu")
    if not dont_reset then
      while opt[i] do
        wait_ready(); local t = 0
        while rd(0x2C) ~= 0 do press_opt("up", 1); wait_ready(); t = t + 1; if t > 12 then break end end
        press_opt("b", 1); i = i - 1
      end
    end
  end
end
local function wi(seq)
  local w = 0
  while rd(0x15) ~= 0xFF do fa(); w = w + 1; if w > 4000 then note_stall("wi"); return end end
  for _, b in ipairs(seq) do pressb(b); fa(); fa() end
end
function wi_VMH() wi({"up", "right", "up", "right", "up", "a"}) end
function wi_MH() wi({"up", "right", "up", "a"}) end
function advance_cg(maxf)                     -- 推过没有翻页提示的 CG 过场
  local f0 = frame
  while (frame - f0) < (maxf or 6000) do
    if menu_ready() or prompt() then return true end
    if (frame - f0) % 30 < 3 then pressb("a") else fa() end
  end
  return false
end
__ROUTE__
-- ---------- 爬行模式：不靠既定路线，每个场景把菜单项轮流选一遍又一遍，直到剧情推进 ----------
local cnt = {}
local seed = 20261217
local function menu_size()
  local start = rd(0x2C); local n = 0
  repeat press_opt("down", 1); wait_ready(); n = n + 1 until rd(0x2C) == start or n > 9
  return n
end
local function crawl_once()
  if not wait_ready() then return end
  local sc = rd(0x450); local path = ""
  while true do
    local key = sc .. "/" .. path
    local n = menu_size()
    -- 伪随机选一项。不能用「轮流」：同一个场景号下可能有多个视角（如海边「回头看」前后），
    -- 共用计数器会让某个视角永远只轮到同一个子项。
    seed = (seed * 1103515245 + 12345) % 2147483648
    local idx = math.floor(seed / 65536) % n
    if sc == 0 then idx = 0 end               -- 场景 00 的「再叫醒 / 就这么睡」：选睡就得输密语，永远选第 1 项
    local t = 0
    while rd(0x2C) ~= idx and t < 12 do press_opt("down", 1); wait_ready(); t = t + 1 end
    local depth = rd(0x21)
    log("PICK %s n=%d idx=%d depth=%d frame=%d", key, n, idx, depth, frame)
    local p0 = npage
    pressb("a"); for _ = 1, 20 do fa() end
    if not wait_ready() then return end
    if rd(0x450) ~= sc then return end
    if rd(0x21) > depth then path = path .. idx .. "."
    elseif npage == p0 then
      -- 没出对话、层数也没变：多半是「话题列表」这类不走 $2C/$21 的菜单。轮流选它的第 k 项
      local hk = key .. idx .. "h"; local k = (cnt[hk] or 0); cnt[hk] = k + 1
      for _ = 1, k % 4 do press_opt("down", 1) end
      log("PICKH %s k=%d frame=%d", hk, k % 4, frame)
      press_opt("a", 1); for _ = 1, 20 do fa() end
      wait_ready(); break
    else break end
  end
  local t = 0
  while rd(0x21) > 0 and t < 6 do wait_ready(); pressb("b"); for _ = 1, 8 do fa() end; t = t + 1 end
end

-- ---------- 主流程 ----------
local done = false
local co = coroutine.create(function()
  for k = 1, 60 do pressb(k % 2 == 0 and "a" or "start"); for _ = 1, 8 do fa() end end   -- 跳过开场、选 NEW GAME
  if CRAWL then
    while true do
      crawl_once()
      if stall >= 40 then log("ABORT 连续 40 次超时，认为已经走到头或卡死"); break end
    end
    done = true; return
  end
  for si = FIRST, LAST do
    local st = STAGES[si]
    log("STAGE %s begin frame=%d scene=%02X", st[1], frame, rd(0x450))
    st[2]()
    log("STAGE %s end frame=%d scene=%02X sentences=%d stall=%d", st[1], frame, rd(0x450), nsent, stall)
    shot("end_" .. st[1])
    if stall >= 6 then log("ABORT 连续卡住，走法已经脱轨"); break end
  end
  done = true
end)
local saved = false
on_frame(function(f)
  frame = f
  local sc = rd(0x450)
  if SAVESCENE and not saved and sc == SAVESCENE and inc_run >= 12 then saved = true; save_state('scene'); log('SAVED scene %02X frame=%d line=%d', sc, f, curline) end
  if sc ~= lastscene then lastscene = sc; scenes[sc] = true; log("SCENE %02X frame=%d line=%d", sc, f, curline) end
  if not done then
    local ok, err = coroutine.resume(co)
    if not ok then log("CORO_ERR %s", tostring(err)); done = true end
    if not CRAWL and stall >= 6 then done = true; log("ABORT stall line=%d", curline) end
    if f % 20000 == 0 then log("PROGRESS frame=%d scene=%02X sentences=%d", f, sc, nsent) end
  end
  if done or f >= MAXF then
    local t = {} for k in pairs(scenes) do t[#t+1] = string.format("%02X", k) end table.sort(t)
    log("SCENES %s", table.concat(t, " "))
    local s = {} for n = 0, 2780 do if sents[n] then s[#s+1] = tostring(n) end end
    log("SENTENCES %d: %s", nsent, table.concat(s, " "))
    log("END frame=%d line=%d done=%s", f, curline, tostring(done))
    shot("final"); finish()
  end
end)
"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rom"); ap.add_argument("tag", nargs="?", default="w")
    ap.add_argument("--stages", default="1-6"); ap.add_argument("--shots", action="store_true")
    ap.add_argument("--maxf", type=int, default=1500000)
    ap.add_argument("--leak", default="pc", choices=["pc", "any", "off"], help="ExRAM 漏网监视方式，见脚本内 LEAKMODE 注释")
    ap.add_argument("--no-audit", action="store_true", help="不核对 ExRAM 页号（给没有扩展属性的 --stage 1 构建用）")
    ap.add_argument("--crawl", action="store_true", help="不用既定路线，轮流选遍每个菜单项")
    ap.add_argument("--save-scene", help="第一次在该场景(十六进制)进入菜单时存档到 <输出目录>/scene.mss")
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.stages.split("-"))
    route = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "walk_route.lua"), encoding="utf-8").read().split("\n")
    n = 0
    for k, ln in enumerate(route):
        if ln.startswith("    "): n += 1; route[k] = f"    L({k+1}); " + ln.strip()
    hacked = os.path.getsize(a.rom) > 1100000
    pre = f"LEAKMODE='{a.leak}'\nNOAUDIT={'true' if a.no_audit else 'false'}\nCRAWL={'true' if a.crawl else 'false'}\nHACKED={'true' if hacked else 'false'}\nSHOTS={'true' if a.shots else 'false'}\nFIRST={lo}\nLAST={hi}\nMAXF={a.maxf}\n"
    pre += f"SAVESCENE={('0x' + a.save_scene) if a.save_scene else 'nil'}\n"
    if hacked and not a.no_audit:
        lbl = {l.split()[2].lstrip('.'): int(l.split()[1], 16) for l in open(os.path.join(ROOT, "build", "ram.lbl"))}
        pre += f"EX_ACT={lbl['ex_act']}\nRB_ROW={lbl['rb_row']}\nNT_TOP={lbl['nt_top']}\nEXMODE={lbl['exmode']}\n"
    out = os.path.join(ROOT, "build", "walk", a.tag); os.makedirs(out, exist_ok=True)
    r = run(a.rom, pre + LUA.replace("__ROUTE__", "\n".join(route)), outdir=out, timeout=7200)
    if "scene" in r.states: open(os.path.join(out, "scene.mss"), "wb").write(r.states["scene"])
    open(os.path.join(out, "log.txt"), "w").write("\n".join(r.out) + "\n")
    for l in r.out:
        if l.split(" ")[0] in ("STAGE", "PROGRESS", "LEAK", "NOEX", "BADEX", "STALL", "ABORT", "CORO_ERR", "SCENES", "END"): print(l)
        if l.startswith("SENTENCES"): print(l.split(":")[0])
    print(f"截图 {len(r.shots)} 张 -> {out}")

if __name__ == "__main__":
    main()
