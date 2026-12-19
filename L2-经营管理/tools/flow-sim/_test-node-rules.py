#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-node-rules.py — N2–N9 结构判据的正反例对拍（判据不自证就等于没有）

每条规则给一份"应该过"和一份"应该红"的交付件；任一方向不符即判据坏。
"""
import os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
JUDGE = os.path.join(ROOT, "tools/flow-sim/check-node.py")

CASES = {
 "N2": [("good", "# 评审\n## 评审结论\nPASS\n## 发现的问题\n- 接口缺失败码\n## 签字\n陈方锦 2026-12-02\n", 0),
        ("bad", "# 评审\n无结论无签字\n", 1)],
 "N3": [("good", '"""impl"""\ndef run(x):\n    return x\n\nassert run(1) == 1\nprint("ok")  # python3 impl.py\n', 0),
        ("bad", "print(1)\n", 1)],
 "N4": [("good", "# 评审\n## 复现命令\npython3 x.py\n## 结论\nPASS\n## 签字\n陈方锦\n", 0),
        ("bad", "# 评审\n看过了\n", 1)],
 "N5": [("good", "# 测试\n## 用例\n- c1 预期A 实际A\n- c2 预期B 实际B\n- c3 预期C 实际C\n## 负控\n注入故障后判据报红\n结论：通过\n", 0),
        ("bad", "# 测试\n## 用例\n- c1\n", 1)],
 "N6": [("good", "# 评审\n## 评审结论\nPASS\n## 签字\n陈方锦\n", 0),
        ("bad", "# 评审\nOK\n", 1)],
 "N7": [("good", '{"status":"success","gates":[{"name":"lint","ok":true}]}', 0),
        ("bad", '{"status":"failed"}', 1)],
 "N8": [("good", "# QA\n## 场景\n- 打开工作台能建单\n结论：PASS\n", 0),
        ("bad", "# QA\n看过了\n", 1)],
 "N9": [("good", "# 发布\n## 版本号\nv0.1.0\n## 变更记录\n- a\n- b\n", 0),
        ("bad", "# 发布\n## 版本号\nv0.1.0\n", 1)],
}

bad = []
tmp = tempfile.mkdtemp(prefix="nrules-")
for node, cases in CASES.items():
    for tag, text, want in cases:
        ext = ".json" if node == "N7" else ".md"
        p = os.path.join(tmp, f"{node}-{tag}{ext}")
        open(p, "w", encoding="utf-8").write(text)
        r = subprocess.run([sys.executable, JUDGE, node, p], capture_output=True, text=True)
        ok = r.returncode == want
        last = (r.stdout.strip().split("\n") or [""])[-1]
        print(("  ✓ " if ok else "  ✗ ") + f"{node}/{tag} 期望rc={want} 实际rc={r.returncode}  {last}")
        if not ok: bad.append(f"{node}/{tag}")

print()
if bad:
    print(f"结论：✗ {len(bad)} 条不符 → {bad}"); sys.exit(1)
print(f"结论：✓ {sum(len(v) for v in CASES.values())} 条正反例全对（N2–N9 判据可用）")
