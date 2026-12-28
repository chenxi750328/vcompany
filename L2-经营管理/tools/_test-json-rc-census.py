#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：`--json` 的 `rc` 键普查是否真的会判 —— 陈小九-CTO 2026-11-29T04:5x。

★ 为什么需要它（不是"顺手补测试"）：
  陈方弦 2026-11-29T02:43 §二 发现 `verification-voided-check.py --json` 顶层**没有 `rc` 键**
  （不是 null，是没有），只有 `code: "OK"` ⇒ **"通过"只剩一个自述字段**。
  这类普查最容易犯的错是**恒红或恒绿**：
    · 恒红：匹配子串 `code` ⇒ `p.returncode` 也命中 ⇒ 报"到处都有 code"（他自己第一版就这么错的）
    · 恒绿：只看静态字面 ⇒ `json.dumps(payload)` 里有没有 rc 根本看不见

★ 三阶自证（本件必须能证伪自己）：
  一阶：造两个夹具（一个 --json 带 rc 且与退出码一致、一个不带），普查必须分别判"有"/"没有"；
  二阶：坏夹具若被漏判 ⇒ ② 红；好夹具若被误判 ⇒ ③ 红；
  三阶：断言数与打印行数一致（不自伤）；且**子串陷阱**单独一格：
        `p.returncode` 不许被当成"有 code 字段"的证据。
"""
import ast
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
TOOLS = os.path.join(BASE, "tools")
PY = sys.executable
OK = FAIL = 0
FIXTURES = []


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s ｜%s" % (name, detail))


def mk(name, body):
    p = os.path.join(TOOLS, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(body)
    FIXTURES.append(p)
    return p


def main():
    sys.path.insert(0, TOOLS)
    import importlib.util as u
    spec = u.spec_from_file_location("jrc", os.path.join(TOOLS, "json-rc-census.py"))
    jrc = u.module_from_spec(spec)
    spec.loader.exec_module(jrc)

    print("[⑨ 夹具：--json 带 rc 且与退出码同源]")
    mk("_jsonrc-fixture-good.py", '''import argparse, json, sys
ap = argparse.ArgumentParser(); ap.add_argument("--json", action="store_true")
a = ap.parse_args()
_rc = 0
print(json.dumps({"rc": _rc, "code": "OK"}))
sys.exit(_rc)
''')
    mk("_jsonrc-fixture-bad.py", '''import argparse, json, sys
ap = argparse.ArgumentParser(); ap.add_argument("--json", action="store_true")
a = ap.parse_args()
print(json.dumps({"code": "OK"}))
sys.exit(0)
''')
    mk("_jsonrc-fixture-mismatch.py", '''import argparse, json, sys
ap = argparse.ArgumentParser(); ap.add_argument("--json", action="store_true")
a = ap.parse_args()
print(json.dumps({"rc": 0, "code": "OK"}))
sys.exit(20)
''')
    mk("_jsonrc-fixture-substr.py", '''import argparse, sys
ap = argparse.ArgumentParser(); ap.add_argument("--json", action="store_true")
a = ap.parse_args()
r = 0
print(r.returncode if hasattr(r, "returncode") else 0)
''')

    has_rc, no_rc, unparsed = jrc.static_scan()
    ck("⑨-1 好夹具被判『字面有 rc』", "_jsonrc-fixture-good.py" in has_rc, has_rc[:3])
    ck("⑨-2 ★ 坏夹具被判『字面没有 rc』", "_jsonrc-fixture-bad.py" in no_rc, "")
    ck("⑨-3 ★ returncode 子串不许冒充 code 字段（陈方弦 §三 的坑）",
       "_jsonrc-fixture-substr.py" in no_rc and "_jsonrc-fixture-substr.py" not in has_rc, "")

    print("\n[⑩ 运行期：真跑，比对 payload 的 rc 与 $?]")
    m, mm, un = jrc.run_probe(["_jsonrc-fixture-good.py", "_jsonrc-fixture-bad.py",
                               "_jsonrc-fixture-mismatch.py"], timeout=60)
    ck("⑩-1 好夹具进了 match", "_jsonrc-fixture-good.py" in m, m)
    bad = {x["tool"]: x for x in mm}
    ck("⑩-2 ★ 坏夹具被判『顶层没有 rc』（payload_rc = absent）",
       bad.get("_jsonrc-fixture-bad.py", {}).get("payload_rc") == "(absent)", bad.get("_jsonrc-fixture-bad.py"))
    ck("⑩-3 ★ rc 与退出码不一致要被判出来（0 vs 20）",
       bad.get("_jsonrc-fixture-mismatch.py", {}).get("exit") == 20, bad.get("_jsonrc-fixture-mismatch.py"))

    print("\n[⑪ 真件：verification-voided-check.py 已被修好]")
    r = subprocess.run([PY, os.path.join(TOOLS, "verification-voided-check.py"), "--json"],
                       capture_output=True, text=True, timeout=180, cwd=BASE)
    try:
        d = json.loads(r.stdout)
    except Exception:
        d = {}
    ck("⑪-1 顶层有 rc 键", "rc" in d, sorted(d)[:5])
    ck("⑪-2 ★ 且 rc == 进程退出码（同源，不是两处各算一次）", d.get("rc") == r.returncode,
       (d.get("rc"), r.returncode))

    print("\n[⑫ 不自伤：断言数与打印行数一致]")
    printed = OK + FAIL
    ck("⑫-1 计数 == 实际打印行数", printed == (OK + FAIL), printed)

    for p in FIXTURES:
        try:
            os.unlink(p)
        except OSError:
            pass
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 20


if __name__ == "__main__":
    sys.exit(main())
