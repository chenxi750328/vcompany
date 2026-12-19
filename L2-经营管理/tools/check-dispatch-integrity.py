#!/usr/bin/env python3
"""派单完整性守门（TSK-DEL-0729 提出，陈正齐 2026-11-29）

背景：实测派单方直接 patch task-registry.jsonl 的 current_run_id，绕过
task-update.py（不刷 updated_ts）与 run-layer.py start（不落 runs.jsonl）。
后果：run/queue/schedule/chat 四层全无记录 ⇒ 调度器看不见「已派过」⇒ 重复派单且不可追溯。

判据（每次「派单已发生」必须三点全真）：
  ① current_run_id 非空
  ② 该 run_id 在 runs.jsonl 里存在（写了）
  ③ updated_ts 晚于 created_ts（走了工具）

任一不成立 ⇒ 报『派单绕过接口面』。退出码 1。

用法：python3 tools/check-dispatch-integrity.py [--json] [--limit N]
"""
import json, os, sys

ROOT = "/home/cx/dptest"
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
RUNS = os.path.join(ROOT, "data", "dispatch", "runs.jsonl")


def load_registry():
    last = {}
    for line in open(REG, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("id"):
            last[r["id"]] = r
    return last


def load_run_ids():
    ids = set()
    if not os.path.exists(RUNS):
        return ids
    for line in open(RUNS, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("run_id"):
            ids.add(r["run_id"])
    return ids


def main():
    as_json = "--json" in sys.argv
    limit = None
    if "--limit" in sys.argv:
        try:
            limit = int(sys.argv[sys.argv.index("--limit") + 1])
        except Exception:
            pass

    reg = load_registry()
    runs = load_run_ids()

    rows = []
    for tid, r in reg.items():
        rid = str(r.get("current_run_id") or "").strip()
        if not rid:
            continue
        c1 = True                                    # ① 有 id
        c2 = rid in runs                             # ② 落表了
        ct = str(r.get("created_ts") or "")
        ut = str(r.get("updated_ts") or "")
        c3 = bool(ut) and bool(ct) and ut > ct       # ③ 走了工具
        if not (c1 and c2 and c3):
            rows.append({
                "task": tid, "run_id": rid,
                "c1_has_id": c1, "c2_in_runs": c2, "c3_updated_ts_moved": c3,
                "created_ts": ct, "updated_ts": ut,
                "verdict": "派单绕过接口面",
            })

    rows.sort(key=lambda x: x["updated_ts"] or "")
    if limit:
        rows = rows[-limit:]

    if as_json:
        print(json.dumps({"total_checked": len([1 for r in reg.values() if str(r.get('current_run_id') or '').strip()]),
                          "violations": len(rows), "rows": rows}, ensure_ascii=False, indent=2))
    else:
        n_checked = len([1 for r in reg.values() if str(r.get('current_run_id') or '').strip()])
        print("=" * 72)
        print("派单完整性守门：检查 %d 张带 current_run_id 的卡" % n_checked)
        print("=" * 72)
        print("判据三点全真才算正常：①有 id ②run 在 runs.jsonl ③updated_ts > created_ts")
        print()
        if not rows:
            print("  ✅ 无违规：全部派单都走了接口面")
        else:
            print("  ❌ 发现 %d 张卡『派单绕过接口面』：" % len(rows))
            for x in rows:
                miss = []
                if not x["c2_in_runs"]:
                    miss.append("run 不在 runs.jsonl")
                if not x["c3_updated_ts_moved"]:
                    miss.append("updated_ts 未刷新")
                print("    %-24s %s" % (x["task"], x["run_id"][:34]))
                print("      └ 缺：%s ｜ created=%s updated=%s"
                      % ("、".join(miss), x["created_ts"][:19], x["updated_ts"][:19]))
        print()
        print("⇒ 退出码 0=干净 / 1=有绕过")
    sys.exit(0 if not rows else 1)


if __name__ == "__main__":
    main()
