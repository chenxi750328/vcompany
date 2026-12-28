#!/usr/bin/env python3
"""verify-kit-run.py — 第二席「仅凭文档即可复跑」的单测执行器（TSK-DEL-0344）

kit 四要素（每个已验收单一份，放 reports/verify-kits/<task_id>.json）：
  1) interpreter  解释器绝对路径（含依赖已装说明）
  2) cases        用例文件相对路径列表（部署树/工作树内）
  3) command      一键命令（模板，{interp}/{cases} 会被替换）
  4) expected     期望结果（用例数、通过数、可选必须出现的字样）

用法：
  python3 tools/verify-kit-run.py --task TSK-DSH-EXAM3-20261118-155456        # 跑并落痕
  python3 tools/verify-kit-run.py --list                                      # 列出所有 kit
  python3 tools/verify-kit-run.py --task X --json                             # 机器可读

留痕：reports/evidence/verify-kit-<task_id>-<ts>.log（时间/解释器/用例数/通过数/原文尾部）
退出码：0=符合 expected；2=不符合；4=kit/环境问题
"""
from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import re
import shlex
import subprocess
import sys

ROOT = "/home/cx/dptest"
KIT_DIR = os.path.join(ROOT, "reports", "verify-kits")
EVID = os.path.join(ROOT, "reports", "evidence")


def load_kit(task: str) -> dict:
    p = os.path.join(KIT_DIR, "%s.json" % task)
    if not os.path.isfile(p):
        raise SystemExit("缺 kit：%s（四要素：interpreter/cases/command/expected）" % p)
    return json.load(open(p, encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cwd", default="")
    a = ap.parse_args()

    os.makedirs(KIT_DIR, exist_ok=True)
    kits = sorted(glob.glob(os.path.join(KIT_DIR, "*.json")))
    if a.list or not a.task:
        for k in kits:
            d = json.load(open(k, encoding="utf-8"))
            print("%-42s %s  cases=%d  expected=%s" % (
                d.get("task_id"), os.path.basename(d.get("interpreter", "?")),
                len(d.get("cases") or []), json.dumps(d.get("expected") or {}, ensure_ascii=False)))
        if not kits:
            print("（还没有 kit：%s/*.json）" % KIT_DIR)
        return 0

    kit = load_kit(a.task)
    interp = kit["interpreter"]
    cases = kit.get("cases") or []
    _cwd0 = a.cwd or kit.get("cwd") or ROOT
    missing = [c for c in cases
               if not any(os.path.isfile(os.path.join(base, c)) for base in (_cwd0, ROOT))]
    if not os.path.isfile(interp):
        print("解释器不存在：", interp); return 4
    if missing:
        print("缺少用例文件：", missing); return 4

    cmd = kit.get("command") or "{interp} -m pytest {cases} -q"
    cmd = cmd.replace("{interp}", shlex.quote(interp)).replace("{cases}", " ".join(shlex.quote(c) for c in cases))
    cwd = a.cwd or kit.get("cwd") or ROOT
    t0 = datetime.datetime.now().astimezone()
    p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True)
    tail = (p.stdout or "") + (p.stderr or "")

    m = re.search(r"(\d+) passed", tail)
    passed = int(m.group(1)) if m else 0
    mf = re.search(r"(\d+) failed", tail)
    failed = int(mf.group(1)) if mf else 0
    exp = kit.get("expected") or {}
    ok = (p.returncode == 0
          and passed >= int(exp.get("min_passed") or 0)
          and failed <= int(exp.get("max_failed") or 0)
          and all(str(s) in tail for s in (exp.get("must_contain") or [])))
    result = {"task_id": a.task, "run_at": t0.isoformat(timespec="seconds"),
              "interpreter": interp, "command": cmd, "cwd": cwd,
              "exit_code": p.returncode, "passed": passed, "failed": failed,
              "expected": exp, "ok": ok, "tail": tail.strip().splitlines()[-6:]}

    os.makedirs(EVID, exist_ok=True)
    ts = t0.strftime("%Y%m%d-%H%M%S")
    logp = os.path.join(EVID, "verify-kit-%s-%s.log" % (a.task, ts))
    with open(logp, "w", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")

    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("kit=%s  interpreter=%s" % (a.task, interp))
        print("cmd=%s" % cmd)
        print("结果：passed=%d failed=%d exit=%d  期望=%s  → %s"
              % (passed, failed, p.returncode, json.dumps(exp, ensure_ascii=False),
                 "PASS" if ok else "FAIL"))
        print("留痕：%s" % logp)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
