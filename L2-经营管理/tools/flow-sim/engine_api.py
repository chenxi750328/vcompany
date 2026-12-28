#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""engine_api.py — WORKFLOW 工作台的只读数据 + 一条写路径（人工介入）。

为什么单独一个模块：8300（reviews-site/serve.py）只做路由转发，判据逻辑在这里，
可以脱开 HTTP 直接单测（`python3 tools/flow-sim/engine_api.py selftest`）。

数据真源（不做第二份）：
  data/workflow/sim/<run_id>/chain.json   事件流（append-only 的事实）
  data/workflow/sim/<run_id>/exec.jsonl   每次节点执行（含判据原文）
  data/workflow/sim/<run_id>/<NODE>/      交付件
  data/workflow/sim/<run_id>/meta.json    workflow 定义绑定（新运行写入，旧运行按节点推断）
  data/workflow/ops.jsonl                人工介入台账（append-only）

写路径只有一条：`append_op()` 落台账；`pause/abort/retry` 额外写 control.json，运行器读它。
「放行(release)」按总裁 2026-12-03 裁定：**只记一笔，不改状态**——判据红项永远留在节点上。
"""
import json
import os
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SIM = os.path.join(ROOT, "data/workflow/sim")
OPS = os.path.join(ROOT, "data/workflow/ops.jsonl")
ALIVE_SEC = 120          # 有 mtime 变化且在跑 ⇒ 判"运行中"
FILE_CAP = 200_000       # 单文件读取上限（防止把 8MB 记忆文件塞进页面）

# 节点 → 阶段（页面左栏用它画阶段链）
STAGES_9 = [("N1", "设计"), ("N2", "设计评审"), ("N3", "开发"), ("N4", "开发评审"),
            ("N5", "测试"), ("N6", "测试评审"), ("N7", "上库 CI"), ("N8", "QA"), ("N9", "版本发布")]
WF_DEFS = {
    "step0-9node": {"id": "step0-9node", "name": "STEP0 九节点", "version": "v0.1.1",
                    "nodes": [n for n, _ in STAGES_9],
                    "loops": [{"from": "N2", "to": "N1", "max": 2}, {"from": "N4", "to": "N3", "max": 2},
                              {"from": "N6", "to": "N5", "max": 2}, {"from": "N7", "to": "N3", "max": 1}]},
    "ccb": {"id": "ccb", "name": "CCB 变更评审", "version": "v0.1.0",
            "nodes": ["C1", "C2", "C3", "C4"], "loops": []},
}


def _read_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _read_jsonl(p):
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
    except Exception:
        pass
    return out


def _infer_wf(node_names):
    s = set(node_names)
    if {"N1", "N3", "N7"} & s:
        return "step0-9node"
    if {"C1", "C2"} & s:
        return "ccb"
    return "step0-9node"


def list_runs(sim_dir=None):
    """实例列表：一个 run 一行，带工作流定义、状态、计数（不在页面里现算 20 次）。"""
    sim = sim_dir or SIM
    runs = []
    if not os.path.isdir(sim):
        return runs
    for name in sorted(os.listdir(sim)):
        d = os.path.join(sim, name)
        if not os.path.isdir(d):
            continue
        chain = _read_json(os.path.join(d, "chain.json")) or {}
        events = chain.get("events") or []
        meta = _read_json(os.path.join(d, "meta.json")) or {}
        execs = _read_jsonl(os.path.join(d, "exec.jsonl"))
        node_names = sorted({e.get("node") for e in events if e.get("node")})
        if not node_names:
            node_names = sorted(x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x)))
        wf_id = meta.get("workflow_id") or _infer_wf(node_names)
        wf = WF_DEFS.get(wf_id, {"id": wf_id, "name": wf_id, "version": "?", "nodes": node_names, "loops": []})
        ends = [e for e in events if e.get("type") == "INSTANCE_END"]
        esc = [e for e in events if e.get("type") == "ESCALATE"]
        loops = [e for e in events if e.get("type") == "LOOP"]
        blocked = [e for e in events if e.get("type") == "BLOCKED"]
        passed = [e for e in events if e.get("type") == "NODE_END" and e.get("verdict") == "pass"]
        last = max([_mtime(os.path.join(d, f)) for f in ("chain.json", "exec.jsonl")] + [0])
        running = bool(events) and not ends and (time.time() - last) < ALIVE_SEC
        status = "running" if running else ("escalated" if esc else ("finished" if ends else
                                            ("blocked" if blocked else "idle")))
        started = (events[0].get("ts") if events else "") or ""
        runs.append({
            "id": name, "workflow_id": wf["id"], "workflow": wf["name"], "version": wf["version"],
            "status": status, "started": started, "steps": len(events),
            "n_pass": len(passed), "n_red": len(blocked), "n_loop": len(loops), "n_escalate": len(esc),
            "nodes_touched": node_names, "updated_ms": int(last * 1000),
            "execs": len(execs), "has_ops": bool(_ops_for(name)),
        })
    runs.sort(key=lambda r: r["updated_ms"], reverse=True)
    return runs


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except Exception:
        return 0


def run_detail(run_id, sim_dir=None):
    sim = sim_dir or SIM
    d = os.path.join(sim, run_id)
    if not os.path.isdir(d):
        return None
    chain = _read_json(os.path.join(d, "chain.json")) or {}
    meta = _read_json(os.path.join(d, "meta.json")) or {}
    events = chain.get("events") or []
    node_names = sorted({e.get("node") for e in events if e.get("node")})
    if not node_names:
        node_names = sorted(x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x)))
    wf_id = meta.get("workflow_id") or _infer_wf(node_names)
    wf = dict(WF_DEFS.get(wf_id, {"id": wf_id, "name": wf_id, "version": "?", "nodes": node_names, "loops": []}))
    wf["nodes"] = wf.get("nodes") or node_names

    files = {}
    for n in node_names:
        nd = os.path.join(d, n)
        if not os.path.isdir(nd):
            continue
        files[n] = [{"name": f, "size": os.path.getsize(os.path.join(nd, f))}
                    for f in sorted(os.listdir(nd)) if os.path.isfile(os.path.join(nd, f))]
    return {
        "id": run_id, "workflow": wf, "meta": meta, "events": events,
        "exec": _read_jsonl(os.path.join(d, "exec.jsonl")),
        "files": files, "ops": _ops_for(run_id), "control": _read_json(os.path.join(d, "control.json")) or {},
        "updated_ms": int(max([_mtime(os.path.join(d, f)) for f in ("chain.json", "exec.jsonl")] + [0]) * 1000),
    }


def read_node_file(run_id, node, name, sim_dir=None):
    sim = sim_dir or SIM
    d = os.path.join(sim, run_id, node)
    p = os.path.join(d, os.path.basename(name))
    if not os.path.isfile(p):
        return {"ok": False, "error": "not found"}
    size = os.path.getsize(p)
    with open(p, encoding="utf-8", errors="replace") as f:
        body = f.read(FILE_CAP)
    return {"ok": True, "node": node, "name": os.path.basename(name), "size": size,
            "truncated": size > FILE_CAP, "body": body}


def _ops_for(run_id):
    return [o for o in _read_jsonl(OPS) if o.get("run") == run_id]


CMDS = {"pause", "resume", "abort", "retry", "release"}


def append_op(run_id, cmd, node=None, reason="", by="", sim_dir=None):
    """人工介入唯一写路径。返回 (ok, payload)。

    pause/resume/abort/retry → 另写 control.json，运行器在节点边界读它。
    release（放行）→ **只落台账，不改任何状态**（总裁 2026-12-03）。
    """
    if cmd not in CMDS:
        return False, {"error": f"cmd 必须是 {sorted(CMDS)} 之一"}
    sim = sim_dir or SIM
    d = os.path.join(sim, run_id)
    if not os.path.isdir(d):
        return False, {"error": f"run 不存在: {run_id}"}
    if cmd in ("retry", "release") and not str(reason).strip():
        return False, {"error": f"{cmd} 必须填理由（审计要能看出凭什么）"}
    if not str(by).strip():
        return False, {"error": "必须给 by（谁按的）"}
    op = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "run": run_id, "cmd": cmd,
          "node": node or "", "reason": str(reason)[:500], "by": by,
          "state_effect": "none" if cmd == "release" else cmd}
    os.makedirs(os.path.dirname(OPS), exist_ok=True)
    with open(OPS, "a", encoding="utf-8") as f:
        f.write(json.dumps(op, ensure_ascii=False) + "\n")
    if cmd != "release":
        cp = os.path.join(d, "control.json")
        cur = _read_json(cp) or {}
        if cmd == "pause":
            cur["pause"] = True
        elif cmd == "resume":
            cur["pause"] = False
        elif cmd == "abort":
            cur["abort"] = True
        elif cmd == "retry":
            cur.setdefault("retry", []).append({"node": node or "", "reason": str(reason)[:500],
                                                "by": by, "ts": op["ts"]})
        _atomic_json(cp, cur)
    op["control"] = _read_json(os.path.join(d, "control.json")) or {}
    return True, op


def _atomic_json(p, obj):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def pending_for(run_id, node=None, base=None):
    """该实例关联的待裁决项（总裁工作台同一份数据，只读）。

    2026-12-03 修正两处真错：
      ① 原来读 data["items"]，而 pending-rulings.json 的真字段是
         president_items / display_visible —— 所以「待裁决」框永远是空的（假功能）。
      ② 原来拿节点名当子串匹配（"N1" in 整条 note），几乎每条都会命中，等于噪声。
         现在只按 run_id 匹配（run_id 形如 run-1203-0537，唯一）；node 参数保留只为兼容调用方。
    """
    rows = []
    p = os.path.join(base or ROOT, "reviews-site/data/pending-rulings.json")
    data = _read_json(p) or {}
    if isinstance(data, dict):
        items = (data.get("president_items") or data.get("display_visible")
                 or data.get("items") or [])
    else:
        items = data or []
    if not run_id:
        return rows
    for it in items:
        blob = json.dumps(it, ensure_ascii=False)
        if run_id in blob:
            rows.append({"id": it.get("id") or it.get("seq"),
                         "title": it.get("title") or it.get("question") or it.get("category"),
                         "category": it.get("category"), "severity": it.get("severity"),
                         "ts": it.get("ts") or it.get("staged_at") or it.get("created_ts")})
    return rows[:20]


def selftest():
    """三阶自证：正例（真跑一个临时 run）、反例（缺理由必拒）、幂等（放行不改状态）。"""
    import tempfile
    ok, bad = 0, []
    with tempfile.TemporaryDirectory() as td:
        rd = os.path.join(td, "case-T")
        os.makedirs(os.path.join(rd, "N1"))
        _atomic_json(os.path.join(rd, "chain.json"), {"events": [
            {"type": "NODE_START", "node": "N1", "ts": "00:00:00"},
            {"type": "NODE_END", "node": "N1", "verdict": "pass", "ts": "00:00:01"},
            {"type": "INSTANCE_END", "final": "N1", "ts": "00:00:02"}]})
        runs = list_runs(td)
        (ok := ok + 1) if runs and runs[0]["status"] == "finished" else bad.append("正例：列表读不到 finished")
        d = run_detail("case-T", td)
        (ok := ok + 1) if d and d["events"] else bad.append("正例：详情读不到事件")
        global OPS
        _saved = OPS
        OPS = os.path.join(td, "ops.jsonl")
        try:
            r, _ = append_op("case-T", "release", node="N1", reason="", by="tester", sim_dir=td)
            (ok := ok + 1) if not r else bad.append("反例：release 缺理由竟然通过")
            r2, _ = append_op("case-T", "release", node="N1", reason="复核过原文", by="tester", sim_dir=td)
            ctl = _read_json(os.path.join(rd, "control.json")) or {}
            (ok := ok + 1) if r2 and not ctl else bad.append("放行不该写 control.json（放行不改状态）")
            r3, _ = append_op("case-T", "pause", by="tester", sim_dir=td)
            ctl2 = _read_json(os.path.join(rd, "control.json")) or {}
            (ok := ok + 1) if r3 and ctl2.get("pause") is True else bad.append("pause 没写 control.json")
            r4, _ = append_op("case-T", "bogus", by="tester", sim_dir=td)
            (ok := ok + 1) if not r4 else bad.append("未知 cmd 竟然通过")
        finally:
            OPS = _saved
        # pending_for：正例（president_items 里真放了本 run_id 才命中）/ 反例（无关 run_id 不得命中）/
        # 负控（空 run_id 不得命中，防「空值全匹配」这种假绿）
        os.makedirs(os.path.join(td, "reviews-site/data"), exist_ok=True)
        json.dump({"president_items": [
            {"id": "RUL-T-1", "title": "测试待裁项", "severity": "高",
             "note": "与 run-9999-0001 有关"},
            {"id": "RUL-T-2", "title": "无关项", "note": "只有 N1 字样"}]},
            open(os.path.join(td, "reviews-site/data/pending-rulings.json"), "w", encoding="utf-8"),
            ensure_ascii=False)
        pr = pending_for("run-9999-0001", base=td)
        (ok := ok + 1) if len(pr) == 1 and pr[0]["id"] == "RUL-T-1" else bad.append("正例：pending_for 没读 president_items")
        (ok := ok + 1) if pending_for("run-0000-9999", base=td) == [] else bad.append("反例：无关 run_id 竟然命中待裁项")
        (ok := ok + 1) if pending_for("", base=td) == [] else bad.append("负控：空 run_id 竟然命中")
        (ok := ok + 1) if pending_for("run-9999-0001", node="N1", base=td) and len(pending_for("run-9999-0001", node="N1", base=td)) == 1 else bad.append("节点名不该额外放大命中")
    print(f"engine_api selftest: {ok} 条通过，{len(bad)} 条不符")
    for b in bad:
        print("  ✗", b)
    return 0 if not bad else 1


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(selftest())
    print(json.dumps(list_runs(), ensure_ascii=False, indent=1)[:2000])
