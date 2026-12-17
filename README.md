# 合金月神（Metal Slader Glory）中文化

[HAL 研究所 1991 年的 FC 冒险游戏《Metal Slader Glory》](https://en.wikipedia.org/wiki/Metal_Slader_Glory)
的汉化工程。目标：**能在真机上运行的 100% 汉化 ROM**。

2026-12 起整个方案推倒重来（旧实现在 git 历史里）。新方案用 MMC5 的扩展属性模式让屏幕上
每一格自选字库页，中文字数不再受「每屏 256 字」限制，也不需要测绘哪句话在哪个场景显示。

## 现状

- 全部 2781 句译文已能编码进 ROM；开场动画、第一章开头的对话 / 指令菜单、CONTINUE 密语屏
  在模拟器里显示为中文。
- 引擎层的改动有自动化回归：把原文按新编码重写的「恒等构建」与原版 9000 帧逐像素一致。
- **还没有通关验证，也没有真机验证。** 详见 [docs/STATUS.md](docs/STATUS.md)。

## 构建

需要 Python 3（Pillow、fontTools）、cc65、Mesen（测试用）。ROM 请自备，放到
`roms/Metal Slader Glory (Japan).nes`（不随仓库分发）。

```bash
python3 hack/build.py --mode zh --out build/zh.nes
```

产物是 1MB PRG + 1MB CHR 的 MMC5 ROM，需要 8KB 卡带 RAM 和完整的 MMC5 扩展属性支持。

## 目录

```
hack/         补丁本体：ram.s（新增的 6502 代码）、build.py（打补丁 / 组装 ROM）
tools/        模拟器驱动、反汇编、文本解码、译文编码、回归与浸泡测试
translation/  译文 struct_full.tsv（2781 句）与术语表
fonts/        Fusion Pixel Font（OFL）
docs/         知识文档
roms/ build/  自备 ROM / 构建产物（均不入库）
```

## 文档

| 文档 | 内容 |
|---|---|
| [docs/HACK.md](docs/HACK.md) | 汉化方案：原理、补丁清单、内存布局、验证手段 |
| [docs/ENGINE.md](docs/ENGINE.md) | 引擎事实：内存映射、分屏、写屏路径、文本数据格式 |
| [docs/TOOLS.md](docs/TOOLS.md) | 工具与能力清单：有什么、什么时候用哪个 |
| [docs/STATUS.md](docs/STATUS.md) | 已验证 / 未验证 / 已知问题 / 真机注意事项 / 对旧结论的订正 |
| [translation/GLOSSARY.md](translation/GLOSSARY.md) | 人名、术语、翻译规则 |

## 许可

代码 MIT © Snownamida。游戏文本 / 剧本版权归 HAL 研究所，逆向与译文仅供研究和爱好者翻译交流。
字体 Fusion Pixel Font 为 OFL 授权。
