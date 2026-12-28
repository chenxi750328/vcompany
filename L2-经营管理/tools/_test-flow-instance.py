#!/usr/bin/env python3
"""_test-flow-instance.py —— FLOW 实例与 TASK 解耦挂接的判据件（总裁 2026-11-29T15:3x）

裁定原话：「增加 flow 实例 ID 就行了。每个 TASK 都能连到 FLOW 实例上……FLOW 上有主 TASK、子 TASK，
这样 task 和 flow 解耦，也许有的 TASK 在多个 flow 实例上也是可能的。」

断言（沙箱 FLOW_DIR + TASK_REGISTRY，不碰生产）：
 ① 建实例（主 TASK 存在）⇒ FLOW_CREATED，flows.jsonl 多一行，主 TASK 自动挂为 role=main
 ② **同一张卡挂到第二个实例** ⇒ 成功（多对多；单值字段做不到这件事 —— 这就是解耦的判据）
 ③ `of --task` 能列出两个实例（读者必须能从卡反查流）
 ④ unlink 后 `of` 只剩一个；但 flow-members.jsonl 里**两条历史都在**（append-only，末行胜）
 ⑤ 孤儿对账：已挂 + 孤儿 == 卡片总数；新卡不挂 ⇒ 计入孤儿；挂上 ⇒ 孤儿 -1
 ⑥ 负面：主 TASK 不存在 ⇒ E_TASK_NOT_FOUND（不建"空壳实例"）；模版不存在 ⇒ E_TEMPLATE_NOT_DOCUMENTED
"""
import json, os, subprocess, sys, tempfile, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FI = os.path.join(ROOT, "tools/flow-instance.py")
ok = fail = 0


def ck(n, c, d=""):
    global ok, fail
    if c:
        ok += 1; print("✅ %s%s" % (n, ("  ｜ " + str(d)[:120]) if d else ""))
    else:
        fail += 1; print("❌ %s%s" % (n, ("  ｜ " + str(d)[:220]) if d else ""))


def sandbox(ncards=3):
    d = tempfile.mkdtemp(prefix="_flowinst-")
    reg = os.path.join(d, "reg.jsonl")
    ids = []
    with open(reg, "w", encoding="utf-8") as f:
        for i in range(ncards):
            tid = "TSK-DEL-SBX%02d" % i
            ids.append(tid)
            f.write(json.dumps({"id": tid, "category": "DEL", "status": "open",
                                "title": "沙箱卡 %d" % i, "process_template": "WO-FIX",
                                "created_ts": "2026-11-29T15:00:0%d+08:00" % i}, ensure_ascii=False) + "\n")
    return d, reg, ids


def run(d, reg, *args):
    p = subprocess.run([sys.executable, FI] + list(args), capture_output=True, text=True,
                       env=dict(os.environ, FLOW_DIR=d, TASK_REGISTRY=reg), timeout=120)
    try:
        return p.returncode, json.loads(p.stdout)
    except Exception:
        return p.returncode, {"_raw": (p.stdout or p.stderr)[-300:]}


def jl(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()] if os.path.exists(path) else []


def main():
    d, reg, ids = sandbox()
    rc, r = run(d, reg, "create", "--template", "WO-FIX", "--title", "沙箱实例 A", "--main", ids[0])
    ck("① 建实例 ⇒ FLOW_CREATED 且主 TASK 自动挂为 main",
       r.get("code") == "FLOW_CREATED" and any(m["role"] == "main" and m["task_id"] == ids[0]
                                              for m in jl(os.path.join(d, "flow-members.jsonl"))), r)
    fid_a = r.get("flow_id")
    rc, r2 = run(d, reg, "create", "--template", "WO-FIX", "--title", "沙箱实例 B", "--main", ids[1])
    fid_b = r2.get("flow_id")

    rc, r3 = run(d, reg, "link", "--flow", fid_b, "--task", ids[0], "--role", "sub")
    ck("② 同一张卡挂到第二个实例 ⇒ LINKED（多对多成立）", r3.get("code") == "LINKED", r3)

    rc, of = run(d, reg, "of", "--task", ids[0])
    ck("③ of --task 能反查出两个实例", of.get("n_flows") == 2, of.get("n_flows"))

    rc, r4 = run(d, reg, "unlink", "--flow", fid_b, "--task", ids[0])
    rc, of2 = run(d, reg, "of", "--task", ids[0])
    hist = [m for m in jl(os.path.join(d, "flow-members.jsonl")) if m["task_id"] == ids[0]]
    ck("④ unlink 后只剩 1 个实例，但历史两条都在（append-only）",
       of2.get("n_flows") == 1 and len(hist) == 3, (of2.get("n_flows"), len(hist)))

    rc, o1 = run(d, reg, "orphans")
    rc, r5 = run(d, reg, "link", "--flow", fid_a, "--task", ids[2], "--role", "sub")
    rc, o2 = run(d, reg, "orphans")
    ck("⑤ 孤儿对账：已挂+孤儿==总数，且挂一张后孤儿 -1",
       o1["judge"]["sum_ok"] and o2["judge"]["sum_ok"] and o2["orphans"] == o1["orphans"] - 1,
       (o1["orphans"], o2["orphans"]))

    rc, bad = run(d, reg, "create", "--template", "WO-FIX", "--main", "TSK-DEL-NOPE")
    ck("⑥ 主 TASK 不存在 ⇒ E_TASK_NOT_FOUND（不建空壳）", bad.get("code") == "E_TASK_NOT_FOUND", bad)
    rc, bad2 = run(d, reg, "create", "--template", "NOPE-TPL", "--main", ids[0])
    ck("⑥b 模版不存在 ⇒ E_TEMPLATE_NOT_DOCUMENTED", bad2.get("code") == "E_TEMPLATE_NOT_DOCUMENTED", bad2)

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
