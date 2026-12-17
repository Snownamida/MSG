# 合金月神（Metal Slader Glory）中文化

[HAL 研究所 1991 年的 FC 冒险游戏《Metal Slader Glory》](https://en.wikipedia.org/wiki/Metal_Slader_Glory)
的汉化。目标是**能在真机上运行的完整中文版**。

## 现状

- 全部 2781 句都已译出并编码进 ROM。
- 在模拟器里，从开场到第二章显示都正常：对话、菜单、说话人名字和颜色、读档用的密语屏。
- 再往后的章节还没有实际走到；**没有做过真机测试**。

详情和已知问题见 [docs/STATUS.md](docs/STATUS.md)。

## 做法

原版对话框只能用一套 256 个字的字库，中文要 1400 多个字。汉化版改用 MMC5 芯片的「扩展属性模式」，
让屏幕上每一格各自选用字库页，字数不再受限。原理见 [docs/HACK.md](docs/HACK.md)。

汉化版 ROM 是 1MB 程序 + 1MB 图形，需要 8KB 卡带 RAM 和完整的 MMC5 支持。

## 构建

需要 Python 3（带 Pillow、fontTools）和 cc65；跑测试还需要 Mesen。
原版 ROM 请自备，放到 `roms/Metal Slader Glory (Japan).nes`。

```bash
make zh
```

产物是 `build/zh.nes`。其他命令看 `make help`。

## 目录

```
hack/          补丁：ram.s 是新增的 6502 代码，build.py 把它和译文、字库一起写进 ROM
tools/         测试、反汇编、文本解码、译文编码等脚本
translation/   译文和翻译约定
fonts/         Fusion Pixel 像素字体
docs/          文档
roms/          自备的原版 ROM（不入库）
build/         构建产物和测试输出（不入库）
```

## 文档

| 文档 | 讲什么 |
|---|---|
| [docs/STATUS.md](docs/STATUS.md) | 现状：验证过什么、还不知道什么、已知毛病、真机要求、接下来做什么 |
| [docs/HACK.md](docs/HACK.md) | 汉化是怎么做的：原理和每一处改动 |
| [docs/ENGINE.md](docs/ENGINE.md) | 游戏引擎的事实：内存、画面、写屏、文本数据 |
| [docs/TOOLS.md](docs/TOOLS.md) | 工具清单：有什么、什么时候用哪个 |
| [translation/README.md](translation/README.md) | 译文的格式、记号、人名和术语 |

## 许可

代码 MIT © Snownamida。游戏文本和剧本的版权属于 HAL 研究所，逆向和译文仅供研究与爱好者交流。
字体 [Fusion Pixel Font](https://github.com/TakWolf/fusion-pixel-font) 按 OFL 授权。
