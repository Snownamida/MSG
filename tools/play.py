#!/usr/bin/env python3
"""手动游玩器：照着一串步骤操作游戏，随时截图，可以读档接着玩、玩完存档。

    python3 tools/play.py <rom> "<步骤>" [--load x.mss] [--save y.mss] [--tag 名字]

步骤用空格隔开：
    w120              等 120 帧
    a b s t u d l r   按一下 A / B / Select / Start / 上 / 下 / 左 / 右
    a*5               连按 5 次
    mash600           每 20 帧按一次 A，持续 600 帧
    shot              截图，存成 build/play/<名字>_<序号>.png

例：从开机走到标题菜单并存档（任意键跳过开场；菜单里按「上」才是 CONTINUE）
    python3 tools/play.py build/zh.nes "w300 d w1000 d w400 shot" --save build/play/title.mss

存档里含卡带 RAM，也就含补丁代码：重新构建过 ROM，旧存档就不能用了。
"""
import os, sys, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu import run, ROOT

KEY = dict(a="a", b="b", s="select", t="start", u="up", d="down", l="left", r="right")

def compile_steps(steps):
    """-> Lua 表：{ {帧, 动作} }"""
    t = 2; ev = []; n = 0
    for st in steps.split():
        if st.startswith("mash"):
            for k in range(0, int(st[4:]), 20): ev.append((t + k, "a"))
            t += int(st[4:])
        elif st[0] == "w" and st[1:].isdigit(): t += int(st[1:])
        elif st == "shot": ev.append((t, "shot%d" % n)); n += 1; t += 1
        else:
            k, _, rep = st.partition("*")
            for _ in range(int(rep or 1)): ev.append((t, KEY[k])); t += 16
    return ev, t

def play(rom, steps, load=None, save=None, tag="p", outdir=None, extra_lua=""):
    ev, total = compile_steps(steps)
    tab = ",".join('{%d,"%s"}' % e for e in ev)
    lua = extra_lua + "\nlocal EV={%s}\nlocal hold={}\n" % tab + r'''
on_frame(function(f)
  local pad = {}
  for _,e in ipairs(EV) do
    if e[2]:sub(1,4) == "shot" then if e[1] == f then shot(e[2]:sub(5)) end
    elseif f >= e[1] and f < e[1] + 4 then pad[e[2]] = true end
  end
  press(pad)
  if f == TOTAL then if SAVE then save_state("end") end end
  if f == TOTAL + 2 then finish() end
end)
'''.replace("TOTAL", str(total)).replace("SAVE", "true" if save else "false")
    if load: lua = "SYNC=false\n" + lua
    r = run(rom, lua, load=load, tag=tag + "_", outdir=outdir or os.path.join(ROOT, "build", "play"), timeout=900)
    if save and "end" in r.states: open(save, "wb").write(r.states["end"])
    return r

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("rom"); ap.add_argument("steps")
    ap.add_argument("--load"); ap.add_argument("--save"); ap.add_argument("--tag", default="p")
    a = ap.parse_args()
    r = play(a.rom, a.steps, a.load, a.save, a.tag)
    print("\n".join(r.out)); print(" ".join(r.shots[k] for k in sorted(r.shots, key=int)))
