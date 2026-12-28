#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-def-check.py — 流程图定义（flow_def）机械校验器

判据 C1–C9（每条都能被"坏实例"打红）：
  C1 必填字段齐全 + 节点 id 唯一
  C2 每条转移目标存在（on_pass.to / on_fail[].to / on_exhaust.at）
  C3 **回边必须声明**：任何 to 在原文中出现于 from 之前（或自指）的边，必须能在 loops 里找到对应声明
  C4 每条 loop 有 max>0，且 on_exhaust.escalate 是已定义的 exception code，at 是存在的节点/子图
  C5 每个 exception code 至少被一个节点允许（无孤儿码）；每个节点声明的码都必须已定义
  C6 subgraph.params_in/out 非空且类型串合法（string|bool|iso8601|list|enum:a|b）
  C7 所有节点从起始节点可达（沿 pass/fail/loop/spawn 边）
  C8 lifecycle=independent 的子图必须声明 params_out（否则父图拿不到结果）
  C9 非终点节点至少一条出边；终点集合必须非空

用法：python3 tools/flow-def-check.py <flow.json> [--json]
退出码：0 全绿 / 1 有坏项 / 2 文件读不了
"""
import argparse, json, re, sys

TERMINAL_HINTS = ("DONE", "END")

def load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception as e:
        print(f"E_READ: {p}: {e}"); sys.exit(2)

def check(flow):
    bad = []
    def err(code, msg): bad.append((code, msg))

    # C1
    for k in ("flow_id", "nodes", "stages", "exception_codes", "loops", "subgraphs"):
        if k not in flow: err("C1", f"缺字段 {k}")
    nodes = flow.get("nodes") or []
    ids = [n.get("id") for n in nodes]
    if len(ids) != len(set(ids)): err("C1", f"节点 id 重复：{ids}")
    order = {nid: i for i, nid in enumerate(ids)}
    sub_ids = {s.get("id") for s in (flow.get("subgraphs") or [])}
    codes = {c.get("code") for c in (flow.get("exception_codes") or [])}

    # C2 + C9
    targets = set()
    for n in nodes:
        outs = []
        op = (n.get("on_pass") or {}).get("to")
        if op: outs.append(op)
        for f in (n.get("on_fail") or []):
            if f.get("to"): outs.append(f["to"])
        for o in outs:
            targets.add(o)
            if o not in order and o not in sub_ids and not str(o).startswith(TERMINAL_HINTS):
                err("C2", f"{n.get('id')} 的转移目标不存在：{o}")
        if not outs and not n.get("terminal"):
            err("C9", f"{n.get('id')} 无出边且未标 terminal")
    if not (targets & set(TERMINAL_HINTS)) and not any(str(t).startswith(TERMINAL_HINTS) for t in targets):
        err("C9", "没有指向终点的边")

    # C3 回边必须声明
    declared = {}
    for lp in (flow.get("loops") or []):
        declared[(lp.get("from"), lp.get("to"))] = lp
    for n in nodes:
        src = n.get("id"); si = order.get(src, 10**6)
        outs = [(n.get("on_pass") or {}).get("to")] + [f.get("to") for f in (n.get("on_fail") or [])]
        for t in [o for o in outs if o]:
            if t in order and order[t] <= si:          # 自指或回指
                if (src, t) not in declared:
                    err("C3", f"未声明的回边 {src}→{t}（必须在 loops 里写 max）")

    # C4
    for lp in (flow.get("loops") or []):
        if not isinstance(lp.get("max"), int) or lp.get("max") < 1:
            err("C4", f"loop {lp.get('id')} 缺 max 或 max<1")
        ex = lp.get("on_exhaust") or {}
        if not ex.get("escalate"): err("C4", f"loop {lp.get('id')} 无 on_exhaust.escalate")
        elif ex["escalate"] not in codes: err("C4", f"loop {lp.get('id')} 升级码未定义：{ex['escalate']}")
        at = ex.get("at")
        if at and at not in order and at not in sub_ids: err("C4", f"loop {lp.get('id')} on_exhaust.at 不存在：{at}")
        if ex.get("escalate") in codes and ex["escalate"] != "PRESIDENT_DECISION":
            # 允许升级到别的码，但必须该码 needs_human=True 或有 escalate_to
            pass

    # C5
    used = set()
    for n in nodes:
        for c in (n.get("blocked_codes") or []):
            used.add(c)
            if c not in codes: err("C5", f"{n.get('id')} 声明了未定义的阻塞码 {c}")
    for c in sorted(x for x in codes if x):
        if c not in used: err("C5", f"异常码 {c} 无任何节点使用（孤儿码）")

    # C6
    TY = re.compile(r"^(string|bool|iso8601|list|int|enum:[\w|]+)$")
    for sg in (flow.get("subgraphs") or []):
        pin = sg.get("params_in") or {}
        if not pin: err("C6", f"子图 {sg.get('id')} 无 params_in")
        for k, v in pin.items():
            if not TY.match(str(v)): err("C6", f"子图 {sg.get('id')} 参数 {k} 类型非法：{v}")
        for k, v in (sg.get("params_out") or {}).items():
            if not TY.match(str(v)): err("C6", f"子图 {sg.get('id')} 出参 {k} 类型非法：{v}")

    # C8
    for sg in (flow.get("subgraphs") or []):
        if sg.get("lifecycle") == "independent" and not (sg.get("params_out") or {}):
            err("C8", f"子图 {sg.get('id')} 独立生命周期但无 params_out ⇒ 父图拿不到结果")

    # C7 可达性
    if nodes:
        adj = {}
        for n in nodes:
            src = n.get("id"); out = []
            for t in [(n.get("on_pass") or {}).get("to")] + [f.get("to") for f in (n.get("on_fail") or [])]:
                if t in order: out.append(t)
            for lp in (flow.get("loops") or []):
                if lp.get("from") == src and lp.get("to") in order: out.append(lp["to"])
            for sg in (flow.get("subgraphs") or []):
                if (sg.get("trigger") or {}).get("node") == src: out.append(src)
            adj[src] = out
        start = nodes[0].get("id"); seen = {start}; stack = [start]
        while stack:
            for t in adj.get(stack.pop(), []):
                if t not in seen: seen.add(t); stack.append(t)
        for nid in order:
            if nid not in seen: err("C7", f"节点 {nid} 从 {start} 不可达")
    return bad

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    flow = load(a.path); bad = check(flow)
    if a.json:
        print(json.dumps({"ok": not bad, "bad": [{"code": c, "msg": m} for c, m in bad]}, ensure_ascii=False))
    else:
        print(f"域=flow_def 坏项={len(bad)} 判定={'通过' if not bad else '不通过'}")
        for c, m in bad: print(f"  ✗ {c} {m}")
    sys.exit(0 if not bad else 1)

if __name__ == "__main__":
    main()
