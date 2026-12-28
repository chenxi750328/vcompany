#!/usr/bin/env python3
"""owner-recover-from-history.py — 从台账历史行恢复被后期写丢的 owner_seat

背景（2026-11-22 09:2x）：owner-canonical-apply 的 plan() 只看「当前生效行」的 owner 字段，
判不出就记 unfillable → 批 B 把 166 单写成 UNASSIGNED。复核发现其中 **164 单在更早的历史行里
owner_seat 是有值的**（chenxiaojiu 92 / chenzhengfei 25 / chenfangsi 14 …）。
⇒ 不是"没人认领"，是"认领记录被后续整行覆盖时丢了"。台账是 append-only，历史行仍在，
   所以可以按 append-only 方式恢复：追加一行完整行，把 owner_seat 写回历史值。

判据：
  ① 只处理「当前 owner_seat 为空或 UNASSIGNED」且「历史行存在非空 owner_seat」的任务
  ② 取**最后一条非空历史值**（最近一次被明确指派的记录），并记下该行行号作为证据
  ③ 历史值是脏串时按编制表 id 提取（'chenxiaojiu (VP) 派单（…）' → chenxiaojiu）；
     提取不到的保持 UNASSIGNED 并标 history_recovered_unparsable，交人工
  ④ 写入 = 完整行（先取 taskstore.effective 为底），不回滚、不删历史

用法：
  python3 tools/owner-recover-from-history.py --dry-run
  python3 tools/owner-recover-from-history.py --apply
"""
import json
import os
import re
import sys

sys.path.insert(0, "/home/cx/dptest/tools")
import taskstore  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
REG = os.path.join(ROOT, "data", "task-registry.jsonl")


def known_ids():
    ids = set()
    p = os.path.join(ROOT, "config", "agnet", "clones.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        for c in (d.get("clones") or d.get("agents") or []):
            if isinstance(c, dict):
                for k in ("clone_id", "ag", "ag_id", "id"):
                    if c.get(k):
                        ids.add(str(c[k]))
    except Exception:
        pass
    p2 = os.path.join(ROOT, "reports", "smartag-roster.json")
    try:
        d = json.load(open(p2, encoding="utf-8"))
        for a in (d.get("agents") or []):
            if isinstance(a, dict):
                for k in ("ag", "id"):
                    if a.get(k):
                        ids.add(str(a[k]))
    except Exception:
        pass
    ids.add("president")
    return ids


def normalise(raw, ids):
    """把历史里的 owner_seat 串规整成编制表 id；取不到返回 (None, 说明)"""
    s = str(raw or "").strip()
    if not s:
        return None, "empty"
    if s in ids:
        return s, "exact"
    # '+ 分隔的联席写法：逐段规整后拼回
    parts = [p.strip() for p in s.replace("＋", "+").split("+") if p.strip()]
    if len(parts) > 1:
        got = [normalise(p, ids)[0] for p in parts]
        if all(got):
            return "+".join(got), "split"
    # 串里含已知 id（'chenxiaojiu (VP) 派单（…）'）
    hits = [i for i in sorted(ids, key=len, reverse=True) if re.search(r"(?<![a-z0-9_-])" + re.escape(i) + r"(?![a-z0-9_-])", s)]
    if hits:
        return hits[0], "embedded"
    return None, "unparsable"


def main():
    ap = _UP()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    ids = known_ids()
    hist = {}
    for lineno, line in enumerate(open(REG, encoding="utf-8"), 1):
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        i = d.get("id")
        if i:
            hist.setdefault(i, []).append((lineno, d))

    allrows = taskstore.latest_all() or {}
    plan, unp = [], []
    for tid, r in allrows.items():
        cur = str(r.get("owner_seat") or "").strip()
        if cur and cur != "UNASSIGNED":
            continue
        cands = [(ln, str(d.get("owner_seat") or "").strip()) for ln, d in hist.get(tid, [])
                 if str(d.get("owner_seat") or "").strip() not in ("", "UNASSIGNED")]
        if not cands:
            continue
        ln, raw = cands[-1]          # 最后一条非空历史值 = 最近一次明确指派
        norm, how = normalise(raw, ids)
        if not norm:
            unp.append((tid, ln, raw))
            continue
        plan.append((tid, norm, raw, ln, how))

    if not a.apply:
        print(json.dumps({
            "dry_run": True, "recoverable": len(plan), "unparsable": len(unp),
            "sample": [{"task": t, "owner_seat": n, "owner_raw": raw[:40], "line": ln, "how": how}
                       for t, n, raw, ln, how in plan[:8]],
            "unparsable_sample": [{"task": t, "line": ln, "raw": raw[:50]} for t, ln, raw in unp[:5]],
        }, ensure_ascii=False, indent=1))
        return 0

    done = 0
    for tid, norm, raw, ln, how in plan:
        base = taskstore.effective(tid) or {}
        row = {k: v for k, v in base.items() if k != "_events"}
        row.update({
            "ev": "owner-recover", "task_id": tid, "by": "chenxiaojiu/DP(CTO)",
            "owner_seat": norm, "owner_raw": raw, "owner_source": "history_recovered",
            "owner_evidence": "registry L%d（最后一条非空 owner_seat 历史值，%s 规整）" % (ln, how),
            "owner_canonical_applied": True,
            "owner_is_default": False,
            "reason": "从台账历史行恢复 owner_seat：批 B 因只看当前生效行而误判为 unfillable，"
                      "历史行仍有明确指派（append-only，可恢复）",
        })
        taskstore.append_event(tid, row)
        done += 1
    taskstore.rebuild_index()
    print(json.dumps({"recovered": done, "unparsable": len(unp)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
