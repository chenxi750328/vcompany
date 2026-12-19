#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-dec-rerule.py — TSK-DEL-0448 回归：DEC 受控重裁边

T1 无 --rerule 的 ruled→pending 必须被拒（rc=23 / E_RERULE_FLAG_REQUIRED）
T2 带 --rerule+reason 可回台；原 ruling 保留，新行带 rerule_from/rerule_reason；note 六段落盘
T3 六段不全仍拒（rc=20 / E_RULING_SIX_SECTIONS_MISSING）
T4 --rerule 用在非 ruled→pending 必须被拒（rc=23 / E_RERULE_INVALID）
"""
import json, os, subprocess, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIX = """【问题】测试卡重裁边。
【背景】验证受控重裁。
【描述】ruled→pending 裸流转应拒。
【根因】状态机缺边。
【措施】加 --rerule 与 reason。
【决策建议】A：重裁。"""


def row(note=SIX):
    return {"id": "TSK-DEC-TEST-RERULE", "category": "DEC", "title": "测试重裁边",
            "status": "ruled", "owner_seat": "chenxiaojiu",
            "created_ts": "2026-11-20T00:00:00+08:00", "acceptance_criteria": "测试",
            "note": note, "options": [{"label": "A", "detail": "重裁"}],
            "ruling": {"status": "decided", "decision": "A", "by": "总裁",
                       "at": "2026-11-23T10:00:00+08:00", "note": "A"}}


def run(reg, args):
    env = dict(os.environ, TASK_REGISTRY=reg)
    p = subprocess.run([sys.executable, os.path.join(BASE, "tools/task-update.py"),
                        "--id", "TSK-DEC-TEST-RERULE"] + args,
                       cwd=BASE, env=env, capture_output=True, text=True)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        out = {}
    return p.returncode, out


def main():
    ok = 0
    with tempfile.TemporaryDirectory() as td:
        reg = os.path.join(td, "reg.jsonl")
        open(reg, "w").write(json.dumps(row(), ensure_ascii=False) + "\n")

        rc, out = run(reg, ["--status", "pending", "--reason", "0385=A"])
        assert rc == 23 and out.get("code") == "E_RERULE_FLAG_REQUIRED", (rc, out)
        ok += 1

        rc, out = run(reg, ["--status", "pending", "--rerule", "--reason", "0385=A"])
        assert rc == 0 and out.get("success"), (rc, out)
        rows = [json.loads(l) for l in open(reg)]
        old, new = rows[0], rows[-1]
        assert new["status"] == "pending"
        assert new.get("rerule_from") == "ruled" and new.get("rerule_reason") == "0385=A"
        assert old.get("ruling") == row()["ruling"]
        assert new.get("ruling") == {"status": "pending"}
        assert new.get("note") == SIX
        ok += 1

        bad = os.path.join(td, "bad.jsonl")
        open(bad, "w").write(json.dumps(row("只有一句话"), ensure_ascii=False) + "\n")
        rc, out = run(bad, ["--status", "pending", "--rerule", "--reason", "0385=A"])
        assert rc == 20 and out.get("code") == "E_RULING_SIX_SECTIONS_MISSING", (rc, out)
        ok += 1

        rc, out = run(reg, ["--status", "executed", "--rerule", "--reason", "0385=A"])
        assert rc == 23 and out.get("code") == "E_RERULE_INVALID", (rc, out)
        ok += 1

        # T5：已回台但 ruling 还挂 decided 的残留，显式修复
        fixreg = os.path.join(td, "fix.jsonl")
        r = row()
        r.update({"status": "pending", "rerule_from": "ruled", "rerule_reason": "0385=A",
                  "ruling": {"status": "decided", "decision": "A", "by": "总裁",
                             "at": "2026-11-23T10:00:00+08:00", "note": "A"}})
        open(fixreg, "w").write(json.dumps(r, ensure_ascii=False) + "\n")
        rc, out = run(fixreg, ["--status", "pending", "--rerule-fix", "--reason", "0385=A 残留修复"])
        assert rc == 0 and out.get("success"), (rc, out)
        fx = [json.loads(l) for l in open(fixreg)][-1]
        assert fx.get("ruling") == {"status": "pending"} and fx.get("rerule_fix_reason")
        ok += 1
    print("PASS %d/5" % ok)


if __name__ == "__main__":
    main()
