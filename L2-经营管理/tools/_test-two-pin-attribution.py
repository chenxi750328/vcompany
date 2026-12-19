#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：双钉 + 2×2 归因（陈方弦 2026-11-29T01:58 §三）。

他的铁句：**两个 sha 只回答了"谁变了"，没回答"这个差值该记给谁" —— 后者需要一张 2×2。**
四格：
  (输入否, 代码否) 而数变了 ⇒ **NONDETERMINISTIC**（最贵的一格：数字是被环境凑出来的，作废）
  (输入是, 代码否) ⇒ ATTRIB_INPUT（条文/数据改了）
  (输入否, 代码是) ⇒ ATTRIB_CODE（谓词改了）
  (输入是, 代码是) ⇒ UNATTRIBUTABLE（只许写"变了 N"，不许写"因为 X 变了"）
二阶 C：闭合断言的总和必须来自**另一来源**（他的 §四）——同源求和只证明加法没错。
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CENSUS = os.path.join(ROOT, "tools", "history-absence-census.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def mkledger(d, nok=2, nabsent=1):
    p = os.path.join(d, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for i in range(nok):
            f.write(json.dumps({"id": "OK%d" % i, "change_history": [{"ts": "x", "action": "a"}]}) + "\n")
        for i in range(nabsent):
            f.write(json.dumps({"id": "NO%d" % i}) + "\n")
    return p


def run(ledger, baseline=None):
    cmd = [sys.executable, CENSUS, "--json"] + (["--baseline", baseline] if baseline else [])
    r = subprocess.run(cmd, capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=ledger), cwd=ROOT, timeout=120)
    return r.returncode, json.loads(r.stdout or "{}")


def main():
    d = tempfile.mkdtemp(); led = mkledger(d)
    print("一阶：无基线时自带双钉")
    rc, j = run(led)
    pin = j.get("pin") or {}
    ck("pin 同时有 input_sha 与 code_sha 且 value 在 pin 里",
       bool(pin.get("input_sha")) and bool(pin.get("code_sha")) and pin.get("value") == 1, pin)

    print("\n二阶 A：(输入否, 代码否) 而数变了 ⇒ NONDETERMINISTIC（数作废）")
    b = os.path.join(d, "b1.json")
    json.dump({"pin": dict(pin, value=99)}, open(b, "w"))
    rc, j = run(led, b)
    ck("verdict=NONDETERMINISTIC", j.get("attribution", {}).get("verdict") == "NONDETERMINISTIC",
       j.get("attribution", {}).get("verdict"))

    print("\n二阶 B：只有代码 sha 变 ⇒ ATTRIB_CODE（谓词改了）")
    json.dump({"pin": dict(pin, code_sha="deadbeef0000", value=99)}, open(b, "w"))
    rc, j = run(led, b)
    ck("verdict=ATTRIB_CODE", j.get("attribution", {}).get("verdict") == "ATTRIB_CODE",
       j.get("attribution", {}).get("verdict"))

    print("\n二阶 B2：只有输入 sha 变 ⇒ ATTRIB_INPUT（数据/条文改了）")
    json.dump({"pin": dict(pin, input_sha="cafebabe0000", value=99)}, open(b, "w"))
    rc, j = run(led, b)
    ck("verdict=ATTRIB_INPUT", j.get("attribution", {}).get("verdict") == "ATTRIB_INPUT",
       j.get("attribution", {}).get("verdict"))

    print("\n二阶 B3：两个都变 ⇒ UNATTRIBUTABLE（只许写『变了 N』）")
    json.dump({"pin": dict(pin, input_sha="cafebabe0000", code_sha="deadbeef0000", value=99)}, open(b, "w"))
    rc, j = run(led, b)
    ck("verdict=UNATTRIBUTABLE", j.get("attribution", {}).get("verdict") == "UNATTRIBUTABLE",
       j.get("attribution", {}).get("verdict"))

    print("\n二阶 B4：数没变 ⇒ SAME_VALUE（不许报成归因）")
    json.dump({"pin": dict(pin)}, open(b, "w"))
    rc, j = run(led, b)
    ck("verdict=SAME_VALUE", j.get("attribution", {}).get("verdict") == "SAME_VALUE",
       j.get("attribution", {}).get("verdict"))

    print("\n二阶 C：分档闭合必须与**另一来源**对账（他的 §四）")
    rc, j = run(led)
    ck("absent_total == absent_independent 且 closure_reconciled=true",
       j.get("absent_total") == j.get("absent_independent") and j.get("closure_reconciled") is True,
       (j.get("absent_total"), j.get("absent_independent")))

    print("\n三阶 变异：让分类器把 overwritten 记成 ok ⇒ 三档总和 与 独立谓词 不再相等 ⇒ rc=23")
    # 造一张 overwritten 卡（前行有内容、末行 []）
    led2 = os.path.join(d, "reg2.jsonl")
    with open(led2, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "OK1", "change_history": [{"ts": "x", "action": "a"}]}) + "\n")
        f.write(json.dumps({"id": "OV", "change_history": [{"ts": "x", "action": "a"}]}) + "\n")
        f.write(json.dumps({"id": "OV", "change_history": []}) + "\n")
    rc0, j0 = run(led2)
    ck("正常实现：overwritten=1 且 closure_reconciled=true",
       j0.get("dist", {}).get("overwritten") == 1 and j0.get("closure_reconciled") is True,
       (j0.get("dist"), j0.get("closure_reconciled")))
    src = open(CENSUS, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-census-%d.py" % os.getpid())
    open(mut, "w", encoding="utf-8").write(src.replace(
        '    if ever_content:\n        return "overwritten"',
        '    if ever_content:\n        return "ok"', 1))
    try:
        r = subprocess.run([sys.executable, mut, "--json"], capture_output=True, text=True,
                           env=dict(os.environ, TASK_REGISTRY=led2), cwd=ROOT, timeout=120)
        jm = json.loads(r.stdout or "{}")
        ck("变异体：closure_reconciled=false 且 rc=23（判据对『分类器少数』敏感）",
           jm.get("closure_reconciled") is False and r.returncode == 23,
           (jm.get("closure_reconciled"), r.returncode, jm.get("absent_total"), jm.get("absent_independent")))
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
