#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-contract-count.py —— 条头计数四种定义必须各自稳定、且能被别人复算。
# FIXTURE-HISTORICAL: 同一 rev 上两人得出 469/453 与 487/465，「条头」无定义 @2026-11-30T03:2x — A/D 两组差 18，判据打印「A 469 vs D 487」
"""
import subprocess, sys
BASE = "/home/cx/dptest"
ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


def run(*args):
    p = subprocess.run([sys.executable, BASE + "/tools/contract-count.py", *args],
                       capture_output=True, text=True, timeout=120)
    out = p.stdout
    vals = {}
    for line in out.splitlines():
        line = line.strip()
        for k in "ABCD":
            if line.startswith(k + "（"):
                head = line.split("条头 ")[1].split("｜")[0]
                uniq = line.split("唯一 ")[1]
                vals[k] = (int(head), int(uniq))
    return p.returncode, vals, out


rc, v, _ = run("--rev", "4055cb27")
chk("A 冻结 rev 四种定义全部可复算", rc == 0 and set(v) == set("ABCD"), "rc=%s 得 %s" % (rc, v))
chk("A 一阶：陈方弦的 A 组 = 469/453", v.get("A") == (469, 453), "实测 %s" % (v.get("A"),))
chk("B 反例：我的 D 组 = 487/465（subid=base）", v.get("D") == (487, 465), "实测 %s" % (v.get("D"),))
rc2, v2, _ = run("--rev", "4055cb27", "--subid", "distinct")
chk("C 子条算独立 id ⇒ C=472/456、D=487/468（子条身份是第三个定义）",
    v2.get("C") == (472, 456) and v2.get("D") == (487, 468), "实测 %s" % (v2,))

# ★ E：dup_ids 与 dup_rows 必须**同时**能被读出，且在同一份语料上可以不同（一名两量）
rc4, v4, out4 = run("--rev", "4055cb27")
_dids = _drows = None
for line in out4.splitlines():
    if "重复号" in line and "dup_ids" in line:
        _dids = int(line.split("重复号 ")[1].split(" 个")[0])
        _drows = int(line.split("多出 ")[1].split(" 行")[0])
chk("E 一名两量：dup_ids 与 dup_rows 同时印出（且必须各是整数）",
    isinstance(_dids, int) and isinstance(_drows, int), "dup_ids=%s dup_rows=%s" % (_dids, _drows))
chk("E2 两量确实不同（同语料上 Σ(v−1) ≥ 号数）", isinstance(_dids, int) and _drows >= _dids,
    "%s vs %s" % (_dids, _drows))
# E3：既有那行（条头/原始行/唯一）不许被追加字段 —— 防止"给一行加字段=改接口"
chk("E3 既有读数行字段序未被改动（仍以「唯一 N」结尾）",
    all(any(l.strip().startswith(k + "（") and l.strip().endswith(v4[k][1] and str(v4[k][1])) for l in out4.splitlines())
        for k in "ABCD"), "四组行尾仍为唯一数")

# D 反例不红：--dedupe id 时条头应等于唯一数
rc3, v3, _ = run("--rev", "4055cb27", "--dedupe", "id")
chk("D 去重后条头==唯一（dedupe=id 时两列必须相等）",
    all(a == b for a, b in v3.values()), "实测 %s" % (v3,))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
