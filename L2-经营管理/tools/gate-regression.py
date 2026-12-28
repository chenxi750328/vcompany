#!/usr/bin/env python3
"""门禁回归 + 双真源漂移检查（2026-11-11 审计建议，总裁同意）。

两件事：
  1) 金反例集：每道 role-gate 门禁，允许者必须 PASS，非允许者必须 FAIL。
     —— 2026-11-11 事故根因就是「只有正例没有反例」，qa 席被列进测试后
        连续多天放行错误派单，没人发现。
  2) 双真源比对：role-gate 的 ROLE_POLICY 与编制表 docs/02-org/smartag编制表_V1.md
     是两份手工维护的真源，必然漂移；机械比对让漂移暴露。

用法：
  python3 tools/gate-regression.py            # 跑全部，退出码 0=全绿
  python3 tools/gate-regression.py --json
  python3 tools/gate-regression.py --quiet    # 只输出失败项
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys

BASE = "/home/cx/dptest"
ROLE_GATE = os.path.join(BASE, "tools/role-gate.py")
ROSTER = os.path.join(BASE, "docs/02-org/smartag编制表_V1.md")
LOG = os.path.join(BASE, "reports/gate-regression.jsonl")


def load_policy():
    """从 role-gate.py 源码解析 ROLE_POLICY。"""
    src = open(ROLE_GATE, encoding="utf-8").read()
    m = re.search(r"ROLE_POLICY\s*=\s*\{(.*?)\n\}", src, re.S)
    if not m:
        raise SystemExit("无法解析 ROLE_POLICY")
    pol = {}
    for line in m.group(1).split("\n"):
        mm = re.match(r'\s*"([^"]+)":\s*\[([^\]]*)\]', line)
        if mm:
            pol[mm.group(1)] = [x.strip().strip('"') for x in mm.group(2).split(",") if x.strip()]
    return pol


def load_roster():
    """从编制表解析 ag_id → 有效角色。

    表头（docs/02-org/smartag编制表_V1.md:11）：
      | AG ID | 显示名 | **编制角色** | 参与项目 | **roster 席位** | 旧ID/别名 | L1 文件 | ...

    编制表第 56 行要求：「两者不一致 → 标 ⚠ 并同时列出，不静默选边」。
    本函数的口径（2026-11-11 陈方柱 arch 席评审异议 A 采纳）：
      **编制角色列为主；该列为空（（无）/—/空）时回落 roster 席位列。**
    绝不按固定列号静默取值。
    """
    seats = {}
    if not os.path.exists(ROSTER):
        return seats
    for line in open(ROSTER, encoding="utf-8"):
        cols = [c.strip() for c in line.split("|")]
        if len(cols) < 6:
            continue
        m = re.match(r"`([A-Za-z0-9\-]+)`", cols[1])
        if not m:
            continue
        ag_id = m.group(1)
        coded_role = cols[3]        # 编制角色
        roster_seat = cols[5]       # roster 席位
        empty = ("", "（无）", "—", "-", "(无)")
        role = coded_role if coded_role not in empty else roster_seat
        seats[ag_id] = {
            "role": "" if role in empty else role,
            "coded": coded_role,
            "seat": roster_seat,
            "fell_back": coded_role in empty and roster_seat not in empty,
        }
    return seats


def run_gate(task_type, executor):
    """跑一次 role-gate，返回 (passed, output)。"""
    try:
        r = subprocess.run([sys.executable, ROLE_GATE, "--task-type", task_type,
                            "--executor", executor],
                           capture_output=True, text=True, timeout=30)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    except Exception as e:
        return None, f"EXEC_ERROR: {e}"


def check_gates(policy):
    """金反例集：允许者 PASS / 非允许者 FAIL。"""
    all_agents = sorted({a for v in policy.values() for a in v})
    results = []
    for task_type, allowed in sorted(policy.items()):
        if not allowed:
            continue
        # 正例：每个允许者都应 PASS
        for agent in allowed:
            ok, out = run_gate(task_type, agent)
            results.append({"kind": "positive", "task_type": task_type,
                            "executor": agent, "expect": "PASS", "ok": ok, "out": out})
        # 反例：随便挑一个不在允许列表里的席位，必须 FAIL
        outsiders = [a for a in all_agents if a not in allowed]
        if outsiders:
            agent = outsiders[0]
            ok, out = run_gate(task_type, agent)
            results.append({"kind": "negative", "task_type": task_type,
                            "executor": agent, "expect": "FAIL", "ok": (ok is False), "out": out})
    return results


# 任务类型 → 允许的编制表岗位【列表】。
# 注意：「岗位」≠「IPD 活动权限」。AGENTS.md 规定 TR1 需求分析由系统工程师
# 主责，所以 syseng 出现在「需求分析」里是正确的，不是漂移。
EXPECT_ROLES = {
    "测试": ["test"],
    "QA检查": ["qa"],
    "审计": ["audit"],
    "开发": ["dev"],
    "架构设计": ["arch"],
    "需求分析": ["syseng", "req"],
}


def check_drift(policy, roster):
    """双真源比对：ROLE_POLICY vs 编制表同岗位人员。"""
    by_role = {}
    for aid, info in roster.items():
        role = info["role"] if isinstance(info, dict) else info
        for r in re.split(r"[、,，\s]+", role or ""):
            r = r.strip("（） ")
            if r:
                by_role.setdefault(r, set()).add(aid)
    rows = []
    for task_type, roles in EXPECT_ROLES.items():
        if task_type not in policy:
            continue
        gate = set(policy[task_type])
        want = set()
        for role in roles:
            want |= by_role.get(role, set())
        rows.append({
            "task_type": task_type,
            "role": "+".join(roles),
            "gate": sorted(gate),
            "roster": sorted(want),
            "match": gate == want,
            "only_in_gate": sorted(gate - want),
            "only_in_roster": sorted(want - gate),
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    policy = load_policy()
    roster = load_roster()

    gates = check_gates(policy)
    drift = check_drift(policy, roster)

    bad_gates = [g for g in gates if not g["ok"]]
    bad_drift = [d for d in drift if not d["match"]]
    ok = not bad_gates

    rec = {"at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "gates_total": len(gates), "gates_failed": len(bad_gates),
           "drift_total": len(drift), "drift_mismatch": len(bad_drift),
           "status": "pass" if ok else "fail"}
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    if args.json:
        print(json.dumps({"summary": rec, "gates": gates, "drift": drift},
                         ensure_ascii=False, indent=1))
        return 0 if ok else 1

    if not args.quiet:
        print("=" * 84)
        print("一、金反例集（门禁回归）")
        print("=" * 84)
        for g in gates:
            mark = "✅" if g["ok"] else "❌"
            if args.quiet and g["ok"]:
                continue
            actual = "FAIL" if g["expect"] == "PASS" and not g["ok"] else (
                "PASS" if g["expect"] == "FAIL" and not g["ok"] else g["expect"])
            print(f" {mark} {g['kind']:<8} {g['task_type']:<10} {g['executor']:<16} "
                  f"期望 {g['expect']:<4} → 实际 {actual}")
            if not g["ok"]:
                print(f"      {g['out']}")

        print()
        print("=" * 84)
        print("二、双真源比对（role-gate ROLE_POLICY vs 编制表）")
        print("=" * 84)
        for d in drift:
            mark = "✅" if d["match"] else "⚠️"
            print(f" {mark} {d['task_type']:<10} 门禁={','.join(d['gate']) or '-':<34} "
                  f"编制表={','.join(d['roster']) or '-':<34}")
            if not d["match"]:
                if d["only_in_gate"]:
                    print(f"      门禁多出：{','.join(d['only_in_gate'])}")
                if d["only_in_roster"]:
                    print(f"      门禁缺少：{','.join(d['only_in_roster'])}")

        print()
        print("-" * 84)
        print(f"门禁回归：{len(gates)-len(bad_gates)}/{len(gates)} 通过"
              f"{'  ❌ 有失败' if bad_gates else '  ✅'}")
        print(f"双真源：{len(drift)-len(bad_drift)}/{len(drift)} 一致"
              f"{'  ⚠️ 有漂移（需裁定，不阻断门禁）' if bad_drift else '  ✅'}")
        print(f"日志：{LOG}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
