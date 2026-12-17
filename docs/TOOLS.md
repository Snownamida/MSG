# 工具清单

手里有什么、各自干什么、什么时候用哪个。日常命令都在 `Makefile` 里（`make help`）。

## 1. 需要装的东西

| 东西 | 用来干什么 |
|---|---|
| Python 3，带 Pillow 和 fontTools | 所有脚本 |
| cc65（`ca65`、`ld65`） | 汇编 `hack/ram.s` |
| Mesen，装在 `/Applications/Mesen.app` | 跑游戏做测试。全程不开窗口，用脚本驱动 |
| ImageMagick（`magick`），可选 | 把多张截图拼成一张看 |
| 原版 ROM：`roms/Metal Slader Glory (Japan).nes` | 自备，不在仓库里 |

仓库里还带着 `roms/Metal Slader Glory (Japan).cdl`：以前用 FCEUX 玩游戏时记下的「哪些字节被当作代码执行过」，
`codemap.py` 靠它分辨代码和数据。

做不到的事：真机或烧录卡测试；带界面的调试器。

## 2. 构建

`hack/build.py`：从原版 ROM 生成汉化 ROM。

| 命令 | 产物 | 用途 |
|---|---|---|
| `python3 hack/build.py`（或 `make zh`） | `build/zh.nes` | 中文版 |
| `python3 hack/build.py --mode identity` | `build/identity.nes` | 恒等版：文字不变，走新机制。回归用 |
| `python3 hack/build.py --mode stress` | `build/stress.nes` | 压力恒等版：每个字都走字库页。回归用 |
| `python3 hack/build.py --stage 1` | `build/stage1.nes` | 只把工作内存搬出 ExRAM。查漏网访问用 |
| `python3 hack/build.py --stage 2` | `build/stage2.nes` | 再加上扩展属性显示，文本不动 |

## 3. `tools/` 里的脚本

**测试**

| 脚本 | 干什么 | 什么时候用 |
|---|---|---|
| `check.py` | 用同样的按键分别跑原版和某个构建，逐个检查点比画面，并盯着有没有漏网的 ExRAM 访问 | 改了 `ram.s` 或钩子之后（`make check`） |
| `walk.py` | 让游戏自己往下玩：等翻页就翻，在菜单里就随机选。可逐页截图、核对 ExRAM | 想覆盖一长段流程；对比原版和中文版走出的路是否一样（`make walk`） |
| `play.py` | 照着一串步骤操作游戏，随时截图，可读档存档 | 想看某个具体画面：标题、密语屏、某段对话 |
| `emu.py` | 上面三个的底座：让 Mesen 跑一段 Lua，取回日志、截图、存档 | 临时想查内存、寄存器，直接写几行 Lua 调它 |

**看原版**

| 脚本 | 干什么 |
|---|---|
| `d6502.py` | 反汇编一段代码：`python3 tools/d6502.py 63 F8AA F978` |
| `codemap.py` | 分清程序 bank 里哪些是代码，列出所有访问 ExRAM 的指令 |
| `text.py` | 解码原版的句子和块；直接运行会列出全部特殊块 |
| `chr.py` | 把一个图形 bank 画成图：`python3 tools/chr.py 0 build/bank0.png` |

**译文和字库**

| 脚本 | 干什么 |
|---|---|
| `zh.py` | 把译文编码成句子数据。直接运行看统计和告警（`make lint`）；`zh.py width` 找可能太长的行 |
| `font.py` | 把像素字体里的字画成 tile：`python3 tools/font.py 艾梓` 可在终端里看效果 |

## 4. 用 Mesen 要知道的事

- 用法是 `Mesen --testrunner <rom> <lua>`，不开窗口。`emu.py` 已经把下面这些坑处理好了：
  - 输出必须重定向到文件，接管道拿不到内容。
  - ROM 要给绝对路径。
  - 默认大约 100 秒后自己退出（全速下约两万帧）。要跑更久得加 `--timeout=秒数`。
- 运行期间看不到输出，结束后才一次性取回。想看进度，去系统临时目录里找最新的 `tmp*/o.txt`。
- 存档、读档只能在 CPU 执行回调里做，`emu.py` 把它挂在每帧中断入口。
- **存档里含卡带 RAM，也就含补丁代码。重新构建过 ROM，旧存档就作废。**
- 设手柄要在 `inputPolled` 事件里。
- 读内存用 `emu.memType.nesDebug`（没有副作用）；`nesNametableRam` 是两张屏幕表，`nesMapperRam` 是 ExRAM，
  `nesSpriteRam` 是精灵表。
- `emu.getState()` 能拿到 `cpu.pc`、`ppu.scanline`、`ppu.cycle`、`mapper.extendedRamMode`、`mapper.chrUpperBits` 等。
  它很慢，别在每次内存访问的回调里调。
- 内存回调里看到的 PC 是**下一条**指令的地址。
- 汉化版开机比原版多花几帧，所以 `emu.py` 的帧号从「游戏第一次打开显示」数起，两边才对得上。

## 5. 常见做法

**想知道某个画面是怎么显示出来的。** 用 `play.py` 走到那里存档；再用 `emu.run` 读档，
在 `$5104`、`$5105`、`$512B`、`$5130`、`$5203`、`$2001` 上挂写断点，打印是第几条扫描线写的；同时把两张屏幕表打出来。

**想知道某块内存被谁访问。** 在地址范围上挂读写回调，按「PC + 地址」计数。

**查有没有漏网的 ExRAM 访问。** 最省事的是拿 `--stage 1` 的构建跑 `walk.py --leak any --no-audit`：
这个构建里补丁自己不碰 ExRAM，任何访问都算漏网，监视几乎不拖慢模拟。
中文版里补丁自己要读写 ExRAM，得查每次访问的 PC 才能排除（`--leak pc`），文字多的场面会慢很多。

**加一处钩子。** 在 `build.py` 里写 `rom.patch(bank, 地址, 新字节, 旧字节)`。旧字节对不上会直接报错，防止补错地方。
如果替换的是分屏中断里的延时，要逐周期数清楚（参考 `ram.s` 里中断钩子的注释）。

**写 `ram.s`。** 两个容易踩的地方：`@局部标号` 遇到普通标号就失效；分支超过 ±127 字节要改成「反条件跳过 + JMP」。
