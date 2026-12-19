#!/usr/bin/env python3
"""
WO 验收标准审计（只读，2026-10-05）
====================================
边界：vcompany 不是我的项目，我只读，不写。本脚本不修改任何 vcompany 文件。

输出：哪些 WO 缺验收标准 / 缺可执行 command / 缺 expect / 只有存在性验收。

用法：
  python3 tools/wo-audit.py                 # 报告
  python3 tools/wo-audit.py --json          # 机器可读
"""
import argparse
import json
import re
import sys

VC_WOS = "/home/cx/vcompany/data/work-orders"
WEAK = re.compile(r"^\s*(test -[fs]|ls |echo|cat >|true)\b")
DRAFT = {"draft"}


def audit():
    rows = []
    for name in sorted(__import__("os").listdir(VC_WOS)):
        if not name.endswith(".json"):
            continue
        d = json.loads(open(__import__("os").path.join(VC_WOS, name), encoding="utf-8").read())
        v = d.get("verification") or []
        miss = []
        if d.get("status") not in DRAFT and not v:
            miss.append("no_verification")
        if v and not any(x.get("command") for x in v):
            miss.append("no_command")
        if v and not any(x.get("expect") for x in v):
            miss.append("no_expect")
        if len(v) == 1 and WEAK.match(v[0].get("command") or ""):
            miss.append("weak_only")
        rows.append({"wo_id": d.get("id"), "status": d.get("status"), "kind": d.get("kind"), "missing": miss})
    return rows


if __name__ == "__main__":
    rows = audit()
    bad = [r for r in rows if r["missing"]]
    if "--json" in sys.argv:
        print(json.dumps({"total": len(rows), "violations": bad}, ensure_ascii=False))
    else:
        print(f"WO 总数 {len(rows)}，缺验收标准 {len(bad)}")
        for r in bad:
            print(f"  {r['wo_id']:34} status={r['status']:20} 缺: {', '.join(r['missing'])}")
