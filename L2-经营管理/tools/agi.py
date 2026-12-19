#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agi — AG 基础设施接口集（稳定面 v1）

总裁 2026-11-23 14:5x：「基础设施的接口集合，应该是一个**固定的工具集或者 SKILL**，
不是这样一条一条散乱的，以后基础设施更新升级，也只是接口内部升级或增加，AG 行为不变。」

设计约定：
  · 本文件是**唯一稳定入口**；AG 只记 `agi <名词> <动作>`，不记底层脚本名。
  · 底层脚本（seat-send / task-update / wt / check-receipt …）是**实现细节**，可换可拆。
  · 加能力 = 加子命令（向后兼容）；改内部 = 不动子命令。
  · AGI_API=1：任何子命令签名变化必须同时升这个数，并在 SKILL 里写迁移说明。

用法：
  python3 tools/agi.py seats                     列席位与可用会话
  python3 tools/agi.py send --to 陈方端 --text "…"                      纯投递（不建 RUN）
  python3 tools/agi.py send --to 陈方端 --task TSK-X --text "…"       派单即执行（自动建 RUN）；--no-run 可退回纯投递
  python3 tools/agi.py task show TSK-DEL-0440
  python3 tools/agi.py task set-status TSK-DEL-0440 done --msg "…" [--deliverables path@commit]... [--verified-by 席位]
  python3 tools/agi.py task set-branch TSK-DEL-0441 feat/F-INF-06-v1 --reason "…"
  python3 tools/agi.py accept TSK-DEL-0442 --seat 陈正齐 --plan "…" --eta 16:30 --first-action "…"
  python3 tools/agi.py unacked                 哪些单还没人接（读台账，无前置条件）
  python3 tools/agi.py sched health            一条命令判定调度链健康（红项全列、黄项汇总）
  python3 tools/agi.py sched run --task TSK-X --to 陈正飞   派单即执行（建 RUN + 投递 + 记账）
  python3 tools/agi.py run status              0 层 RUN 表：live / 僵尸 / 各状态计数
  python3 tools/agi.py receipt TSK-DEL-0440
  python3 tools/agi.py wt new --branch feat/F-INF-06-v1
  python3 tools/agi.py wt list | wt done --branch …
  python3 tools/agi.py watch [--all]
  python3 tools/agi.py rules list
  python3 tools/agi.py version
