#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0467 回归测试：ledger-reader 的过滤/拒绝/分类行为。"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools/ledger-reader.py")
REG = os.path.join(ROOT, "data/task-registry.jsonl")
PY = sys.executable


def run(args):
    p = subprocess.run([PY, TOOL] + args, text=True, capture_output=True)
    return p.returncode, p.stdout, p.stderr


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def fixture(entries, path):
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    row = {"id": "TSK-TEST-NEG", "status": "in_progress", "updated_ts": now, "change_history": []}
    for f, t, reason in entries:
        row["change_history"].append({"from": f, "to": t, "ts": now, "reason": reason})
    open(path, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    checks = []
    before = sha(REG)

    # 1) 生产台账：默认拒绝、声明过滤后放行
    rc, _, err = run(["--mode", "stats"])
    checks.append(("default stats rejected", rc == 2 and "E_UNFILTERED" in err))
    rc, out, _ = run(["--mode", "stats", "--filtered", "--json"])
    checks.append(("filtered stats ok", rc == 0 and json.loads(out)["same_state"]["same_state"] > 0))

    # 2) 生产 blocked：合计守恒，3 条无前缀进 uncategorized
    rc, out, _ = run(["--mode", "blocked", "--json"])
    b = json.loads(out)["blocked"]
    checks.append(("blocked total", rc == 0 and b["total"] == sum(b["counts"].values())))
    checks.append(("blocked uncategorized 3", b["counts"].get("uncategorized") == 3))
    checks.append(("known 3 ids", [x["id"] for x in b["groups"]["uncategorized"]] ==
                   ["TSK-GRV-0223", "TSK-GRV-0231", "TSK-GRV-0342"]))
    # 定序用 revert_reason 首次进入 history 的 ts，不用 updated_ts
    rc, out, _ = run(["--mode", "status-history", "--task", "TSK-DEL-20261185", "--filtered", "--json"])
    h = json.loads(out)["status_history"]
    checks.append(("reason first ts", rc == 0 and h["reason_first_ts"] == "2026-11-21T16:03:46+08:00"
                   and h["updated_ts"] != h["reason_first_ts"]))

    # 2.5) 三口径：all > dedup，且 fold/dedup 的事件数一致
    rc, out, _ = run(["--mode", "lens", "--json"])
    lenses = json.loads(out)["lenses"]
    checks.append(("lens all > dedup", rc == 0 and lenses["all"]["same_state"]["entries"] > lenses["dedup"]["same_state"]["entries"]))
    checks.append(("lens fold <= dedup <= all", lenses["fold"]["same_state"]["entries"] <= lenses["dedup"]["same_state"]["entries"] <= lenses["all"]["same_state"]["entries"]))
    # 2.6) 域：lens 的 all 必须等于“有 from+to 的 history 条目”，不能把 ruling/action-only 算进来
    rows = [json.loads(x) for x in open(REG, encoding="utf-8") if x.strip()]
    hist = [(r, h) for r in rows for h in (r.get("change_history") or []) if isinstance(h, dict)]
    domain = [(r, h) for r, h in hist if "from" in h and "to" in h]
    checks.append(("lens all uses from+to domain",
                   lenses["all"]["same_state"]["entries"] == len(domain) and len(domain) < len(hist)))

    # 3) 负例：1 真变更 + 1 同态重写
    with tempfile.TemporaryDirectory() as d:
        neg = os.path.join(d, "ledger.jsonl")
        fixture([("open", "in_progress", "真实变更"),
                 ("in_progress", "in_progress", "WAITSEAT: 同态重写")], neg)
        rc, out, _ = run(["--registry", neg, "--mode", "stats", "--allow-unfiltered", "--json"])
        u = json.loads(out)["today_status_changes"]
        checks.append(("neg unfiltered=2", rc == 0 and u["unfiltered"] == 2))
        rc, out, _ = run(["--registry", neg, "--mode", "stats", "--filtered", "--json"])
        f = json.loads(out)["today_status_changes"]
        checks.append(("neg filtered=1", rc == 0 and f["filtered"] == 1))
        # 状态历史默认拒绝
        rc, _, err = run(["--registry", neg, "--mode", "status-history", "--task", "TSK-TEST-NEG"])
        checks.append(("status-history reject", rc == 2 and "E_UNFILTERED" in err))
        # 列缺失必须拒绝
        bare = os.path.join(d, "bare.jsonl")
        open(bare, "w", encoding="utf-8").write('{"foo": 1}\n')
        rc, _, err = run(["--registry", bare, "--mode", "blocked"])
        checks.append(("missing column rejected", rc == 2 and "E_MISSING_COLUMN" in err))
        # 行数不符必须拒绝
        rc, _, err = run(["--registry", neg, "--mode", "blocked", "--expect-lines", "99"])
        checks.append(("line count rejected", rc == 2 and "E_LINE_COUNT" in err))
        # 无前缀 blocked 必须进 uncategorized
        bl = os.path.join(d, "blocked.jsonl")
        now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        open(bl, "w", encoding="utf-8").write("\n".join([
            json.dumps({"id": "T-P", "status": "blocked", "revert_reason": "NODISPATCH: x", "updated_ts": now}, ensure_ascii=False),
            json.dumps({"id": "T-U", "status": "blocked", "revert_reason": "撤销误标 stale：无前缀", "updated_ts": now}, ensure_ascii=False),
        ]) + "\n")
        rc, out, _ = run(["--registry", bl, "--mode", "blocked", "--json"])
        bb = json.loads(out)["blocked"]
        checks.append(("blocked neg uncategorized", rc == 0 and [x["id"] for x in bb["groups"]["uncategorized"]] == ["T-U"]))

    checks.append(("source registry unchanged", before == sha(REG)))
    bad = [n for n, ok in checks if not ok]
    for n, ok in checks:
        print(("PASS " if ok else "FAIL ") + n)
    print("TOTAL %d/%d" % (len(checks) - len(bad), len(checks)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
