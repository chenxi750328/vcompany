#!/bin/bash
# review-flow-cron.sh — 每 5 分钟跑一次，检查评审意见超时
# 幂等：已升级的不会重复升级
cd /home/cx/dptest
python3 tools/review-flow.py deadlines 2>/dev/null
