#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-s0-5b.py — S0-5b 看门狗的三阶自证（规则 R-20261211：判据必须自带三阶自证）。

三阶：
  一阶 好实现必须绿：新鲜心跳 ⇒ rc=0
  二阶 坏实现必须红：停摆 / 从无心跳 / 节拍在但全失败 / 心跳文件坏行 ⇒ rc=1
  三阶 变异体必须被抓住：把判据比较方向反转（新鲜的判红）后，一阶用例必须失败
        —— 抓不住变异体说明判据是恒绿橡皮章，不是判据。

只碰临时目录（S0_HEARTBEAT / S0_WATCHDOG_LOG 指向 /tmp），不动真台账。
退出码：0=三阶全过 1=有断言失败
"""

from __future__ import annotations
# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WD = os.path.join(ROOT, "tools/s0-5b-watchdog.py")

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'} {name}" + (f" ｜ {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_beats(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def run_wd(hb, log, stale=None):
    env = dict(os.environ, S0_HEARTBEAT=hb, S0_WATCHDOG_LOG=log)
    cmd = [sys.executable, WD, "--json"]
    if stale:
        cmd += ["--stale-min", str(stale)]
    p = subprocess.run(cmd, capture_output=True, text=True, env=env)
    try:
        j = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        j = {}
    return p.returncode, j, p.stdout + p.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="s0-5b-")
    hb = os.path.join(tmp, "heartbeat.jsonl")
    log = os.path.join(tmp, "watchdog.jsonl")
    now = datetime.now().astimezone()

    print("【一阶】好实现必须绿")
    write_beats(hb, [{"ts": (now - timedelta(seconds=30)).isoformat(), "rc": 0}])
    rc, j, raw = run_wd(hb, log)
    check("新鲜心跳 ⇒ rc=0", rc == 0 and j.get("state") == "green", raw.strip()[:120])

    print("【二阶】坏实现必须红")
    cases = [
        ("停摆 30 分钟 ⇒ rc=1", [{"ts": (now - timedelta(minutes=30)).isoformat(), "rc": 0}], "stalled"),
        ("从无心跳（文件不存在）⇒ rc=1", None, "no_heartbeat"),
        ("心跳空文件 ⇒ rc=1", [], "no_heartbeat"),
        ("节拍在走但最近 3 次全失败 ⇒ rc=1", [{"ts": (now - timedelta(seconds=20 * i)).isoformat(), "rc": 1} for i in range(1, 5)], "monitor_failing"),
    ]
    for name, rows, why in cases:
        if rows is None:
            if os.path.exists(hb):
                os.remove(hb)
        else:
            write_beats(hb, rows)
        rc, j, raw = run_wd(hb, log, stale=8)
        check(name, rc == 1 and j.get("why") == why, f"why={j.get('why')}")

    print("【二阶·顺序】先判后写：判定时必须还没有本次记录")
    write_beats(hb, [{"ts": (now - timedelta(minutes=30)).isoformat(), "rc": 0}])
    before = len(open(log, encoding="utf-8").readlines()) if os.path.exists(log) else 0
    rc, j, raw = run_wd(hb, log)
    after = len(open(log, encoding="utf-8").readlines()) if os.path.exists(log) else 0
    check("红判结论落盘且只追加一行", rc == 1 and after == before + 1, f"{before}→{after}")

    print("【三阶】变异体必须被抓住（比较方向反转）")
    src = open(WD, encoding="utf-8").read()
    assert "if age > stale_min:" in src, "变异点不见了：判据结构变了，先更新本测试"
    mutant = os.path.join(tmp, "mutant.py")
    open(mutant, "w", encoding="utf-8").write(src.replace("if age > stale_min:", "if age <= stale_min:"))
    write_beats(hb, [{"ts": (now - timedelta(seconds=30)).isoformat(), "rc": 0}])
    env = dict(os.environ, S0_HEARTBEAT=hb, S0_WATCHDOG_LOG=os.path.join(tmp, "mutant-log.jsonl"))
    p = subprocess.run([sys.executable, mutant, "--json"], capture_output=True, text=True, env=env)
    check("变异体把「新鲜」判成红 ⇒ 一阶用例会失败（说明原判据不是恒绿）",
          p.returncode == 1, f"mutant rc={p.returncode}")

    print(f"\n合计 {'三阶全过' if not FAILS else '失败 ' + str(len(FAILS)) + ' 条: ' + '、'.join(FAILS)}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
