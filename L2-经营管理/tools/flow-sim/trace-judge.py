#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-trace-judge.py — 判「轨迹是否按业务意图跑完」。只看事件与交付件，不看实现代码。

不变式（每条都能被反例打红）：
 I1 全链必经：一次实例必须走完 N1..N9 九个阶段（除非被裁决打回）
 I2 评审不可跳：N3 通过后必须有 N4 通过事件，否则 N5 不得出现（N5/N7 同理）
 I3 返工有上限：任一回边次数 ≤ max；到 max 后若仍继续，必须出现 PRESIDENT_DECISION 且 wait_started
 I4 阻塞可归因：每条 BLOCKED 必须带 code，且 code 在该节点 blocked_codes 白名单内
 I5 子图带参：SUBGRAPH_START 的 params_in 每个键非空；SUBGRAPH_END 的 params_out 键与定义一致
 I6 阶段序不倒：N1..N9 首次 NODE_END 的 seq 单调递增
 I7 单次失败单处置：同一节点的同一次失败，只能触发 循环 / 子图 / 升级 中的一种
 I8 结论来自交付：每个 pass 事件背后的 TASK 行必须存在、status=done、交付件存在，
    且**当场重跑验收判据**仍通过（不复用事件里的自述结论）
"""
import json, os, sys

import os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SIM = os.environ.get("FLOW_SIM_DIR", os.path.join(ROOT, "data/workflow/sim"))
FLOW = json.load(open(os.path.join(ROOT, "data/workflow/step0-ft.flow.v2.json"), encoding='utf-8'))
NODES = {n["id"]: n for n in FLOW["nodes"]}
LOOPS = {l["id"]: l for l in FLOW["loops"]}
SUBGRAPHS = {s["id"]: s for s in FLOW["subgraphs"]}
CODES = {c["code"]: c for c in FLOW["exception_codes"]}
ORDER = [n["id"] for n in FLOW["nodes"]]

def judge(events):
    bad = []
    def err(code, msg): bad.append((code, msg))
    ends = [e for e in events if e["type"] == "NODE_END" and e.get("result") == "pass"]
    pass_seq = [e["node"] for e in ends]
    inst_end = next((e for e in events if e["type"] == "INSTANCE_END"), None)
    rejected = bool(inst_end and inst_end.get("verdict") == "rejected")

    # I1
    if not rejected:
        missing = [n for n in ORDER if n not in pass_seq]
        if missing: err("I1", f"未走完的阶段：{missing}")

    # I2 评审门：N3 之后 N4、N5 之后 N6、N7 之后 N8
    gates = [("N3", "N4"), ("N5", "N6"), ("N7", "N8")]
    for dev, rev in gates:
        if dev in pass_seq:
            if rev not in pass_seq: err("I2", f"{dev} 通过了但 {rev} 从未通过")
            elif pass_seq.index(rev) < pass_seq.index(dev): err("I2", f"{rev} 先于 {dev} 通过（评审倒序）")

    # I3 返工有上限：同节点失败次数 > 该节点回边 max ⇒ 必须出现总裁裁决阻塞
    fail_by_node = {}
    for e in events:
        if e["type"] == "BLOCKED" and e.get("code") not in (None, "PRESIDENT_DECISION"):
            fail_by_node[e["node"]] = fail_by_node.get(e["node"], 0) + 1
    rework_max = {}
    for lp in LOOPS.values():
        # 该节点作为"失败方"的所有回边中最大的 max = 它的返工配额
        rework_max[lp["from"]] = max(rework_max.get(lp["from"], 0), lp["max"])
    has_esc = any(e["type"] == "BLOCKED" and e.get("code") == "PRESIDENT_DECISION" and e.get("wait_started")
                  for e in events)
    for node, cnt in fail_by_node.items():
        mx = rework_max.get(node)
        if mx is not None and cnt > mx and not has_esc:
            err("I3", f"{node} 失败 {cnt} 次 > 配额 {mx}，但无总裁裁决阻塞（无限返工）")
    for e in events:
        if e["type"] == "LOOP":
            lid = e.get("loop_id")
            if lid not in LOOPS: err("I3", f"未声明的循环 {lid}")
            elif e.get("count", 0) > LOOPS[lid]["max"]:
                if not has_esc: err("I3", f"循环 {lid} 计到 {e['count']} > max={LOOPS[lid]['max']} 且无裁决")

    # I4 阻塞码白名单
    for e in events:
        if e["type"] != "BLOCKED": continue
        code, node = e.get("code"), e.get("node")
        if not code: err("I4", f"{node} 的 BLOCKED 无 code")
        elif code not in CODES: err("I4", f"未定义异常码 {code}")
        elif node in NODES and code not in (NODES[node].get("blocked_codes") or []):
            if code != "PRESIDENT_DECISION": err("I4", f"{node} 出现不在白名单的码 {code}")

    # I5 子图参数
    for e in events:
        if e["type"] == "SUBGRAPH_START":
            sg = SUBGRAPHS.get(e.get("subgraph"))
            if not sg: err("I5", f"未声明的子图 {e.get('subgraph')}"); continue
            pin = e.get("params_in") or {}
            for k in sg["params_in"]:
                if not pin.get(k): err("I5", f"子图 {e['subgraph']} 缺入参 {k}")
        if e["type"] == "SUBGRAPH_END":
            sg = SUBGRAPHS.get(e.get("subgraph"))
            if sg:
                pout = e.get("params_out") or {}
                for k in sg["params_out"]:
                    if k not in pout: err("I5", f"子图 {e['subgraph']} 缺出参 {k}")

    # I6 阶段序
    first = {}
    for i, e in enumerate(ends):
        first.setdefault(e["node"], i)
    seqnodes = [n for n in ORDER if n in first]
    if seqnodes != sorted(seqnodes, key=lambda n: first[n]): err("I6", "阶段首次完成顺序与阶段序不一致")

    # I7 单次失败必须有且只有一种处置（循环 / 子图 / 升级）
    for i, e in enumerate(events):
        if e["type"] == "BLOCKED" and e.get("code") != "PRESIDENT_DECISION":
            node, visit = e.get("node"), e.get("visit")
            kinds, j = set(), i + 1
            while j < len(events) and events[j]["type"] != "NODE_START":
                if events[j]["type"] in ("LOOP", "SUBGRAPH_START", "ESCALATE"): kinds.add(events[j]["type"])
                j += 1
            if len(kinds) == 0: err("I7", f"{node}(visit {visit}) 失败后没有任何处置")
            elif len(kinds) > 1: err("I7", f"{node}(visit {visit}) 一次失败触发了 {sorted(kinds)}，只能一种")
    # I8 结论来自交付（独立复算，不信事件自述）
    import glob
    rows = {}
    for p in glob.glob(os.path.join(SIM, 'tasks/*.jsonl')):
        for line in open(p, encoding='utf-8'):
            if line.strip():
                r = json.loads(line); rows[r["task_id"]] = r
    defs = json.load(open(os.path.join(SIM, 'node_defs.json'), encoding='utf-8'))
    for e in ends:
        tid = e.get("task_id")
        if not tid: err("I8", f"{e['node']} 的 pass 事件无 task_id（结论没有 TASK 支撑）"); continue
        r = rows.get(tid)
        if not r: err("I8", f"{e['node']} 的 TASK 行不存在：{tid}"); continue
        if r.get("status") != "done": err("I8", f"{tid} status={r.get('status')} 但事件说 pass")
        dpath = r.get("deliverable_path")
        if not dpath or not os.path.exists(dpath): err("I8", f"{tid} 交付件不存在：{dpath}"); continue
        body = open(dpath, encoding="utf-8").read()
        for c in defs[e["node"]]["checks"]:
            for needle in c.get("must_contain", []):
                if needle not in body:
                    err("I8", f"{tid} 交付件重跑验收不过：缺 {needle!r}"); break
    return bad

def main():
    p = sys.argv[1]
    ev = json.load(open(p, encoding="utf-8"))["events"]
    bad = judge(ev)
    print(f"域=trace 坏项={len(bad)} 判定={'通过' if not bad else '不通过'}  [{p.split('/')[-1]}]")
    for c, m in bad: print(f"  ✗ {c} {m}")
    sys.exit(0 if not bad else 1)

if __name__ == "__main__":
    main()
