#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flowctl —— STEP0 流程引擎的唯一入口（v0.1.0）

设计目标：让不会读代码的人也能跑、也能查、也能审。

    python3 tools/flow-sim/flowctl.py selftest                        # ① 先自证判据没坏
    python3 tools/flow-sim/flowctl.py nodes                          # ② 看这条流程有哪些节点
    python3 tools/flow-sim/flowctl.py judge N3 <某个交付件>            # ③ 单独判一个件
    python3 tools/flow-sim/flowctl.py run --start N1 --stop-after N9 # ④ 跑链
    python3 tools/flow-sim/flowctl.py subgraph SG-CCB --params '{...}'# ⑤ 跑子图（带参实例化）
    python3 tools/flow-sim/flowctl.py scenarios                       # ⑥ 跑复杂用例（返工/驳回/CCB）
    python3 tools/flow-sim/flowctl.py report <run-dir>                # ⑦ 人读结果表

约定（写给使用者，不是写给开发）：
  * 每个节点产出一个交付件；交付件是否合格由**独立判据**判，不由执行者自己说。
  * 判据判红 → 走图上的返工边回到该回去的节点，返工意见随反馈文件交到**下一个动手的节点**。
  * 返工次数到上限 → 升级（ESCALATE），停下来交人，不无限绕。
  * 一次运行的目录里一定有：chain.json（全过程事件）、exec.jsonl（每次执行的判据原文）、
    各节点交付件、feedback-*.txt（返工意见）。**审计就看这三样，不需要看代码。**
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SIM = os.path.join(ROOT, "tools/flow-sim")
DATA = os.path.join(ROOT, "data/workflow/sim")
BRIEFS = os.path.join(DATA, "briefs")
VERSION = "0.1.1"


def sh(cmd, timeout=3600, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=timeout, env=e)
    return p.returncode, p.stdout, p.stderr


def cmd_selftest(_a):
    """判据自证：正例必须过、反例必须红。判据自己坏了，后面跑什么都是假的。"""
    print(f"flowctl v{VERSION} · 自证开始\n")
    rc1, o1, e1 = sh([sys.executable, os.path.join(SIM, "_test-node-rules.py")])
    print("[1/3] 判据正反例（16 条）")
    print((o1 + e1).strip().split("\n")[-1])
    print(f"      rc={rc1}\n")

    print("[2/3] 子图参数校验（坏参必须当场拒）")
    ok = True
    for params, why in [('{"change_id":"C1","scope":"s","attendees":["a"],"deadline":"2026-13-99"}', "deadline 不是 ISO8601"),
                        ('{"change_id":"C1","scope":"s","attendees":["a"]}', "缺 deadline")]:
        rc, o, _ = sh([sys.executable, os.path.join(SIM, "run-subgraph.py"), "--subgraph", "SG-CCB",
                       "--params", params, "--run-dir", "/tmp/flowctl-paramcheck", "--validate-only"])
        good = rc != 0
        ok &= good
        print(f"      {'✓' if good else '✗'} {why} → rc={rc}")
    print()

    print("[3/3] 节点清单可读")
    rc3, o3, _ = sh([sys.executable, os.path.join(SIM, "flowctl.py"), "nodes"])
    good3 = rc3 == 0 and "N1" in o3
    ok &= good3
    print(f"      {'✓' if good3 else '✗'} nodes 输出 {len(o3.splitlines())} 行\n")

    if ok and rc1 == 0:
        print("结论：✓ 自证通过（判据可用、坏参会被拒、节点清单可读）")
        return 0
    print("结论：✗ 自证不通过 —— 先修判据，再跑任何流程")
    return 1


def cmd_nodes(_a):
    defs = json.load(open(os.path.join(DATA, "node_defs.json"), encoding="utf-8"))
    rules = json.load(open(os.path.join(DATA, "node_rules_structural.json"), encoding="utf-8"))
    print(f"{'节点':<5}{'阶段':<10}{'角色':<12}{'交付件':<16}判据条数")
    for nid, d in defs.items():
        if nid.startswith("_") or not isinstance(d, dict):
            continue
        print(f"{nid:<5}{d.get('stage',''):<10}{d.get('owner_role',''):<12}"
              f"{d.get('deliverable',''):<16}{len(rules.get(nid, []))}")
    print(f"\n共 {sum(1 for k, v in defs.items() if isinstance(v, dict) and not k.startswith('_'))} 个节点"
          f"（N1–N9 主线 + C1–C4 CCB 子图 + P1–P4 打回子图）")
    return 0


def cmd_judge(a):
    rc, o, e = sh([sys.executable, os.path.join(SIM, "check-node.py"), a.node, a.file])
    print((o + e).rstrip())
    return rc


