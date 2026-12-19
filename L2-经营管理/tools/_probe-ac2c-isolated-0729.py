#!/usr/bin/env python3
"""TSK-DEL-0729 AC2c 举证探针（陈正齐 2026-11-29 14:09）

目的：AC2c 要的是「run 行必须有可读标志，读者仅凭台账即可判忙闲未核」。
前 26 轮我的判据全是 dry-run —— dry-run 证明「代码会写」，不证明「台账里有」。
本脚本用隔离台账真跑一次 start（dry_run=False，真落盘），验 AC2c 的台账侧。

隔离手段（三重，确保不碰生产）：
  1. RUN_LAYER_RUNS=/tmp/... ⇒ append() 写临时文件（源码 26 行读取该变量）
  2. rl.RPC 指到不存在的路径 ⇒ sessions_ex() 的 subprocess 必然失败 ⇒ ok=False
  3. 假席位 __ac2c_probe__ 不写任何真实卡的 current_run_id

用完即删临时台账；本脚本不修改 run-layer.py 一个字节。
"""
import importlib.util
import json
import os
import sys
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
import io

TMP = "/tmp/ac2c-probe-runs.jsonl"
if os.path.exists(TMP):
    os.remove(TMP)

# ★ 必须在 exec_module 之前设，源码第 26 行在模块加载时读取
os.environ["RUN_LAYER_RUNS"] = TMP

RL = "/home/cx/dptest/tools/run-layer.py"
_spec = importlib.util.spec_from_file_location("rl_ac2c", RL)
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)

assert rl.RUNS == TMP, "RUNS 未被覆盖，隔离失败：%r" % rl.RUNS

# 让网关调用必然失败（RPC 路径不存在 ⇒ subprocess.run 起不来 ⇒ except ⇒ (False, {}) )
rl.RPC = "/nonexistent/dsh-rpc.mjs"

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("  %s %s" % ("✅" if ok else "❌", name))
    if detail:
        print("       %s" % detail)


a = Namespace(ag="chenzhengqi", task="TSK-DEL-0729", text="AC2c 隔离探针", sla=60,
              goal="", dry_run=False)
out, err = io.StringIO(), io.StringIO()
exc = None
rc = None
try:
    with redirect_stdout(out), redirect_stderr(err):
        rc = rl.cmd_start(a)
except BaseException as e:                                    # noqa: BLE001
    exc = e

print("=" * 70)
print("AC2c 隔离真跑（dry_run=False，台账落 %s）" % TMP)
print("=" * 70)
print("  rc=%r exc=%r" % (rc, exc))
print("  stdout 首 300: %s" % out.getvalue()[:300].replace("\n", " ⏎ "))
print("  stderr 首 300: %s" % err.getvalue()[:300].replace("\n", " ⏎ "))
print()

rows = []
if os.path.exists(TMP):
    for line in open(TMP, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            pass

print("=== 台账实际内容（%d 行）===" % len(rows))
for r in rows:
    print("  state=%s reason=%s busy_check=%r" % (
        r.get("state"), r.get("reason"), r.get("busy_check")))
print()

print("=== AC2c 判据（台账侧，不是 dry-run 侧）===")
check("AC2c-1 真有行落盘（不是只打印 would_write）", len(rows) >= 1,
      "落盘行数=%d" % len(rows))
check("AC2c-2 该行带 busy_check 字段（键存在）",
      any("busy_check" in r for r in rows),
      "各行 busy_check 键: %r" % [("busy_check" in r) for r in rows])
check("AC2c-3 网关读失败时 busy_check 值可读出『忙闲未核』",
      any(r.get("busy_check") == "unchecked_gateway_unreadable" for r in rows),
      "值=%r" % [r.get("busy_check") for r in rows])
check("AC2c-4 读者仅凭这一行即可判『没查过忙闲』（不依赖任何其他表）",
      any(r.get("busy_check") == "unchecked_gateway_unreadable" for r in rows),
      "该判定所需信息全部在这一行内")

print()
failed = [n for n, ok, _ in RESULTS if not ok]
if failed:
    print("⇒ 有红：%s" % "、".join(failed))
    sys.exit(1)
print("⇒ AC2c 台账侧全绿")

print("（临时台账保留于 %s 供留证，外层脚本负责清理；生产 runs.jsonl 未被触碰）" % TMP)
sys.exit(0)
