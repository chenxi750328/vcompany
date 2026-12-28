#!/usr/bin/env python3
"""workflow-instance 的三阶自证（判据必须自带坏例）

一阶 坏例：前序未完成而后续已完成 ⇒ 必须报越序（E_ORDER_VIOLATION），--advance 必须拒绝
二阶 好例：按链逐节点完成 ⇒ 无越序，--advance 放行到 next
三阶 负控：把"跳过前序"的卡状态造假为 closed，判据必须仍红（证明判据读的是顺序关系，不是单卡状态）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "workflow-instance.py")
FLOW = "WF-STEP0-FT"


def run(env_extra, args):
    env = dict(os.environ, **env_extra)
    return subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True, env=env)


def empty_published():
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    return path


def write_ledger(rows):
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def main():
    fails = []
    flow = json.load(open(os.path.join(ROOT, "data", "workflow", "step0-ft.flow.json"), encoding="utf-8"))
    refs = [(n["id"], n.get("task_ref")) for n in flow["nodes"]]
    refs = [(i, r) for i, r in refs if r]

    # 一阶：只有最后一个节点 closed，前面全 open ⇒ 必须越序 + advance 拒绝
    rows = [{"id": r, "status": "open"} for _, r in refs]
    rows[-1]["status"] = "closed"
    p1 = write_ledger(rows)
    r1 = run({"TASK_REGISTRY": p1, "WF_PUBLISHED": empty_published()}, ["--flow", FLOW, "--json"])
    d1 = json.loads(r1.stdout)
    if not d1.get("violations"):
        fails.append("一阶失败：末节点 closed 而前序 open，居然没报越序")
    r1b = run({"TASK_REGISTRY": p1, "WF_PUBLISHED": empty_published()},
              ["--flow", FLOW, "--advance", "N1"])
    if r1b.returncode != 5 or "E_ORDER_VIOLATION" not in (r1b.stdout or ""):
        fails.append("一阶失败：越序时 --advance 未拒绝（rc=%s out=%s）" % (r1b.returncode, r1b.stdout[:120]))

    # 二阶：除第一个外全部未开始，第一个 open ⇒ 无越序，advance N1 放行
    rows2 = [{"id": r, "status": "pending"} for _, r in refs]
    rows2[0]["status"] = "open"
    p2 = write_ledger(rows2)
    pe = empty_published()   # 隔离：版本台账置空，否则 N9 的"待验收"会把前序全判越序
    r2 = run({"TASK_REGISTRY": p2, "WF_PUBLISHED": pe}, ["--flow", FLOW, "--json"])
    d2 = json.loads(r2.stdout)
    if d2.get("violations"):
        fails.append("二阶失败：顺序推进时误报越序 %s" % d2["violations"][:1])
    if (d2.get("next") or {}).get("node") != "N1":
        fails.append("二阶失败：next 不是 N1（得到 %s）" % (d2.get("next") or {}).get("node"))

    # 三阶负控：把 N5 造 closed 但 N4 未完成 ⇒ 判据必须红（读的是顺序关系）
    rows3 = [{"id": r, "status": "closed"} for _, r in refs[:4]]
    rows3.append({"id": refs[4][1], "status": "closed"})   # N5 closed
    rows3[3]["status"] = "open"                            # N4 未完成
    p3 = write_ledger(rows3 + [{"id": r, "status": "pending"} for _, r in refs[5:]])
    r3 = run({"TASK_REGISTRY": p3, "WF_PUBLISHED": empty_published()}, ["--flow", FLOW, "--json"])
    d3 = json.loads(r3.stdout)
    if not any(v["node"] == "N5" for v in d3.get("violations") or []):
        fails.append("三阶负控失败：N4 open 时 N5 closed 未被判越序")

    for p in (p1, p2, p3):
        os.unlink(p)
    if fails:
        for f in fails:
            print("  ❌ " + f)
        print("RESULT: FAIL")
        return 1
    print("  ✅ 一阶 坏例：越序被拦（violations 非空 + advance rc=5 E_ORDER_VIOLATION）")
    print("  ✅ 二阶 好例：顺序推进不误报，next=N1")
    print("  ✅ 三阶 负控：N4 未完成时 N5 closed 必须判越序")
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
