#!/usr/bin/env python3
"""浸泡测试：随机乱按（以 A 为主，夹杂方向键/B）长时间跑构建版，检查
  1) 有没有漏网的 ExRAM 访问（重定位遗漏会在这里现形）
  2) 有没有卡死（某一段跑不完）
  3) 每隔一段截图，供人工/AI 目检乱码
    python3 tools/soak.py build/zh.nes [帧数=60000] [种子=1] [截图间隔=2000]
截图在 build/soak/s<种子>_<帧号>.png。开头 2500 帧只按 A（进 NEW GAME），之后才随机。
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu import run, ROOT

LUA = r"""
local leaks = {}
local function cb(kind) return function(addr, val)
  local pc = emu.getState()["cpu.pc"]
  if pc >= 0x6000 and pc < 0x8000 then return end        -- 补丁自己的代码
  if pc >= 0xA000 and pc < 0xC000 then return end        -- 引导段
  local k = string.format("%s $%04X pc=%04X", kind, addr, pc)
  leaks[k] = (leaks[k] or 0) + 1
end end
emu.addMemoryCallback(cb("R"), emu.callbackType.read, 0x5C00, 0x5FFF)
emu.addMemoryCallback(cb("W"), emu.callbackType.write, 0x5C00, 0x5FFF)
local seed = SEED
local function rnd(n) seed = (seed * 1103515245 + 12345) % 2147483648; return math.floor(seed / 65536) % n end
local cur = {}
local scenes = {}
on_frame(function(f)
  if f % 12 == 0 then
    local r = rnd(100); cur = {}
    if BASE + f < 2500 then cur = {a=true}        -- 开头只按 A：跳过开场并选 NEW GAME（乱按容易掉进密语屏出不来）
    elseif r < 55 then cur = {a=true} elseif r < 63 then cur = {down=true} elseif r < 69 then cur = {up=true}
    elseif r < 73 then cur = {b=true} elseif r < 76 then cur = {right=true} elseif r < 79 then cur = {left=true}
    elseif r < 80 then cur = {start=true} end
  end
  if f % 12 < 4 then press(cur) else press{} end
  scenes[rd(0x450)] = (scenes[rd(0x450)] or 0) + 1
  if (BASE + f) % EVERY == 0 then shot(string.format("%07d", BASE + f)) end
  if f == FRAMES then
    for k,v in pairs(leaks) do log("LEAK %s x%d", k, v) end
    local t = {} for k,v in pairs(scenes) do t[#t+1] = string.format("%02X", k) end
    table.sort(t); log("SCENES %s", table.concat(t, " "))
    log("SEED %d", seed)
    save_state("end")
  end
  if f == FRAMES + 2 then finish() end
end)
"""

SEG = 15000     # 分段跑、用存档接力（早先以为 Mesen 有帧数上限；其实是默认超时，emu.run 已传 --timeout。保留分段只为中途能看到进度）

if __name__ == "__main__":
    rom = sys.argv[1]; frames = int(sys.argv[2]) if len(sys.argv) > 2 else 60000
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1; every = int(sys.argv[4]) if len(sys.argv) > 4 else 2000
    out = os.path.join(ROOT, "build", "soak"); os.makedirs(out, exist_ok=True)
    state = os.path.join(out, f"s{seed}.mss"); load = None; base = 0; cur = seed
    leaks = set(); scenes = set(); shots = 0
    while base < frames:
        n = min(SEG, frames - base)
        pre = f"SEED={cur}\nFRAMES={n}\nEVERY={every}\nBASE={base}\n" + ("SYNC=false\n" if load else "")
        r = run(rom, pre + LUA, tag=f"s{seed}_", outdir=out, timeout=3000, load=load)
        if "end" not in r.states:
            print(f"!! 第 {base} 帧起的一段没有跑完（卡死或崩溃？）"); break
        open(state, "wb").write(r.states["end"]); load = state
        for l in r.out:
            if l.startswith("LEAK"): leaks.add(l.split(" x")[0])
            if l.startswith("SCENES"): scenes |= set(l.split()[1:])
            if l.startswith("SEED"): cur = int(l.split()[1])
        shots += len(r.shots); base += n
    print(f"帧数 {base} 种子 {seed}：截图 {shots} 张，到过的场景(CG bank) {' '.join(sorted(scenes))}")
    print(f"漏网 ExRAM 访问 {len(leaks)} 处")
    for l in sorted(leaks)[:30]: print("  ", l)
