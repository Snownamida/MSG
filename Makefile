# 常用命令。ROM 请自备：roms/Metal Slader Glory (Japan).nes
ORIG := roms/Metal Slader Glory (Japan).nes

zh:            ## 构建中文版 -> build/zh.nes
	python3 hack/build.py

check:         ## 回归：恒等版、压力恒等版各跑 9000 帧，画面须与原版逐像素一致
	python3 hack/build.py --mode identity
	python3 tools/check.py build/identity.nes 9000 250
	python3 hack/build.py --mode stress
	python3 tools/check.py build/stress.nes 9000 250

lint:          ## 译文编码统计与告警
	python3 tools/zh.py

walk:          ## 自动游玩对比：原版与中文版各跑 30 万帧（各约 20 分钟），比较到过的场景和句子
	python3 hack/build.py
	python3 tools/walk.py "$(ORIG)" orig
	python3 tools/walk.py build/zh.nes zh --shots
	@grep -h "^SCENES\|^SENTENCES" build/walk/orig/log.txt build/walk/zh/log.txt | cut -c1-80
	@cmp -s <(grep "^SENTENCES" build/walk/orig/log.txt) <(grep "^SENTENCES" build/walk/zh/log.txt) && echo "句子集合一致" || echo "!! 句子集合不同"

help:
	@grep -E "^[a-z]+:.*##" Makefile | sed 's/:.*## / — /'

SHELL := /bin/bash
.PHONY: zh check lint walk help
