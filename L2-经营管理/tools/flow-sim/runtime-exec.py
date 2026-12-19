#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""runtime-exec.py — 引擎节点 → 我们的 RUNTIME 的执行适配器（薄壳）

2026-12-06 收敛：执行逻辑已抽到 `node_runner.run_one_node()`，
本件只做参数解析 + 输出 + 退出码，目的有两个：
  ① 契约不变（老调用方 `run-full-chain.py` / `worker-flowable.py` / `interp-*` 一字不改）；
  ② sim 驱动器与 Temporal 驱动器调用**同一个函数**，保证「换驱动器不改适配器」可被判据验证。

用法：
  python3 tools/flow-sim/runtime-exec.py --node N1 --run-dir data/workflow/sim/live/<run> \
      --brief-file /tmp/brief.txt [--timeout 600] [--poll 5]
退出码：0 合格 / 1 不合格 / 2 参数或环境错 / 3 超时 / 4 无产出或机器节点红 / 5 后端错误
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import node_runner  # noqa: E402


def main():
    p = node_runner.params()
    if not os.path.exists(p.brief_file):
        print(json.dumps({"ok": False, "rc": 2, "error": "brief 文件不存在：%s" % p.brief_file},
                         ensure_ascii=False))
        return 2
    try:
        rc, row = node_runner.run_one_node(p)
    except RuntimeError as e:
        print(json.dumps({"ok": False, "rc": 2, "error": str(e)[:300]}, ensure_ascii=False))
        return 2
    print(json.dumps(row, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
