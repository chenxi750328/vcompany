#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prod-io-diff.py —— 用**运行时证据**判断一条测试有没有写生产台账。

为什么有这个文件（陈小九 2026-11-25 03:57 更正 / DP 实测）：
  静态扫描答不了「有几条测试会写生产」——
    · grep 「同一行同时出现写模式 + 生产路径」会**漏掉间接写**：真正污染过生产的
      _test-restart-guard-2way.py 不是自己 open()，而是 subprocess + env 让被测工具写，
      grep 一点影子都没有；
    · 又会**误命中**字符串素材（夹具里当素材用的生产路径字符串）。
  ⇒ 结论：这个问题只能靠「跑前快照 / 跑后快照 / 比对」。

用法：
  python3 tools/prod-io-diff.py -- python3 tools/_test-restart-guard-2way.py
  python3 tools/prod-io-diff.py --dry-list          # 只列会被监视的文件，不跑

判据（退出码）：
  0 = 生产台账逐字节未变（测试干净）
  1 = 有文件变化（测试写了生产）—— 会打印新增的行内容
  2 = 被测命令自身失败（无论台账是否变化）
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys

BASE = pathlib.Path("/home/cx/dptest")

# 监视面：生产台账（只读这里，不写）
WATCH = [
    "reports/*.jsonl",
    "data/task-registry.jsonl",
    "reviews-site/data/*.json",
    "reviews-site/data/*.jsonl",
]

SKIP_SUFFIX = (".lock",)

# 环境遥测（非被测件写）：这些是常驻服务/本会话自身随时在追加的统计文件，
# 混进来会把「测试没写生产」误判成「写了」。实测踩过：mem0-recall-stats.jsonl
# 在跑测期间被我自己的 mem 调用写掉 1 行（ag=chenzhengqi），与 2way 无关。
EXCLUDE_NAMES = {
    "mem0-recall-stats.jsonl", "context-stats.jsonl", "token-usage.json",
    "usage-lights.json", "doc-access.log.jsonl", "cerebellum.jsonl",
    "session-msg-gate.jsonl", "gw-runtime.json", "turn-budget.jsonl",
}


def watch_paths():
    seen = {}
    for pat in WATCH:
        for p in sorted(BASE.glob(pat)):
            if not p.is_file() or p.name.endswith(SKIP_SUFFIX):
                continue
            if p.name in EXCLUDE_NAMES:
                continue
            seen[str(p)] = p
    return seen


def snap(paths):
    out = {}
    for k, p in paths.items():
        try:
            b = p.read_bytes()
            out[k] = {"sha": hashlib.sha256(b).hexdigest(), "size": len(b),
                      "lines": b.decode("utf-8", "replace").splitlines()}
        except Exception as e:
            out[k] = {"sha": "<不可读:%s>" % e, "size": -1, "lines": []}
    return out


def main():
    ap = argparse.ArgumentParser(description="跑一条测试，比对生产台账逐字节是否变化")
    ap.add_argument("--dry-list", action="store_true", help="只列出监视面，不执行")
    ap.add_argument("--show", type=int, default=12, help="每个变化文件最多打印多少条新增行")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="-- 之后是被测命令")
    a = ap.parse_args()

    paths = watch_paths()
    if a.dry_list or not a.cmd:
        print("监视面 %d 个文件：" % len(paths))
        for k in paths:
            print("  " + k.replace(str(BASE) + "/", ""))
        return 0

    cmd = [c for c in a.cmd if c != "--"]
    if not cmd:
        print("用法: python3 tools/prod-io-diff.py -- <命令...>", file=sys.stderr)
        return 2

    before = snap(paths)
    print("=== 跑前快照 %d 个生产台账 ===" % len(before))
    print("派发命令:", " ".join(cmd))
    r = subprocess.run(cmd, cwd=str(BASE))
    after = snap(watch_paths())
    print("\n=== 跑后比对 ===")

    changed = []
    for k in sorted(set(before) | set(after)):
        b = before.get(k)
        af = after.get(k)
        if b is None:
            changed.append((k, "新增文件", len(af["lines"])))
            print("  ✚ 新增: %s（%d 行）" % (k.replace(str(BASE) + "/", ""), len(af["lines"])))
            continue
        if af is None:
            changed.append((k, "文件消失", -len(b["lines"])))
            print("  ✖ 消失: %s" % k.replace(str(BASE) + "/", ""))
            continue
        if b["sha"] != af["sha"]:
            added = len(af["lines"]) - len(b["lines"])
            changed.append((k, "内容变化", added))
            rel = k.replace(str(BASE) + "/", "")
            print("  ✎ 变化: %s（%+d 行，%d→%d 字节）" % (rel, added, b["size"], af["size"]))
            new_lines = af["lines"][len(b["lines"]):]
            for ln in new_lines[:a.show]:
                print("      + " + ln[:200])

    if not changed:
        print("  ✅ 全部 %d 个生产台账逐字节未变" % len(before))
    else:
        print("\n  ❌ %d 个文件被写：%s" % (len(changed), ", ".join(c[0].replace(str(BASE) + "/", "") for c in changed)))

    print("\n被测命令退出码: %d" % r.returncode)
    if changed:
        return 1
    return 0 if r.returncode == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
