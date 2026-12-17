# 工具与能力清单

写给接手这个项目的人或 AI：手里有什么、能做到什么、什么情况用哪个。

## 1. 环境

| 东西 | 位置 / 版本 | 用来干什么 |
|---|---|---|
| Mesen | `/Applications/Mesen.app`，用 `--testrunner <rom> <lua>` 无头运行 | 一切动态观察：跑游戏、截图、内存断点、存读档 |
| cc65（`ca65` / `ld65`） | Homebrew | 汇编 `hack/ram.s` |
| Python 3.13 + Pillow + fontTools | miniforge | 所有脚本；渲染字库；比较截图 |
| ImageMagick（`magick`） | Homebrew | 拼图、放大、求差，方便一次看多张截图 |
| 原版 ROM | `roms/`（自备，不入库） | 一切的输入 |
| FCEUX 格式 CDL | `roms/*.cdl`（在库里） | 标了一次游玩中执行过的代码字节，`codemap.py` 用它做种子 |

没有、也做不到的：真机 / 烧录卡测试；带界面的调试器（一切靠脚本）；FCEUX。

## 2. 自己的工具（`tools/`）

| 文件 | 干什么 | 什么时候用 |
|---|---|---|
| `emu.py` | Mesen 无头驱动：跑一段 Lua，取回日志、截图、存档 | 其他工具的底座；临时想看内存/寄存器就直接写几行 Lua 调它 |
| `play.py` | 「手动游玩器」：`"w300 d w1000 u a shot"` 这样的步骤脚本，可读档/存档 | 要走到某个具体画面看效果（标题、密语屏、某段对话） |
| `check.py` | 回归：同一按键脚本跑原版与构建版，逐检查点比画面，监视 ExRAM 漏网访问 | 每次改 `ram.s` / 补丁后，对恒等构建和压力恒等构建各跑一次 |
| `soak.py` | 浸泡：随机乱按长跑，监视漏网访问和卡死，定期截图 | 想对某个场景反复乱按、找偶发问题时（随机走不出前几个场景） |
| `walk.py` | 自动游玩 + 监视。`--crawl`：不靠路线，每个场景随机轮选菜单项直到剧情推进（原版和中文版走出同一条路，可对比句子集合）；不带 `--crawl` 则按 `walk_route.lua` 的既定路线。`--shots` 每页对话截图，`--save-scene 14` 在某场景存档，`--leak pc|any|off` 选漏网监视方式（查漏网最省事的做法是对 `--stage 1` 的构建用 `--leak any --no-audit`：那个构建里补丁自己不碰 ExRAM，任何访问都算漏网，几乎不拖慢模拟） | 要覆盖整段流程、或改了引擎补丁后的大回归 |
| `d6502.py` | 6502 反汇编（`d6502.py <bank> <起> <止>`） | 读某段代码 |
| `codemap.py` | 递归下降反汇编，建立「哪些字节是指令」；`exram_sites()` 列出所有访问 ExRAM 的指令 | 需要「全局找某类指令」时；`python3 tools/codemap.py exram` 看统计 |
| `chr.py` | CHR tile ↔ 像素；把一个 bank 画成图集 | 看字库页 / 确认 tile 内容 |
| `text.py` | 按引擎算法解码三张库表、块、句子骨架 | 研究文本数据；`python3 tools/text.py` 列出全部特殊块 |
| `zh.py` | 译文与原版骨架对齐、编码；`enc` 看统计，`width` 找译文比原文更长的行 | 改了译文之后先跑它，看有没有告警 |
| `font.py` | 像素字体 → tile | 看某个字渲染成什么样：`python3 tools/font.py 艾梓` |

构建：`python3 hack/build.py --mode zh|identity|stress [--stage N] [--out 路径]`。

## 3. Mesen 无头模式的实测事实

- `--testrunner` 的标准输出**必须重定向到文件**，接管道拿不到内容（`emu.py` 已处理）。
- ROM 路径要用绝对路径（`emu.py` 会转）。
- `--testrunner` 有默认超时（约 100 秒墙钟时间，全速下大概 2 万多帧），到点进程自己退出。
  加 `--timeout=秒数` 就能一直跑（`emu.py` 的 `run(timeout=...)` 会传这个参数）；不需要存档接力。
- `emu.createSavestate()` / `emu.loadSavestate()` 只能在 CPU 执行回调里调用（挂在 NMI 入口）。
  存档含卡带 RAM，也就含补丁代码——**换了构建，旧存档作废**。
- `emu.setInput()` 要放在 `inputPolled` 事件里才生效。
- `emu.read(addr, emu.memType.nesDebug)` 读内存无副作用；`nesNametableRam`、`nesMapperRam`（= ExRAM）、
  `nesSpriteRam` 可以直接读显存和 ExRAM。
- `emu.getState()` 里有 `cpu.pc`、`ppu.scanline`、`ppu.cycle`、`mapper.extendedRamMode`、
  `mapper.chrUpperBits` 等，配合写断点可以打印「哪条指令在第几条扫描线写了哪个寄存器」。
- 内存回调里拿到的 PC 是**下一条指令**的地址。
- 原版与构建版开机到出画面的帧数不同（补丁要初始化），所以 `emu.py` 的帧号从「第一次打开渲染」
  起算，两边的按键时刻才对得上。
- 进程跑着的时候看不到输出（结束后才收集）。想看进度就去读临时目录里最新的 `tmp*/o.txt`
  （`python3 -c "import tempfile;print(tempfile.gettempdir())"`）。
- 标题画面：任意键跳过开场；菜单出现后，光标默认在 NEW GAME，**按「上」选 CONTINUE**。

## 4. 常用套路

**想知道某个画面是怎么画出来的**：`play.py` 走到那里存档 → 用 `emu.run` 读档，在 `$5104/$5105/$512B/$5130/$5203/$2001`
上挂写断点打印扫描线 → 同时 dump `nesNametableRam` 两页。

**想知道某类内存被谁访问**：读/写回调挂在地址范围上，按「PC + 地址」聚合计数。

**怀疑补丁影响了原版行为**：跑 `check.py`。画面不同先看是不是只差几帧（时序），再看内容。

**新增一处补丁**：在 `build.py` 里用 `rom.patch(bank, cpu, 新字节, 旧字节)`——旧字节不符会直接报错，
防止补错位置。替换原版延时循环时，逐周期核对（见 `ram.s` 里 IRQ 钩子的注释）。

**ca65 的坑**：`@局部标号` 遇到普通标号就失效；被自改写的指令要有普通标号，所以这类代码段里
一律用带前缀的普通标号。分支超过 ±127 字节会报 Range error，改成「反条件跳过 + JMP」。
