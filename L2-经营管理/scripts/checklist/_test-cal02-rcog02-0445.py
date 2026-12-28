#!/usr/bin/env python3
"""TSK-DEL-0445 负例回归：CAL-02/R-COG-02 判据必须**有区分力**（不是恒真/恒假）。

每条判据配一个反例；A5 是"元反例"：改阈值文件必须让同一份结果翻转 ⇒ 证明阈值是数据驱动的，
不是硬编码在代码里。跑法：python3 scripts/checklist/_test-cal02-rcog02-0445.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cal02_rcog02 as C  # noqa: E402

fails: list[str] = []


def chk(name: str, cond: bool, detail="") -> None:
    print(("  PASS  " if cond else "  FAIL  ") + name + (f" | {detail}" if detail else ""))
    if not cond:
        fails.append(name)


TH = C.load_thresholds()
VER = C.baseline_version() or "TEST-VER"


def rec(**kw):
    base = {"topK": TH["topK"], "thr": TH["thr"], "aHits": TH["aHits"],
            "bFalse": TH["bFalse"], "p95Tok": TH["p95TokMax"],
            "baseline_version": VER}
    base.update(kw)
    return {"best": {k: base[k] for k in ("topK", "thr", "aHits", "bFalse", "p95Tok")},
            "baseline_version": base["baseline_version"]}


print("== A1 干净结果必须绿（否则判据恒红=坏判据）")
ok, bad, _ = C.evaluate(rec(), TH)
chk("A1 clean ⇒ PASS", ok, bad)

print("== A2–A4 三个注入退化必须红，且点名对应项（T1/F1–F3）")
ok, bad, _ = C.evaluate(rec(aHits=4), TH)
chk("A2 F1 aHits 5→4 ⇒ FAIL", not ok and any("aHits" in b for b in bad), bad)
ok, bad, _ = C.evaluate(rec(bFalse=1), TH)
chk("A3 F2 bFalse 0→1 ⇒ FAIL", not ok and any("bFalse" in b for b in bad), bad)
ok, bad, _ = C.evaluate(rec(p95Tok=5000), TH)
chk("A4 F3 p95 4096→5000 ⇒ FAIL", not ok and any("p95Tok" in b for b in bad), bad)

print("== A5 元反例：改阈值文件 ⇒ 同一结果翻转（证明阈值非硬编码）")
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "th.json"
    t2 = dict(TH)
    t2["aHits"] = 4
    p.write_text(json.dumps(t2), encoding="utf-8")
    ok2, bad2, _ = C.evaluate(rec(aHits=4), C.load_thresholds(p))
    chk("A5 阈值 aHits=4 时同结果转 PASS", ok2, bad2)

print("== A6 best 组合偏离基线 ⇒ FAIL（改组合须走审批）")
ok, bad, _ = C.evaluate(rec(topK=8), TH)
chk("A6 topK 偏离 ⇒ FAIL", not ok and any("best 组合" in b for b in bad), bad)

print("== A7 版本号缺失 ⇒ FAIL（版本号唯一真源）")
ok, bad, _ = C.evaluate(rec(baseline_version=""), TH)
chk("A7 缺 version ⇒ FAIL", not ok and any("version" in b for b in bad), bad)

print("== A8 材料不可用 ≠ 不达标（rc=2 与 rc=1 分开）")
rc = C.main(["--result", "/nonexistent/result.json"])
chk("A8 缺材料 rc=2", rc == 2, rc)


print("== A9 P1 整改：真实 CLI 路径下漏写版本号 ⇒ rc=2（旧实现会回填当前版本号并通过）")
with tempfile.TemporaryDirectory() as td:
    r = rec()
    r["baseline_version"] = ""
    f = Path(td) / "m8.json"
    f.write_text(json.dumps(r), encoding="utf-8")
    rc = C.main(["--result", str(f)])
chk("A9 无版本号 rc=2（禁止回填）", rc == 2, rc)

print("== A10 P1 整改：版本号与当前基线不一致 ⇒ rc=1 且点名「版本错配」")
old = "V-OLD-BASELINE-0"
with tempfile.TemporaryDirectory() as td:
    f = Path(td) / "m9.json"
    f.write_text(json.dumps(rec(baseline_version=old)), encoding="utf-8")
    rcv = C.main(["--result", str(f)])
ok, bad, _ = C.evaluate(rec(baseline_version=old), TH, current_version=VER)
chk("A10 版本错配 rc=1 并点名", rcv == 1 and not ok and any("版本错配" in b for b in bad), (rcv, bad))

print("== A11 P2 整改：坏件缺字段 ⇒ rc=2 点名缺项（不得退化成 rc=1「aHits None != 5」）")
with tempfile.TemporaryDirectory() as td:
    r = rec()
    r["best"].pop("aHits")
    f = Path(td) / "m7.json"
    f.write_text(json.dumps(r), encoding="utf-8")
    rcq = C.main(["--result", str(f)])
    probs = C.validate(r)
chk("A11 缺 best.aHits ⇒ rc=2 且点名", rcq == 2 and any("best.aHits" in x for x in probs), (rcq, probs))

print()
print(f"结果：{'全部通过' if not fails else '失败 ' + str(len(fails)) + ' 条：' + ', '.join(fails)}")
sys.exit(0 if not fails else 1)
