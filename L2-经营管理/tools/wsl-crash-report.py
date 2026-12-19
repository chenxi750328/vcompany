#!/usr/bin/env python3
"""wsl-crash-report — WSL 崩溃/重启追溯（DSH "老是在重新连接" 的根因排查工具）。

为什么要有：2026-10-03 用户报「DSH 0.2 老是重新连接」。实际是 **WSL 虚拟机反复重启**
（内核 panic / 机器检查异常 MCE），把 3080/3081 两个 DSH 一起带走。当时没有任何工具
能一眼看出"是 VM 崩了"而不是"DSH 自己掉了"，只能靠翻 journal 里的 `-- Boot --` 和
Windows 侧的 F:\\wsl-crashes。本工具把这些固化成一条命令。

输出：
  1) 最近的 VM 启动记录与存活时长（< 5 分钟的标记 ⚠️，说明是崩溃重启而非正常关机）
  2) F:\\wsl-crashes 里的崩溃产物：kernel panic 报告 / 进程 core dump（谁崩的、多大）
  3) 最新一次 panic 的成因行（MCE / dxgkrnl / OOM 等）
  4) 可选：Windows WHEA-Logger 硬件错误事件（--whea）

用法：
    python3 wsl-crash-report.py                  # 默认转储目录 /mnt/f/wsl-crashes
    python3 wsl-crash-report.py --dumps /mnt/c/Users/chenx/wsl-crashes
    python3 wsl-crash-report.py --whea           # 额外查 Windows 硬件错误日志
    python3 wsl-crash-report.py --json
退出码：0 无异常；1 发现可疑崩溃重启
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys

DEFAULT_DUMPS = "/mnt/f/wsl-crashes"
CAUSE_KEYS = ("panic", "Machine Check", "Hardware Error", "mce:", "dxg:", "Out of memory",
              "oom-kill", "BUG:", "general protection", "RIP:", "Kernel Offset", "hv_", "WSL (")


def decode(path: str) -> str:
    raw = open(path, "rb").read()
    for enc in ("utf-8", "utf-16-le", "utf-16-be"):
        try:
            t = raw.decode(enc)
            if sum(t.count(k) for k in ("panic", "Machine Check", "dxg", "WSL")) >= 1:
                return t
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def boot_table() -> list[dict]:
    """journalctl --list-boots 解析出每次 VM 启动与存活时长。"""
    try:
        out = subprocess.run(["journalctl", "--list-boots", "--no-pager"],
                             capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
    except Exception:
        return []
    rows = []
    for line in out.splitlines():
        m = re.match(r"\s*(-?\d+)\s+([0-9a-f]{8,})\s+(\S+ \S+ \S+)\s+(?:\S+\s+)?(\S+ \S+ \S+)", line)
        if not m:
            continue
        idx, boot_id, start, end = m.groups()
        try:
            s = dt.datetime.strptime(start, "%a %Y-%m-%d %H:%M:%S")
            e = dt.datetime.strptime(end, "%a %Y-%m-%d %H:%M:%S")
            dur = (e - s).total_seconds()
        except Exception:
            s = e = None
            dur = None
        rows.append({"idx": int(idx), "boot": boot_id, "start": start, "end": end,
                     "seconds": dur, "suspicious": dur is not None and dur < 300})
    return rows


def dump_table(dumps: str) -> list[dict]:
    rows = []
    for f in sorted(glob.glob(os.path.join(dumps, "*")), key=os.path.getmtime, reverse=True):
        name = os.path.basename(f)
        kind = "kernel-panic" if "kernel-panic" in name else ("proc-dump" if name.endswith(".dmp") else "other")
        victim = re.sub(r"^wsl-crash-\d+-\d+-", "", name)
        victim = re.sub(r"-\d+\.dmp$", "", victim).replace("_", "/")
        rows.append({"time": dt.datetime.fromtimestamp(os.path.getmtime(f)).strftime("%m-%d %H:%M:%S"),
                     "mtime": os.path.getmtime(f), "size_mb": os.path.getsize(f) / 1e6,
                     "kind": kind, "victim": victim, "path": f})
    return rows


def panic_cause(path: str) -> list[str]:
    t = decode(path)
    return [l for l in t.splitlines() if any(k in l for k in CAUSE_KEYS)][-12:]


def whea() -> list[str]:
    ps = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    if not os.path.exists(ps):
        return ["（无法访问 powershell.exe，跳过）"]
    cmd = ("Get-WinEvent -FilterHashtable @{LogName='System'; "
           "ProviderName='Microsoft-Windows-WHEA-Logger'; StartTime=(Get-Date).AddDays(-7)} "
           "-ErrorAction SilentlyContinue | Select-Object -First 10 TimeCreated, Id | Format-Table -AutoSize | Out-String")
    try:
        out = subprocess.run([ps, "-NoProfile", "-Command", cmd], capture_output=True, timeout=120)
        txt = out.stdout.decode("utf-8", "replace").strip()
        return txt.splitlines() or ["（近 7 天无 WHEA 硬件错误事件）"]
    except Exception as e:
        return [f"（查询失败: {e}）"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dumps", default=DEFAULT_DUMPS)
    ap.add_argument("--whea", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    boots = boot_table()
    dumps = dump_table(args.dumps) if os.path.isdir(args.dumps) else []
    latest_panic = next((d for d in dumps if d["kind"] == "kernel-panic"), None)

    if args.json:
        print(json.dumps({"boots": boots, "dumps": dumps,
                          "panic_cause": panic_cause(latest_panic["path"]) if latest_panic else []},
                         ensure_ascii=False, indent=2))
        return 1 if any(b["suspicious"] for b in boots[-6:]) else 0

    print("═══ 1. VM 启动记录（存活 < 5 分钟 = 崩溃重启）═══")
    for b in boots[-8:]:
        flag = "  ⚠️ 崩溃重启" if b["suspicious"] else ""
        dur = f"{b['seconds']/60:.1f} 分钟" if b["seconds"] is not None else "?"
        print(f"  {b['start']} → {b['end']}   存活 {dur}{flag}")

    print(f"\n═══ 2. 崩溃产物（{args.dumps}）═══")
    if not dumps:
        print("  （目录不存在或为空）")
    for d in dumps[:12]:
        print(f"  {d['time']}  {d['size_mb']:8.1f}MB  {d['kind']:12}  {d['victim'][:56]}")

    print("\n═══ 3. 最近一次内核 panic 的成因 ═══")
    if latest_panic:
        print(f"  （{latest_panic['time']}  {os.path.basename(latest_panic['path'])}）")
        for l in panic_cause(latest_panic["path"]):
            print("   ", l[:150])
    else:
        print("  无 panic 报告（但那不代表没崩：转储写入也可能失败）")

    if args.whea:
        print("\n═══ 4. Windows WHEA 硬件错误（近 7 天）═══")
        for l in whea():
            print("  " + l)

    print("\n提示：崩溃重启会让 3080/3081 两个 DSH 同时掉线并换新 token —— 前端表现为"
          "「重新连接」。看到本报告里的 ⚠️ 就该去查 CPU 稳定性(降压/超频)、内存(XMP) 与"
          "显卡驱动；DSH 侧无可修项。")
    return 1 if any(b["suspicious"] for b in boots[-6:]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
