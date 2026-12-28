#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run-full-chain.py — 用真执行跑 N1–N9 全链（引擎形状，含返工边）

每条边都真走：节点交给 runtime-exec（真会话 + 独立判据），结论决定下一条边。
返工边受 flow_def 的 loops.max 约束；到上限仍不过 ⇒ 记 escalate，不无限重跑。
"""
import argparse, json, os, shutil, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FLOW = json.load(open(os.path.join(ROOT, "data/workflow/step0-ft.flow.v2.json"), encoding="utf-8"))
NODES = {n["id"]: n for n in FLOW["nodes"]}
LOOPS = {l["id"]: l for l in FLOW.get("loops") or []}

def loop_for(frm, to):
    """返回 (frm→to) 这条返工边对应的 loop 定义（用于取 max）。"""
    for l in LOOPS.values():
        if l.get("from") == frm and l.get("to") == to:
            return l
    return None

def pick_brief(node, visit, brief_dir):
    """第 1 次可以用坏 brief（造真实红），返工用好的 —— 这样返工是"输入真的变好"而

    不是"同一份 prompt 再抽一次卡"。"""
    bad = os.path.join(brief_dir, f"{node}.bad{visit}.txt")
    return bad if os.path.exists(bad) else os.path.join(brief_dir, f"{node}.txt")


def exec_node(node, run_dir, brief_dir, provider, model, timeout, feedback=None, visit=1, backend="dsh"):
    brief = pick_brief(node, visit, brief_dir)
    cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
           "--node", node, "--run-dir", run_dir, "--brief-file", brief,
           "--timeout", str(timeout), "--provider", provider, "--model", model,
               "--backend", backend, "--context-dir", os.path.join(ROOT, run_dir)]
    _pn = os.environ.get("PRECHECK_NODES", "N7").split(",")
    if os.environ.get("PRECHECK_TEMPLATE") and node in _pn:
        cmd += ["--precheck-cmd", os.environ["PRECHECK_TEMPLATE"].replace("{run_dir}", os.path.join(ROOT, run_dir))]
    if feedback and os.path.exists(feedback):
        cmd += ["--feedback-file", feedback]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 300, cwd=ROOT)
    last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
    row = json.loads(last[-1]) if last else {"verdict": "error", "stderr": p.stderr[-400:]}
    row["rc"] = p.returncode
    return row

def _ts(ev):
    """统一打时间戳：缺 ts 的事件在 WORKFLOW 页面的时间轴上显示成 --:--:--，没法重放。"""
    ev.setdefault("ts", time.strftime("%H:%M:%S"))
    return ev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--brief-dir", default="/tmp/step0briefs")
    ap.add_argument("--provider", default="ollama")
    ap.add_argument("--model", default="qwen3.8:27b-64k")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--backend", default="dsh", choices=["dsh", "lane"])
    ap.add_argument("--precheck", default=None,
                    help="传给节点的实测命令模板，{run_dir} 会被替换（如 'python3 {run_dir}/N3/impl.py'）")
    ap.add_argument("--max-minutes", type=int, default=70)
    ap.add_argument("--start", default="N1", help="从哪个节点起跑（复用已有上游交付件）")
    ap.add_argument("--stop-after", default=None, help="某节点通过就收工（只验一段）")
    ap.add_argument("--seed-from", default=None, help="把上一轮实例的交付件拷进来当上游输入")
    a = ap.parse_args()

    t_start = time.time()
    if a.seed_from and os.path.isdir(a.seed_from):
        os.makedirs(a.run_dir, exist_ok=True)
        for sub in sorted(os.listdir(a.seed_from)):
            src = os.path.join(a.seed_from, sub)
            if os.path.isdir(src) and sub.startswith("N"):
                shutil.copytree(src, os.path.join(a.run_dir, sub), dirs_exist_ok=True)
    cur, visits, events = a.start, {}, []
    while cur not in ("DONE", None):
        if (time.time() - t_start) / 60 > a.max_minutes:
            events.append(_ts({"type": "WALL_CLOCK_STOP", "node": cur})); break
        visits[cur] = visits.get(cur, 0) + 1
        if visits[cur] > 3:
            events.append(_ts({"type": "ESCALATE", "node": cur, "why": "该节点已跑 3 次仍未通过"}))
            cur = None; break

        n = NODES[cur]
        ev_start = {"seq": len(events) + 1, "type": "NODE_START", "node": cur, "visit": visits[cur],
                    "ts": time.strftime("%H:%M:%S")}
        events.append(ev_start); print(json.dumps(ev_start, ensure_ascii=False), flush=True)

        fb = os.path.join(a.run_dir, f"feedback-{cur}.txt")
        row = exec_node(cur, a.run_dir, a.brief_dir, a.provider, a.model, a.timeout,
                        feedback=(fb if os.path.exists(fb) else None), visit=visits[cur],
                        backend=a.backend)
        ok = row.get("verdict") == "pass"
        if not ok:
            # 红项必须交到**下一个要动手的节点**手上，而不是留在失败节点名下：
            # 原来写 feedback-<失败节点>.txt，N2 驳回后回 N1，N1 找不到自己的反馈 ⇒ 只能重抽卡。
            # 现场实证：N1 重跑两次都红，因为返工目标根本不知道评审要什么。
            _j = row.get("judge_out") if isinstance(row.get("judge_out"), str) else ""
            _to = (n.get("on_fail") or [{}])[0].get("to")
            _body = (f"节点 {cur} 的判据判红（verdict={row.get('verdict')}, judge_rc={row.get('judge_rc')}）。\n"
                     f"它交出来的东西是这样的问题：\n{_j}\n\n"
                     + (f"现在轮到你（{_to}）返工：把上面每一条坏项当成对你的要求来处理。\n"
                        if _to and _to != cur else
                        "你要在这个节点上重做：针对上面每一条坏项改，不要原样重交。\n"))
            open(os.path.join(a.run_dir, f"feedback-{_to or cur}.txt"), "w", encoding="utf-8").write(_body)
        ev_end = {"seq": len(events) + 1, "type": "NODE_END" if ok else "BLOCKED", "node": cur,
                  "visit": visits[cur], "verdict": row.get("verdict"), "rc": row.get("rc"),
                  "session": row.get("session_id"), "bytes": row.get("bytes"),
                  "judge_rc": row.get("judge_rc"), "elapsed": row.get("elapsed_sec"),
                  "reason": row.get("turn_end_reason"), "ts": time.strftime("%H:%M:%S")}
        events.append(ev_end); print(json.dumps(ev_end, ensure_ascii=False), flush=True)

        if ok:
            if a.stop_after and cur == a.stop_after:
                events.append(_ts({"type": "SEGMENT_DONE", "node": cur})); break
            cur = (n.get("on_pass") or {}).get("to")
        else:
            edges = n.get("on_fail") or []
            if not edges:
                events.append(_ts({"type": "ESCALATE", "node": cur, "why": "无返工边且未通过"})); break
            to = edges[0]["to"]
            lp = loop_for(cur, to)
            cap = (lp or {}).get("max", 1) + 1
            if visits.get(to, 0) >= cap:
                events.append(_ts({"type": "ESCALATE", "node": cur, "why": f"返工到 {to} 已达上限 {cap}"}))
                cur = None; break
            events.append(_ts({"type": "LOOP", "from": cur, "to": to,
                               "loop": (lp or {}).get("id"), "cap": cap}))
            cur = to

    events.append(_ts({"type": "INSTANCE_END", "final": cur, "wall_min": round((time.time() - t_start) / 60, 1)}))
    out = {"run_dir": a.run_dir, "events": events,
           "nodes_passed": sorted({e["node"] for e in events if e.get("type") == "NODE_END"}),
           "nodes_blocked": sorted({e["node"] for e in events if e.get("type") == "BLOCKED"})}
    print(json.dumps({"summary": out}, ensure_ascii=False, indent=1))
    json.dump(out, open(os.path.join(ROOT, a.run_dir, "chain.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main()
