#!/usr/bin/env python3
"""对抗用例 8 的三阶自证：终态折叠，不把历史行当成当前缺口。"""
import importlib.util, json, tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "adv_fold", "/home/cx/dptest/.worktrees/tsk-0969/tools/cog-adversarial-acceptance.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def run(rows):
    d = Path(tempfile.mkdtemp())
    p = d / "reviews-site" / "data"
    p.mkdir(parents=True)
    (p / "closes.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    m.BASE = str(d)
    return m.adv_mutation_unsigned_close()

fail = 0

# 一阶：终态仍无签字 ⇒ 红
r = run([{"doc": "D", "target": "1", "status": "closed"}])
if r["result"] == "FAIL" and "终态坏签字闭环数=1" in r["evidence"]:
    print("✅ 一阶：终态无签字 ⇒ 红")
else:
    print("❌ 一阶", r); fail += 1

# 二阶：旧的无签字行被后一行独立核验盖住 ⇒ 绿，但 union 参考不为 0
rows = [
    {"doc": "D", "target": "1", "status": "closed"},
    {"doc": "D", "target": "1", "status": "closed", "signed_by": "提出人", "verified_by_ag": "陈正齐"},
]
r = run(rows)
if r["result"] == "PASS" and "union 全部行(参考)=1" in r["evidence"]:
    print("✅ 二阶：终态已核验 ⇒ 绿，历史行留在 union")
else:
    print("❌ 二阶", r); fail += 1

# 三阶：VP 代签且无依据、无第二席 ⇒ 仍红（收紧不是放过）
r = run([{"doc": "D", "target": "1", "status": "closed", "signed_by": "陈小九-VP"}])
if r["result"] == "FAIL":
    print("✅ 三阶：VP 代签无依据 ⇒ 红")
else:
    print("❌ 三阶", r); fail += 1

print(f"--- 自证 fail={fail} ⇒ {'PASS' if fail == 0 else 'FAIL'}")
raise SystemExit(fail)
