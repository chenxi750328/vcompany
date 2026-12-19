#!/usr/bin/env python3
# tools/goal-migrate.py — 会话 GOAL 的导出与迁移计划
#
# 复算结论（2026-10-10）：DSH 的 goal 是**会话级运行时句柄**，真源在
# ~/.dsh-02/storages/session_projcache/sessions/session-<sid>.json 的
# record.rows.goal.val（{current:{goal,roundsStarted,createdAt,updatedAt},seenGoalIds,failure}）。
# 它和 schedule 一样绑 sid：分身换会话/路由切 main 时 goal 不会自动跟走。
# 本脚本只导出与生成计划；真正的 goal 只能在目标会话内用 create_goal 重建。

import datetime, glob, json, os, sys
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

IDX = "/home/cx/.dsh-02/storages/session_projcache/sessions/*.json"
CLONES = "/home/cx/dptest/config/agnet/clones.json"
LEDGER = "/home/cx/dptest/reports/goal-ledger.jsonl"


def ts(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).astimezone().isoformat() if ms else None


def main():
    ap = _UP()
    ap.add_argument("--apply-note", help="迁移落地会话的 clone_id（写台账，不自动创建 goal）")
    args = ap.parse_args()

    clones = json.load(open(CLONES, encoding="utf-8"))["clones"]
    by_sid = {str(c.get("sid_current", "")).replace("session-", ""): c["clone_id"] for c in clones}

    goals = []
    for f in glob.glob(IDX):
        sid = os.path.basename(f).replace("session-", "").replace(".json", "")
        try:
            row = json.load(open(f, encoding="utf-8"))["record"]["rows"].get("goal")
        except Exception:
            continue
        val = (row or {}).get("val") or {}
        cur = val.get("current")
        if not cur:
            continue
        g = cur.get("goal") or {}
        goals.append({
            "sid": sid,
            "clone_id": by_sid.get(sid),
            "goal_id": g.get("id"),
            "revision": g.get("revision"),
            "phase": g.get("phase"),
            "max_rounds": g.get("maxGoalRounds"),
            "rounds_started": cur.get("roundsStarted"),
            "created": ts(cur.get("createdAt")),
            "updated": ts(cur.get("updatedAt")),
            "objective": g.get("objective"),
        })

    goals.sort(key=lambda g: g["updated"] or "", reverse=True)
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        for g in goals:
            fh.write(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(),
                                 "event": "goal-export", **g}, ensure_ascii=False) + "\n")

    print(f"导出 {len(goals)} 个 goal（台账 {LEDGER}）")
    for g in goals:
        print(f"  {g['clone_id'] or '(未登记会话)'} sid={g['sid'][:8]} phase={g['phase']} "
              f"rounds={g['rounds_started']}/{g['max_rounds']} updated={g['updated']}")
        print(f"    objective: {(g['objective'] or '')[:120]}")
    if args.apply_note:
        with open(LEDGER, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(),
                                 "event": "goal-migrate-note", "target_clone": args.apply_note},
                                ensure_ascii=False) + "\n")
        print(f"迁移目标登记：{args.apply_note}（goal 需在该会话内 create_goal 重建）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
