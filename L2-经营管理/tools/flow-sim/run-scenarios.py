#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run-scenarios.py — 复杂用例套件（真跑，不是造数据）

S1 返工（开发原地重做）      N3 坏件 → 红 → 回 N3 带反馈 → 绿
S3 PR 审核不过               N4 评审 REJECT → 回 N3 改 → 再评 PASS
S4 评审反复（连驳两轮）       N2 两次 REJECT → 每次回 N1 → 第三次 PASS
S2 CI 红                     N7 status=failed → 回 N3 → 一路重走到 N7 绿
S5 CCB 子图实例化            SG-CCB 带参数实例化 → 裁决回填主图
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SEED = "data/workflow/sim/chain2-181025"
PY_ = sys.executable

def chain(tag, start, stop, seed=True):
    rd = f"data/workflow/sim/case-{tag.split('-')[0]}"
    cmd = [PY_, "tools/flow-sim/run-full-chain.py", "--run-dir", rd,
           "--start", start, "--stop-after", stop, "--max-minutes", "40",
           "--brief-dir", f"/tmp/step0briefs/{tag.split('-')[0]}",
           "--backend", os.environ.get("SCEN_BACKEND", "dsh")]
    if seed: cmd += ["--seed-from", SEED]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=2700, cwd=ROOT)
    # 从落盘结果读，不解析 stdout（stdout 里混着逐事件行，切片解析会炸——踩过一次）
    cj = os.path.join(ROOT, rd, "chain.json")
    data = json.load(open(cj, encoding="utf-8")) if os.path.exists(cj) else {}
    return {"case": tag, "run_dir": rd, "events": data.get("events"), "summary": data,
            "rc": p.returncode, "stderr_tail": p.stderr[-300:]}

def subgraph(tag, params):  # noqa: C901
    rd = f"data/workflow/sim/case-{tag.split('-')[0]}"
    cmd = [PY_, "tools/flow-sim/run-subgraph.py", "--subgraph", "SG-CCB",
           "--params", json.dumps(params, ensure_ascii=False), "--run-dir", rd,
           "--brief-dir", "/tmp/step0briefs",
           "--backend", os.environ.get("SCEN_BACKEND", "dsh")]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=2700, cwd=ROOT)
    return {"case": tag, "run_dir": rd, "stdout_tail": p.stdout[-1500:], "rc": p.returncode}

def main():
    results = []
    plan = [
        ("S1-返工", lambda: chain("S1-返工", "N3", "N4")),
        ("S5-CCB子图", lambda: subgraph("S5-CCB", {"change_id": "CR-20261202-07", "scope": "调度引擎替换",
                                                     "attendees": ["陈方笑", "陈正秋", "陈方锦"],
                                                     "deadline": "2026-12-03T18:00:00+08:00"})),
        ("S3-PR审核不过", lambda: chain("S3-PR审核不过", "N3", "N4")),
        ("S4-评审反复", lambda: chain("S4-评审反复", "N1", "N2")),
        ("S2-CI红", lambda: chain("S2-CI红", "N7", "N7")),
    ]
    for name, fn in plan:
        t0 = time.time()
        print(f"\n===== {name} 开始 {time.strftime('%H:%M:%S')} =====", flush=True)
        try:
            r = fn(); r["wall_min"] = round((time.time() - t0) / 60, 1)
        except Exception as e:
            r = {"case": name, "error": repr(e), "wall_min": round((time.time() - t0) / 60, 1)}
        results.append(r)
        print(json.dumps({k: v for k, v in r.items() if k != "events"}, ensure_ascii=False)[:800], flush=True)
    json.dump(results, open(os.path.join(ROOT, "data/workflow/sim/scenarios.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n=== 套件结束 ===")

if __name__ == "__main__":
    main()
