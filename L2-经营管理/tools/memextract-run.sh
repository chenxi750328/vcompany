#!/bin/bash
# 低频抽取：每 30 分钟跑一批（默认 5 条），失败即退出，下轮再试
cd /home/cx/dptest
exec /home/cx/.venvs/mem0/bin/python tools/memory-extract.py --source president --limit 5
