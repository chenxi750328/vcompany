#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ci-gate-registry-check.py 的 R-20261211 三阶自证（TSK-DEL-0969 · Z-G3）。

一阶：坏实现（class 空/非法、owner 空/缺）必须判红，且红因写明。
二阶：语义不变的等价改动（键序、加可选字段、顶层数组）不许骗过评分（仍绿）。
三阶：负控不许空转变绿（缺文件/坏 JSON/空清单 ⇒ 红或 rc=2），且好/坏实例判定
      必须有区分力（恒真/恒假的「打断评分」会被本阶抓住）。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.join(HERE, "ci-gate-registry-check.py")
PASS = FAIL = 0


def run(doc, want_ok):
    global PASS, FAIL
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
        path = f.name
    try:
        r = subprocess.run([sys.executable, CHECKER, "--registry", path, "--json"],
                           capture_output=True, text=True)
        parsed = json.loads(r.stdout)
        ok = parsed.get("ok")
        if ok == want_ok:
            PASS += 1
            print("  ✅ 期望 ok=%s ⇒ 实得 ok=%s" % (want_ok, ok))
        else:
            FAIL += 1
            print("  ❌ 期望 ok=%s 实得 ok=%s | %s" % (want_ok, ok, r.stdout[-160:]))
        return r.returncode, parsed
    finally:
        os.unlink(path)


def good_check(**over):
    c = {"name": "Python 语法", "source": "tools/ci.sh:16", "present_as": "run",
         "class": "阻断", "owner": "chenfangjin"}
    c.update(over)
    return c


def good_doc():
    return {"checks": [good_check()]}


print("=== 一阶：坏实现必须判红 ===")
run({"checks": [good_check(**{"class": ""})]}, False)                          # class 空
run({"checks": [good_check(**{"class": "提示"})]}, False)                       # class 非法取值
run({"checks": [good_check(owner="")]}, False)                          # owner 空（Z-G3 负控）
d = good_doc(); del d["checks"][0]["owner"]; run(d, False)              # 删 owner
d = good_doc(); del d["checks"][0]["class"]; run(d, False)              # 删 class
run({"checks": [good_check(), good_check(name="坏检查", owner="")]}, False)  # 一条坏

print("=== 二阶：等价改动不许骗过评分 ===")
base = good_check()
run({"checks": [{k: base[k] for k in reversed(list(base))}]}, True)     # 键序反转
run({"checks": [good_check(**{"class": "告警"})]}, True)                        # 另一合法 class
run({"checks": [good_check(env_artifact=False, note="x")]}, True)       # 加可选字段
run([good_check()], True)                                               # 顶层数组
run({"checks": [good_check(), good_check(name="门禁二")]}, True)         # 两条都好

print("=== 三阶：负控不许空转变绿 + 评分非恒真恒假 ===")
r = subprocess.run([sys.executable, CHECKER, "--registry", "/nonexistent/x.json", "--json"],
                   capture_output=True, text=True)
if r.returncode == 2:
    PASS += 1; print("  ✅ 文件不存在 ⇒ rc=2（工具错，非绿）")
else:
    FAIL += 1; print("  ❌ 文件不存在 rc=%s（应 2）" % r.returncode)
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
    f.write("{not json"); bad = f.name
r = subprocess.run([sys.executable, CHECKER, "--registry", bad, "--json"],
                   capture_output=True, text=True)
os.unlink(bad)
if r.returncode == 2:
    PASS += 1; print("  ✅ 坏 JSON ⇒ rc=2")
else:
    FAIL += 1; print("  ❌ 坏 JSON rc=%s（应 2）" % r.returncode)
run({"checks": []}, False)                                              # 空清单 ⇒ 红
_, gp = run(good_doc(), True)
_, bp = run({"checks": [good_check(owner="")]}, False)
if gp.get("ok") != bp.get("ok"):
    PASS += 1; print("  ✅ 好/坏实例判定有区分力（恒真/恒假会被抓）")
else:
    FAIL += 1; print("  ❌ 好/坏实例判定无区分力 ⇒ 评分被打断")

print("--- 自证结果：PASS=%d FAIL=%d ⇒ %s" % (PASS, FAIL, "ALL GREEN" if FAIL == 0 else "HAS FAIL"))
sys.exit(0 if FAIL == 0 else 1)