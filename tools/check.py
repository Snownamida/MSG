#!/usr/bin/env python3
"""回归：同一份按键脚本分别跑原版和构建版，逐个检查点比较画面是否完全相同，
同时盯着构建版里游戏代码有没有再去访问 ExRAM（工作内存搬家之后不该有）。

只对「画面本该和原版一样」的构建有意义：恒等版、压力恒等版、--stage 1 / 2 的构建。

    python3 tools/check.py build/identity.nes [帧数=6000] [每隔多少帧比一次=250]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu import run, ORIG, ROOT
from PIL import Image, ImageChops

LUA = r'''
local leaks = {}
local function cb(kind) return function(addr, val)
  local pc = emu.getState()["cpu.pc"]
  if pc >= 0x6000 and pc < 0x8000 then return end
  if pc >= 0xA000 and pc < 0xC000 then return end        -- 引导段（游戏代码从不在 $A000 段运行）        -- 补丁自己的代码可以碰 ExRAM
  local k = string.format("%s $%04X pc=%04X", kind, addr, pc)
  leaks[k] = (leaks[k] or 0) + 1
end end
if WATCH then
  emu.addMemoryCallback(cb("R"), emu.callbackType.read, 0x5C00, 0x5FFF)
  emu.addMemoryCallback(cb("W"), emu.callbackType.write, 0x5C00, 0x5FFF)
end
on_frame(function(f)
  if f % 20 < 4 then press{a=true} elseif f%20>=10 and f%20<14 then press{start=true} else press{} end
  if f % EVERY == 0 then shot(string.format("%06d", f)) end
  if f == FRAMES then
    for k,v in pairs(leaks) do log("LEAK %s x%d", k, v) end
    finish()
  end
end)
'''

def play(rom, frames, every, watch, tag):
    lua = f"WATCH={'true' if watch else 'false'}\nFRAMES={frames}\nEVERY={every}\n" + LUA
    return run(rom, lua, tag=tag, outdir=os.path.join(ROOT, "build", "check"), timeout=1200)

def main():
    rom = sys.argv[1]; frames = int(sys.argv[2]) if len(sys.argv) > 2 else 6000
    every = int(sys.argv[3]) if len(sys.argv) > 3 else 250
    a = play(ORIG, frames, every, False, "o_"); b = play(rom, frames, every, True, "n_")
    bad = 0
    for t in sorted(a.shots):
        if t not in b.shots: print("缺帧", t); bad += 1; continue
        d = ImageChops.difference(Image.open(a.shots[t]).convert("RGB"), Image.open(b.shots[t]).convert("RGB")).getbbox()
        if d: print("画面不同 帧", t, d); bad += 1
    leaks = [l for l in b.out if l.startswith("LEAK")]
    print(f"检查点 {len(a.shots)} 个，不一致 {bad} 个；漏网 ExRAM 访问 {len(leaks)} 处")
    for l in leaks[:40]: print("  ", l)
    return bad == 0 and not leaks

if __name__ == "__main__":
    sys.exit(0 if main() else 1)