def cmd_run(a):
    run_dir = a.run_dir or os.path.join(DATA, f"run-{__import__('time').strftime('%m%d-%H%M')}")
    os.makedirs(os.path.join(ROOT, run_dir), exist_ok=True)
    cmd = [sys.executable, os.path.join(SIM, "run-full-chain.py"),
           "--run-dir", run_dir, "--brief-dir", a.brief_dir or BRIEFS,
           "--start", a.start, "--stop-after", a.stop_after,
           "--backend", a.backend, "--max-minutes", str(a.max_minutes)]
    if a.seed_from:
        cmd += ["--seed-from", a.seed_from]
    print(f"运行目录：{run_dir}\n后端：{a.backend}　区间：{a.start} → {a.stop_after}\n")
    rc, o, e = sh(cmd, timeout=a.max_minutes * 60 + 120)
    for line in o.splitlines():
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except Exception:
                print(line)
                continue
            if d.get("type") in ("NODE_END", "BLOCKED", "LOOP", "ESCALATE", "SEGMENT_DONE", "INSTANCE_END"):
                print(f"  {d.get('ts','')} {d['type']:<12} {d.get('node') or ''} "
                      f"{d.get('verdict') or ''} {str(d.get('elapsed') or '')}")
        else:
            print(line)
    if e.strip():
        print(e[-800:])
    return rc


def cmd_subgraph(a):
    run_dir = a.run_dir or os.path.join(DATA, f"sg-{a.subgraph}-{__import__('time').strftime('%m%d-%H%M')}")
    rc, o, e = sh([sys.executable, os.path.join(SIM, "run-subgraph.py"),
                   "--subgraph", a.subgraph, "--params", a.params, "--run-dir", run_dir,
                   "--brief-dir", a.brief_dir or BRIEFS, "--backend", a.backend])
    print((o + e).rstrip()[-2500:])
    return rc


def cmd_scenarios(a):
    rc, o, e = sh([sys.executable, os.path.join(SIM, "run-scenarios.py")],
                  timeout=a.max_minutes * 60 * 3, env={"SCEN_BACKEND": a.backend})
    print((o + e).rstrip()[-4000:])
    return rc


def cmd_report(a):
    rd = a.run_dir
    cj = os.path.join(ROOT, rd, "chain.json")
    ej = os.path.join(ROOT, rd, "exec.jsonl")
    print(f"运行目录：{rd}\n")
    if os.path.exists(ej):
        print(f"{'节点':<5}{'判定':<7}{'字节':>7}{'耗时':>9}  判据首条红项")
        for line in open(ej, encoding="utf-8"):
            d = json.loads(line)
            bad = next((x.strip() for x in (d.get("judge_out") or "").splitlines() if "✗" in x), "")
            print(f"{d['node']:<5}{d['verdict']:<7}{str(d.get('bytes','')):>7}"
                  f"{str(d.get('elapsed_sec',''))+'s':>9}  {bad[:60]}")
        print()
    if os.path.exists(cj):
        d = json.load(open(cj, encoding="utf-8"))
        print(f"通过节点：{d.get('nodes_passed')}")
        print(f"被判红的节点：{d.get('nodes_blocked')}")
        esc = [e for e in d.get("events", []) if e["type"] == "ESCALATE"]
        print(f"升级次数：{len(esc)}" + (f"（{esc[0].get('node')} 到上限）" if esc else ""))
        loops = [e for e in d.get("events", []) if e["type"] == "LOOP"]
        print(f"返工边走过：{len(loops)} 次 " +
              ("、".join(sorted({f"{e.get('from')}→{e.get('to')}" for e in loops})) or ""))
    else:
        print("没有 chain.json：这次运行没跑起来（或还在跑）")
    return 0


def main():
    ap = argparse.ArgumentParser(description=f"STEP0 流程引擎 flowctl v{VERSION}")
    ap.add_argument("--version", action="version", version=f"flowctl {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("selftest", help="判据自证（先跑这个）").set_defaults(fn=cmd_selftest)
    sub.add_parser("nodes", help="列节点与交付件").set_defaults(fn=cmd_nodes)

    p = sub.add_parser("judge", help="单独判一个交付件")
    p.add_argument("node")
    p.add_argument("file")
    p.set_defaults(fn=cmd_judge)

    p = sub.add_parser("run", help="跑主链")
    p.add_argument("--start", default="N1")
    p.add_argument("--stop-after", default="N9")
    p.add_argument("--run-dir", default=None)
    p.add_argument("--brief-dir", default=None)
    p.add_argument("--seed-from", default=None)
    p.add_argument("--backend", default="lane", choices=["lane", "dsh"])
    p.add_argument("--max-minutes", type=int, default=40)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("subgraph", help="跑子图（带参实例化）")
    p.add_argument("subgraph", choices=["SG-CCB", "SG-PB"])
    p.add_argument("--params", required=True, help="JSON 字符串")
    p.add_argument("--run-dir", default=None)
    p.add_argument("--brief-dir", default=None)
    p.add_argument("--backend", default="lane", choices=["lane", "dsh"])
    p.set_defaults(fn=cmd_subgraph)

    p = sub.add_parser("scenarios", help="跑复杂用例套件（返工/CI 红/PR 驳回/评审反复/CCB）")
    p.add_argument("--backend", default="lane", choices=["lane", "dsh"])
    p.add_argument("--max-minutes", type=int, default=40)
    p.set_defaults(fn=cmd_scenarios)

    p = sub.add_parser("report", help="人读结果表")
    p.add_argument("run_dir")
    p.set_defaults(fn=cmd_report)

    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
