#!/usr/bin/env python3
"""dispatch-run v1 —— 派单即执行：一张单 → 一次 RUN，全自动，不手工找会话

VP 用法（就是"任务调度" 1 层调用 0 层的那个接口）：
  python3 tools/dispatch-run.py --task TSK-xxx --to 陈正齐 [--sla 900] [--text "指令"] [--wait]

做的事（确定性，不靠人记）：
  1) 读台账最新行，校验该单存在且在途（open/in_progress/executing）
  2) SLA：未给则按 任务类型×优先级 取默认表（见 SLA_TABLE），不用瞎拍
  3) run-layer start（自动写 task 头 current_run_id/state/ag + run_history）
  4) --wait：等终态；缺结果 ⇒ exit 66 原样透出
  5) 输出一行 JSON：run_id / state / exit_code / tokens / result_present
"""
import json, os, subprocess, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sched-health.py")
RL = os.path.join(ROOT, "tools/run-layer.py")
LEDGER = os.path.join(ROOT, "data/task-registry.jsonl")

# SLA 默认表（分钟）：按任务类型；来源=当前团队实测节拍，可改，改要留痕
SLA_TABLE = {"REQ": 1800, "DESIGN": 2400, "DEV": 2700, "TEST": 1800, "FIX": 1200,
             "PROBE": 600, "REVIEW": 1500, "OPS": 900, "DEFAULT": 1800}
LIVE = ("open", "in_progress", "executing", "pending", "assigned")


def task_row(tid):
    row = None
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id") == tid:
                row = {**(row or {}), **r}
    return row


def sla_for(row, given):
    if given:
        return int(given)
    t = str(row.get("type") or row.get("wo_type") or row.get("id") or "")
    for k, v in SLA_TABLE.items():
        if k != "DEFAULT" and k in t.upper():
            return v
    return SLA_TABLE["DEFAULT"]


def from_health(a):
    """按调度链健康清单批量补 RUN（NO_RUN 红项）。

    总裁口径：空转开销要降，但派单是 VP 的权限 —— 所以默认只打印计划，
    真派必须显式 --apply（一条命令、可复核、可回退）。
    """
    out = subprocess.run([sys.executable, SH, "--json"], capture_output=True, text=True).stdout
    health = json.loads(out)
    # 2026-11-25 DP（陈正齐 13:17 抓到）：原来只认 code=="NO_RUN"。sched-health 把 NO_RUN 按 reason
    # 细分后（RUN_DEFERRED_BUSY / RUN_DUP_TASK / RUN_NOT_STARTED / RUN_CANNOT_START），
    # 这四类**都不再被这个入口认出来** ⇒ 报得更准，却把唯一能自动补派的入口撤掉了。
    # 现在按"能不能靠补一次 RUN 解决"收口：能补派的都收；去重类（DUP）与未归类不收。
    REDISPATCH_CODES = ("NO_RUN", "RUN_DEFERRED_BUSY", "RUN_NOT_STARTED")
    reds = [x for x in health.get("actions", [])
            if x.get("sev") == "red" and x.get("code") in REDISPATCH_CODES]
    plan = []
    for x in reds[: a.limit]:
        tid, owner = x["task"], x["owner"]
        row = task_row(tid)
        if not row:
            plan.append({"task": tid, "skip": "台账无此单"}); continue
        if owner in ("?", "", None):
            plan.append({"task": tid, "skip": "无责任席"}); continue
        sla = sla_for(row, 0)
        text = (f"补 RUN（调度器批量）：任务 {tid}《{row.get('title')}》当前台账状态 in_progress 但没有 RUN。"
                f"请在 {sla} 秒内回一句话：现在做到哪、下一步是什么、预计何时交付；确实已完成就直接写结果文件。")
        item = {"task": tid, "owner": owner, "sla_sec": sla, "text_head": text[:90]}
        if not a.apply:
            item["dry_run"] = True
            # 空跑一次 run start --dry-run：验证席位能否解析出会话（syseng 这类非 AG id 会被抓出来）
            v = subprocess.run([sys.executable, RL, "start", "--ag", owner, "--task", tid,
                                "--sla", str(sla), "--text", "dry", "--dry-run"],
                               capture_output=True, text=True).stdout.strip().splitlines()
            try:
                vr = json.loads(v[-1])
            except Exception:
                vr = {}
            item["owner_resolvable"] = vr.get("state") == "dry_run"
            if not item["owner_resolvable"]:
                item["skip"] = vr.get("error") or "席位解析不到会话"
            plan.append(item); continue
        r = subprocess.run([sys.executable, RL, "start", "--ag", owner, "--task", tid,
                            "--sla", str(sla), "--text", text,
                            "--goal", f"{tid} 在 SLA 内给出可复核的进展或交付"],
                           capture_output=True, text=True).stdout.strip().splitlines()
        try:
            rec = json.loads(r[-1])
        except Exception:
            rec = {"state": "unparsed", "raw": r[-1][:120] if r else ""}
        plan.append({**item, "run_id": rec.get("run_id"), "state": rec.get("state")})
    print(json.dumps({"ok": True, "applied": bool(a.apply), "count": len(plan), "items": plan},
                     ensure_ascii=False, indent=1))
    return 0


