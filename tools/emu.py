#!/usr/bin/env python3
"""Mesen 无头驱动：让模拟器跑一段 Lua，把日志、截图、存档取回来。其他工具都建在它上面。

    from emu import run, ORIG
    r = run(rom, lua, load="x.mss")     # r.out 日志行，r.shots {名字: png 路径}，r.states {名字: 存档字节}

Lua 里可以直接用这些（见下面的 PRELUDE）：
    rd(a) rdw(a) wr(a, v)     读字节 / 读字 / 写字节（无副作用的调试读写）
    log(fmt, ...)             输出一行日志
    shot(名字)                截图
    press{a=true, down=true}  设置手柄（一直保持到下次调用）
    on_frame(function(f) ... end)   每帧结束时调用，f 是帧号
    save_state(名字)          存档（下一次 NMI 时执行）
    finish()                  结束运行

帧号从「游戏第一次打开渲染」那一帧数起，这样原版和汉化版的帧号才对得上（汉化版开机要多花几帧）。
读档续玩时在 Lua 开头写 SYNC=false，从读档那一刻数起。Mesen 无头模式的注意事项见 docs/TOOLS.md。
"""
import os, re, subprocess, tempfile, sys

MESEN = "/Applications/Mesen.app/Contents/MacOS/Mesen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIG = os.path.join(ROOT, "roms", "Metal Slader Glory (Japan).nes")

PRELUDE = r'''
local M = emu.memType.nesMemory
local MD = emu.memType.nesDebug
function rd(a) return emu.read(a, MD) end
function rdw(a) return emu.read(a, MD) + emu.read(a+1, MD)*256 end
function wr(a,v) emu.write(a, v, MD) end
function log(...) print(string.format(...)) end
local function _hex(s) local t={} for i=1,#s do t[i]=string.format("%02x",s:byte(i)) end return table.concat(t) end
local function _unhex(h) local b={} for i=1,#h,2 do b[#b+1]=string.char(tonumber(h:sub(i,i+1),16)) end return table.concat(b) end
function shot(tag) print("@SHOT "..tag.." ".._hex(emu.takeScreenshot())) end
FRAME = 0
local _pad = {}
function press(t) _pad = t or {} end          -- press{a=true,down=true}
emu.addEventCallback(function() emu.setInput(_pad, 0) end, emu.eventType.inputPolled)
local _fcb = {}
function on_frame(fn) _fcb[#_fcb+1] = fn end
local _want_save, _want_load = nil, __LOAD__
function save_state(tag) _want_save = tag end
-- 存/读档必须在 CPU exec 回调里做：挂在 NMI 入口
local _nmi = rdw(0xFFFA)
emu.addMemoryCallback(function()
  if _want_load then local h=_want_load; _want_load=nil; emu.loadSavestate(_unhex(h)) return end
  if _want_save then local t=_want_save; _want_save=nil; print("@STATE "..t.." ".._hex(emu.createSavestate())) end
end, emu.callbackType.exec, _nmi, _nmi)
-- 帧号从「游戏第一次打开渲染」（PPUMASK 影子 $01 非 0）那一帧开始数：补丁的引导段和
-- 初始化清屏会比原版多花几帧，这样原版与构建版的帧号、按键时刻才对得上。
-- SYNC=false 时从上电（或读档）数起。
local _started = (SYNC == false)
emu.addEventCallback(function()
  if not _started then
    if emu.read(0x01, MD) % 32 >= 8 then _started = true else return end
  end
  FRAME = FRAME + 1
  for _,fn in ipairs(_fcb) do fn(FRAME) end
end, emu.eventType.endFrame)
function finish() emu.stop(0) end
'''

class Result:
    def __init__(self): self.out=[]; self.shots={}; self.states={}

def run(rom, lua, timeout=300, load=None, outdir=None, tag=""):
    """跑 Lua；load=存档文件路径(可选)。截图写到 outdir。"""
    rom = os.path.abspath(rom)
    loadhex = "nil"
    if load:
        loadhex = '"' + open(load, "rb").read().hex() + '"'
    full = PRELUDE.replace("__LOAD__", loadhex) + "\n" + lua
    outdir = outdir or os.path.join(ROOT, "build", "shots")
    os.makedirs(outdir, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        lp = os.path.join(td, "s.lua"); op = os.path.join(td, "o.txt")
        open(lp, "w").write(full)
        with open(op, "w") as fo:   # stdout 必须重定向到文件（接管道会无输出）
            subprocess.run([MESEN, "--testrunner", f"--timeout={int(timeout)}", rom, lp], stdout=fo,
                           stderr=subprocess.DEVNULL, timeout=timeout + 30, cwd=td)
        r = Result()
        for ln in open(op, encoding="utf-8", errors="replace"):
            ln = ln.rstrip("\n")
            if ln.startswith("@SHOT "):
                _, t, h = ln.split(" ", 2)
                p = os.path.join(outdir, f"{tag}{t}.png")
                open(p, "wb").write(bytes.fromhex(h)); r.shots[t] = p
            elif ln.startswith("@STATE "):
                _, t, h = ln.split(" ", 2); r.states[t] = bytes.fromhex(h)
            elif ln.startswith("[CPU] Uninit"): pass
            else: r.out.append(ln)
        return r

if __name__ == "__main__":
    rom = sys.argv[1]; lua = open(sys.argv[2]).read()
    r = run(rom, lua, load=sys.argv[3] if len(sys.argv) > 3 else None)
    print("\n".join(r.out)); print(r.shots)
