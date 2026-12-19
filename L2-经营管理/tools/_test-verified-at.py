#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-verified-at.py — verified_at 写入判据自证（三阶）

被测口径：verified_at 只在 verified_by_ag **值变化**时写/清，幂等重跑不刷新。
"""
import json, os, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPD = os.path.join(ROOT, "tools", "task-update.py")
fails = []

def check(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + ("" if cond else f"   <<< {detail}"))
    if not cond: fails.append(name)

def mkle(tmp, rows):
    p = os.path.join(tmp, "task-registry.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p

def tail(p):
    last = None
    for l in open(p, encoding="utf-8"):
        if l.strip(): last = json.loads(l)
    return last

def run(tmp, reg, *args):
    env = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID="session-test-verified-at")
    p = subprocess.run([sys.executable, UPD, *args], capture_output=True, text=True, env=env, cwd=ROOT, timeout=120)
    return p.returncode, (p.stdout + p.stderr)

BASE = {"id": "TSK-T-0001", "title": "自证卡", "status": "open", "owner_seat": "chenzhengqiu",
        "executor": "chenzhengqiu", "created_ts": "2026-12-02T10:00:00+08:00",
        "updated_ts": "2026-12-02T10:00:00+08:00", "deliverables": [{"path": "x.py", "commit": "abc1234"}],
        "test_cases": [{"index": 0, "desc": "c0"}, {"index": 1, "desc": "c1"}]}

print("【一阶·坏实现必红】没有写入路径时，verified_at 恒为空")
tmp = tempfile.mkdtemp(prefix="vat-")
try:
    reg = mkle(tmp, [BASE])
    check("初始行没有 verified_at（与现场 0369 同形）", tail(reg).get("verified_at") is None,
          str(tail(reg).get("verified_at")))
finally:
    pass

print("\n【二阶·真实现必绿】")
tmp = tempfile.mkdtemp(prefix="vat2-")
try:
    reg = mkle(tmp, [BASE])
    rc, out = run(tmp, reg, "--id", "TSK-T-0001", "--verified-by", "chenzhengqi", "--reason", "第二席独立核验")
    r1 = tail(reg)
    check("写核验人 ⇒ rc=0", rc == 0, out.strip()[-200:])
    check("verified_at 被写入", bool(r1.get("verified_at")), f"verified_at={r1.get('verified_at')!r}")
    check("verified_at 是 ISO 时间格式", str(r1.get("verified_at") or "").startswith("2026-"),
          str(r1.get("verified_at")))
    first_at = r1.get("verified_at")

    time.sleep(1.1)
    rc, out = run(tmp, reg, "--id", "TSK-T-0001", "--note", "只改备注，不动核验人")
    r2 = tail(reg)
    check("值没变 ⇒ verified_at 不被刷新（幂等）", r2.get("verified_at") == first_at,
          f"{first_at} → {r2.get('verified_at')}")

    rc, out = run(tmp, reg, "--id", "TSK-T-0001", "--clear-verified-by", "--reason", "复核发现自签，撤销")
    r3 = tail(reg)
    check("撤销核验 ⇒ verified_at 清空", r3.get("verified_at") is None, str(r3.get("verified_at")))
    check("撤销核验 ⇒ verified_by_ag 为 null", r3.get("verified_by_ag") is None, str(r3.get("verified_by_ag")))
finally:
    pass

print("\n【三阶·负控】判据不能恒绿")
tmp = tempfile.mkdtemp(prefix="vat3-")
try:
    reg = mkle(tmp, [BASE])
    rc, out = run(tmp, reg, "--id", "TSK-T-0001", "--note", "只改备注")
    r = tail(reg)
    check("从未核验的单，verified_at 必须为空（不能因为任何写入就盖章）",
          r.get("verified_at") is None, str(r.get("verified_at")))
    check("同一张单从未核验时 verified_by_ag 也应为空", r.get("verified_by_ag") in (None, ""),
          str(r.get("verified_by_ag")))
finally:
    pass

print()
if fails:
    print(f"结论：✗ {len(fails)} 条不通过 → {fails}"); sys.exit(1)
print("结论：✓ 全部通过（verified_at 有写入路径、幂等、可清空、不恒真）")