"""
from __future__ import annotations
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGI_API = 2   # v2：新增 accept / unacked（接单回执接口，总裁 2026-11-23）
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")


def run(script, args, passthrough_exit=True):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", script)] + args,
                       cwd=ROOT, capture_output=True, text=True)
    sys.stdout.write(p.stdout)
    sys.stderr.write(p.stderr)
    return p.returncode if passthrough_exit else 0


def task_show(tid):
    row = None
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") == tid:
                row = d
    if not row:
        print(json.dumps({"ok": False, "error": f"台账无此单: {tid}"}, ensure_ascii=False))
        return 2
    # 并发提示：同一张单多人在读，若近 10 分钟有 ≥2 行，明确告知"状态在动，别按自己读到的下结论"
    rows_n, last_ts = 0, ""
    for line in open(LEDGER, encoding="utf-8"):
        if f'"id": "{tid}"' in line:
            rows_n += 1
            try:
                last_ts = (json.loads(line).get("updated_ts") or last_ts)
            except Exception:
                pass
    keep = ("id", "title", "stage", "status", "owner_seat", "dispatcher", "branch",
            "current_run_id", "current_run_state", "current_run_ag", "run_history", "updated_ts",
            "acceptance_criteria", "test_cases", "agreements",
            "deliverables", "verified_by_ag", "goal")  # C4/C5 证据必须可见，否则"写了看不见"== 没写
    # ★★ 2026-11-29T14:0x（`json-truncation-census.py` 真跑逮到本行）：这里把一份 JSON 文档
    #   **按字节剪断**（[:2000]）当输出。后果不是"少看几行"：①读者把剪断处当原文结尾
    #   （引一段被剪断的 JSON 与引原文无法区分）②`jq`/`json.loads` 读它的自动化链直接失败而 rc=0
    #   ③剪断处落在 `acceptance_criteria`/`agreements` 里时，正好是最需要证据的位置。
    #   ⇒ 完整输出；过长时在**输出里自报**（"这是节选"必须成为文本的一部分，不能靠读者猜）。
    _blob = json.dumps({k: row.get(k) for k in keep}, ensure_ascii=False, indent=1)
    print(_blob)
    if len(_blob) > 20000:
        sys.stderr.write("# ⚠️ 上行 JSON 共 %d 字节，**未剪断**；若终端只显示一部分，那是终端截断\n" % len(_blob))
    # ★ 2026-11-29T14:0x：这行人的注记原来打在 stdout ⇒ **stdout 变成"JSON + 一行注释"**
    #   ⇒ `json.loads` 报 `Extra data: line 40`。判据：**一个通道只装一种东西** ——
    #   stdout 只装机器能读的 JSON，人的注记走 stderr（终端上照样看得到）。
    sys.stderr.write(f"# 台账行数 {rows_n}｜最新 updated_ts {last_ts}｜读法：本命令取最新行，勿 grep 文件末行\n")
    return 0


def token_filter(kind, value):
    """按 ag/task/run 过滤 token 账本行"""
    rows = []
    try:
        for line in open(os.path.join(ROOT, "data/dispatch/token-ledger.jsonl"), encoding="utf-8"):
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    except FileNotFoundError:
        print("{}"); return 1
    key = {"ag": "ag", "task": "task", "run": "run_id"}[kind]
    hit = [r for r in rows if str(r.get(key)) == value]
    tin = sum(int(r.get("in") or 0) for r in hit)
    tout = sum(int(r.get("out") or 0) for r in hit)
    cy = sum(float(r.get("cost_cny") or 0) for r in hit)
    # ★ 同族第二处（本件自己）：完整输出 + 超长自报，见上一条注释。
    _blob2 = json.dumps({"kind": kind, "value": value, "runs": len(hit), "tokens_in": tin, "tokens_out": tout,
                         "cost_cny": round(cy, 4), "rows": hit[-5:]}, ensure_ascii=False, indent=1)
    print(_blob2)
    if len(_blob2) > 20000:
        sys.stderr.write("# ⚠️ 上行 JSON 共 %d 字节，**未剪断**\n" % len(_blob2))
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]

    if cmd == "version":
        print(json.dumps({"agi_api": AGI_API, "tools_root": os.path.join(ROOT, "tools")}, ensure_ascii=False))
        return 0
    if cmd == "seats":
        return run("seat-send.py", ["--list"])
    if cmd == "send":
        # 派单即执行（F-INF-06）：带 --task 且带 --to 的派单自动建 RUN，消灭"在途无 RUN"这一类
        if "--task" in rest and "--to" in rest and "--no-run" not in rest:
            return run("dispatch-run.py", rest)
        return run("seat-send.py", rest)
    if cmd == "accept":
        return run("ack.py", ["accept"] + rest)
    if cmd == "unacked":
        return run("ack.py", ["unacked"] + rest)
    if cmd == "receipt":
        return run("check-receipt.py", ["--task"] + rest)
    if cmd == "watch":
        return run("watch-dispatches.py", rest)
    if cmd == "rules":
        if rest and rest[0] == "list":
            return run("ag-rules-apply.py", ["--list"])
        print("用法: agi rules list")
        return 2
    if cmd == "wt":
        return run("wt.py", rest)
    if cmd == "token":
        # 四维 token 统计：agi token day|ag|task|run [值]
        if not rest:
            print("用法: agi token day [--day YYYY-MM-DD] | ag <席位> | task <单号> | run <run_id>")
            return 2
        act, args = rest[0], rest[1:]
        if act == "day":
            return run("token-ledger.py", ["report"] + args)
        if act in ("ag", "task", "run") and args:
            return run("token-ledger.py", ["report", "--by", act]) if False else token_filter(act, args[0])
        print(f"未知 token 动作: {act}")
        return 2
    if cmd == "run":
        # 0 层 RUN 接口：start|wait|status|result|reap|cancel
        if not rest:
            print("用法: agi run start --task <id> --to <席位> [--sla 秒] | wait <run_id> | status [run_id] | result <run_id> | reap [run_id] | cancel <run_id>")
            return 2
        return run("run-layer.py", rest)
    if cmd == "sched":
        # 调度器读数面（F-INF-06）：health=一条命令判定调度链健康；run=派单即执行
        act, args = (rest[0], rest[1:]) if rest else ("health", [])
        if act == "health":
            return run("sched-health.py", args)
        if act in ("run", "dispatch"):
            return run("dispatch-run.py", args)
        print(f"未知 sched 动作: {act}（health|run）")
        return 2
    if cmd == "stage":
        return run("stage-president-item.py", rest)
    if cmd == "task":
        if not rest:
            print("用法: agi task show <id> | set-status <id> <状态> --msg '…' | set-branch <id> <分支> --reason '…' | set-ac <id> --to '…' --reason '…'")
            return 2
        act, args = rest[0], rest[1:]
        if act in ("show", "get"):
            return task_show(args[0])
        if act == "set-status":
            base = ["--id", args[0], "--status", args[1]]
            extra = []
            # 透传证据/核验参数（C4/C5 写入路径）；其余参数保持原样
            i = 2
            while i < len(args):
                a = args[i]
                if a in ("--msg", "--deliverables", "--verified-by", "--verify", "--reason", "--evidence-ref"):
                    if a == "--msg":
                        extra += ["--confirm-msg", args[i + 1]]
                    else:
                        extra += [a, args[i + 1]]
                    i += 2
                    continue
                i += 1
            if not any(x == "--confirm-msg" for x in extra):
                extra += ["--confirm-msg", "agi 调用"]
            return run("task-update.py", base + extra)
        if act == "set-branch":
            return run("task-set-branch.py", ["--task", args[0], "--branch", args[1]] +
                       (["--reason", args[args.index("--reason") + 1]] if "--reason" in args else []))
        if act == "set-ac":
            return run("task-amend.py", ["--id", args[0]] + args[1:])
        print(f"未知 task 动作: {act}")
        return 2
    print(f"未知子命令: {cmd}（agi help 看全部）")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