def main():
    ap = _UP()
    ap.add_argument("--task", default="")
    ap.add_argument("--to", default="")
    ap.add_argument("--from-health", action="store_true",
                    help="批量补 RUN：按 sched-health 红项 NO_RUN 逐条派单（默认 dry-run，需 --apply 真跑）")
    ap.add_argument("--apply", action="store_true", help="配合 --from-health：真的派，不是只打印")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--text", default="")
    ap.add_argument("--sla", type=int, default=0)
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--goal", default="", help="本 RUN 的完成判据（注入 prompt，要求会话 create_goal）")
    a = ap.parse_args()

    if a.from_health:
        return from_health(a)
    if not (a.task and a.to):
        print(json.dumps({"ok": False, "error": "需要 --task 与 --to（或用 --from-health 批量）"}, ensure_ascii=False)); return 2

    row = task_row(a.task)
    if not row:
        print(json.dumps({"ok": False, "error": "台账无此单", "task": a.task}, ensure_ascii=False)); return 3
    st = row.get("status")
    if st not in LIVE and not a.text:
        print(json.dumps({"ok": False, "error": f"该单状态 {st}，不在在途态；要给 --text 显式指令才继续",
                          "task": a.task}, ensure_ascii=False)); return 4
    if row.get("current_run_state") in ("starting", "running"):
        print(json.dumps({"ok": False, "error": "已有在跑的 RUN，先 run_wait/取消",
                          "current_run_id": row.get("current_run_id")}, ensure_ascii=False)); return 5

    sla = sla_for(row, a.sla)
    text = a.text or (f"执行任务 {a.task}：《{row.get('title')}》。"
                      f"验收标准：{row.get('acceptance_criteria') or '按台账/设计文档确定'}。"
                      f"完成后按 RUN 结果回报协议写结果文件并回一行 OK。")
    plan = {"ok": True, "dry_run": True, "task": a.task, "to": a.to, "sla_sec": sla,
            "status": st, "prohibited": row.get("current_run_state") == "running",
            "text_head": text[:120]}
    if a.dry_run:
        print(json.dumps(plan, ensure_ascii=False)); return 0
    args = [sys.executable, RL, "start", "--ag", a.to, "--task", a.task, "--sla", str(sla), "--text", text]
    if getattr(a, "goal", ""):
        args += ["--goal", a.goal]
    out = subprocess.run(args, capture_output=True, text=True).stdout.strip().splitlines()
    try:
        rec = json.loads(out[-1])
    except Exception:
        print(json.dumps({"ok": False, "error": "run start 返回不可解析", "raw": out[-1][:200] if out else ""}, ensure_ascii=False)); return 6
    run_id = rec.get("run_id")
    res = {"ok": True, "task": a.task, "to": a.to, "sla_sec": sla, "run_id": run_id, "state": rec.get("state")}
    if a.wait and run_id:
        w = subprocess.run([sys.executable, RL, "wait", run_id, "--timeout", str(sla)], capture_output=True, text=True).stdout.strip().splitlines()
        try:
            fin = json.loads(w[-1])
        except Exception:
            fin = {}
        res.update({"state": fin.get("state"), "exit_code": fin.get("exit_code"),
                    "tokens": fin.get("tokens"), "result_present": fin.get("result_present", False)})
        rr = subprocess.run([sys.executable, RL, "result", run_id], capture_output=True, text=True).stdout.strip().splitlines()
        try:
            res["result_present"] = json.loads(rr[-1]).get("result_present", False)
        except Exception:
            pass
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
