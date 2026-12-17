# MSG（合金月神汉化）工作须知

开工前先读 `docs/STATUS.md`（现状与遗留问题）和 `docs/TOOLS.md`（手里有什么工具）。
改引擎补丁前读 `docs/HACK.md`。

## 规矩

- **改了 `hack/ram.s` 或 `hack/build.py` 的补丁点，必须跑回归**（恒等 + 压力恒等，各 9000 帧，
  命令在 `docs/STATUS.md` 第 1 节）。两者全绿再看中文版。
- 结论要有证据：反汇编读出来的，或模拟器里测出来的。没验证的写进 `docs/STATUS.md` 的「未验证」，
  不要写成事实。文档里只留现状，过程和流水账不进文档。
- 新增补丁用 `rom.patch(bank, cpu, 新字节, 旧字节)`，一定带旧字节校验。
- 替换原版延时循环（IRQ 里的）要逐周期核对。
- Mesen 存档里含补丁代码，换了构建旧存档就作废。
- 跑长时间测试时，把 ROM 复制一份再跑，别在测试中途重新构建同一个文件。

## 常用命令

```bash
python3 hack/build.py --mode zh --out build/zh.nes          # 中文版
python3 tools/play.py build/zh.nes "w300 d w1000 d w400 shot"   # 走到标题菜单并截图
python3 tools/zh.py enc                                      # 译文编码统计与告警
python3 tools/soak.py build/zh.nes 90000 1 3000              # 浸泡测试
```
