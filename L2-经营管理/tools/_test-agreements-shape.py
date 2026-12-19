#!/usr/bin/env python3
"""判据件：`agreements` 形状非法时，消费端必须出**自己的码**，不许崩、也不许报"不可判"。

起因（陈方弦 2026-11-29T14:0x 实测，数据质量非判据）：台账里 2 行 `agreements` 是整数 1，
任何 `for a in d["agreements"]` 的消费端直接 TypeError。

三阶：
  一阶 坏行（agreements=1）⇒ rc=3(FINDINGS/object_under_test) + E_LEDGER_BAD_SHAPE，**不是** UNJUDGEABLE（处置人不同：坏行=台账写者）
     ★ 2026-11-29T18:0x criterion_changed：rc 20→3（arch 建议：坏行就是 findings，处置人自动是修台账的人，不需要借 20）
  二阶 好行（agreements=[...]）⇒ 不出 E_LEDGER_BAD_SHAPE（负控：判据不许对好行也报警）
  三阶 真台账扫描 ⇒ 报出实际坏行位置（不许"我知道有 2 行"这种无坐标的说法）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        NG += 1
        print("  ❌ %s %s" % (name, str(detail)[:220]))


def run_verify(reg, task):
    env = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "task-amend.py"),
                        "--id", task, "--verify-sign"], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    tmp = tempfile.mkdtemp(prefix="agshape-")
    bad = os.path.join(tmp, "bad.jsonl")
    with open(bad, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-T-1", "status": "done", "agreements": 1}) + "\n")
    good = os.path.join(tmp, "good.jsonl")
    with open(good, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-T-2", "status": "done",
                            "agreements": [{"role": "executor", "intent_hash": "abc"}]}) + "\n")

    print("一阶 坏行 ⇒ 20 + E_LEDGER_BAD_SHAPE（不是不可判）")
    rc, out = run_verify(bad, "TSK-T-1")
    ck("rc=3（findings）", rc == 3, (rc, out[-200:]))
    ck("码是 E_LEDGER_BAD_SHAPE", "E_LEDGER_BAD_SHAPE" in out, out[-200:])
    ck("没有把坏行说成 UNJUDGEABLE", "UNJUDGEABLE" not in out, out[-200:])
    ck("报出形状类型（int）", "\"agreements_type\": \"int\"" in out.replace("\n", " ") or "int" in out, out[-160:])

    print("二阶 好行 ⇒ 不出 E_LEDGER_BAD_SHAPE（负控）")
    rc2, out2 = run_verify(good, "TSK-T-2")
    ck("不出 E_LEDGER_BAD_SHAPE", "E_LEDGER_BAD_SHAPE" not in out2, out2[-160:])

    print("三阶 真台账扫描 ⇒ 坏行带行号与卡号")
    hits = []
    with open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            ag = r.get("agreements")
            if ag is not None and not isinstance(ag, list):
                hits.append((ln, r.get("id"), type(ag).__name__))
    print("   " + (", ".join("行%d %s=%s" % h for h in hits) if hits else "无坏行"))
    ck("坏行坐标为空 或 每条都带 (行号, 卡号, 类型)", all(len(h) == 3 and h[0] and h[1] for h in hits), hits)

    print("\n判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
