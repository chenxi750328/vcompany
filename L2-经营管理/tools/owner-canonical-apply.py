#!/usr/bin/env python3
"""owner-canonical-apply.py — owner 归并写回（批 A 表 + 批 B VP 裁定），append-only

VP 2026-11-22 裁定（写死，不许改判）：
  批 A（能由别名表机械归并）：
    ① 必须保留 owner_raw（原值原样），只新增 owner_seat 规范值
    ② DP → chenxiaojiu，同时写 clone_actor="DP"（席位归并到人，分身信息不能丢）
    ③ co_owners 一律数组，按 id 字典序（顺序无关，便于 diff）
  批 B（只能人判）：
    '' 空值      → 先按 created_by → dispatcher 回落（source=created_by_fallback）；
                   回落也空 ⇒ owner_seat="UNASSIGNED"，note="legacy 无 owner 可回落"
    chenfanzhu   → chenfangzhu（source=manual+similarity_0.95）
    kimi-writer  → UNASSIGNED（工具名，非席位）
    chenfangxiao → chenxiaojiu（编制对应席位，飞书账号待绑；source=manual+bianzhi）
    dev          → UNASSIGNED（歧义：陈正飞/陈方筑）
    执行AG        → UNASSIGNED（无主语）
  判据：能由编制表/编制对应推出的才归并；只能靠猜的一律 UNASSIGNED + note 写明缺什么。

用法：
  python3 tools/owner-canonical-apply.py --dry-run        # 只算，不改
  python3 tools/owner-canonical-apply.py --apply          # 写回（每单一行事件）
  python3 tools/owner-canonical-apply.py --apply --batch A    # 只写批 A
  python3 tools/owner-canonical-apply.py --apply --batch B    # 只写批 B
"""
import collections, json, os, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
MAP = os.path.join(ROOT, "reports", "owner-canonical-map.jsonl")
MANUAL_RULING = {
    "chenfanzhu":   {"owner_seat": "chenfangzhu", "source": "manual+similarity_0.95"},
    "kimi-writer":  {"owner_seat": "UNASSIGNED", "source": "manual",
                     "note": "非席位标识（工具名），不可归并到任何席"},
    "chenfangxiao": {"owner_seat": "chenxiaojiu", "source": "manual+bianzhi",
                     "note": "编制对应席位，飞书账号待绑"},
    "dev":          {"owner_seat": "UNASSIGNED", "source": "manual",
                     "note": "歧义：陈正飞/陈方筑，需按任务上下文定"},
    "执行AG":        {"owner_seat": "UNASSIGNED", "source": "manual", "note": "无主语"},
}
# VP 2026-11-22 裁定（查 clones.json 真源后）：clone_actor 只允许登记过的 clone_id
# （main/QWFN/DP/QWFN2，见 config/agnet/clones.json）；别名一律落 clone_actor_raw，不新造分身名。
# 「陈小九-CTO」= DP 的 dsh_title（总裁 2026-11-15 裁定），不是第四个分身 ⇒ 值仍是 "DP"。
CLONE_ACTOR = {"DP": ("DP", None), "chenxiaojiu-CTO": ("DP", "chenxiaojiu-CTO")}


def load_map():
    out = {}
    if os.path.exists(MAP):
        for line in open(MAP, encoding="utf-8"):
            line = line.strip()
            if line:
                r = json.loads(line)
                out[r["raw"]] = r
    return out


def plan(allrows, amap):
    A, B = [], []
    for tid, r in sorted(allrows.items()):
        raw = str(r.get("owner_seat") or "").strip()
        if r.get("owner_canonical_applied"):
            continue
        if raw in amap:
            m = amap[raw]
            ev = {"owner_seat": m["canonical"], "owner_raw": raw,
                  "owner_source": "canonical_map", "owner_evidence": m.get("evidence")}
            if m.get("co_owners"):
                ev["co_owners"] = sorted(set(m["co_owners"]))
            if raw in CLONE_ACTOR:
                ca, raw_alias = CLONE_ACTOR[raw]
                ev["clone_actor"] = ca
                if raw_alias:
                    ev["clone_actor_raw"] = raw_alias
            A.append((tid, ev))
            continue
        if raw == "":
            fb = str(r.get("created_by") or r.get("dispatcher") or "").strip()
            ev = {"owner_raw": "", "owner_seat": fb or "UNASSIGNED",
                  "owner_source": "created_by_fallback" if fb else "unfillable",
                  "note": None if fb else "legacy 无 owner 可回落"}
            B.append((tid, ev))
            continue
        if raw in MANUAL_RULING:
            m = MANUAL_RULING[raw]
            ev = {"owner_seat": m["owner_seat"], "owner_raw": raw, "owner_source": m["source"]}
            if m.get("note"):
                ev["note"] = m["note"]
            B.append((tid, ev))
    return A, B


def main():
    ap = _UP()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--batch", choices=["A", "B"])
    ap.add_argument("--verify", action="store_true",
                    help="批 A 写回后按 VP 四条判据复算（不写台账）")
    a = ap.parse_args()
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import taskstore
    allrows = taskstore.latest_all() or {}
    amap = load_map()
    A, B = plan(allrows, amap)
    chosen = (A + B) if not a.batch else (A if a.batch == "A" else B)
    summary = {
        "batch_A_tasks": len(A),
        "batch_B_tasks": len(B),
        "B_by_target": dict(collections.Counter(ev["owner_seat"] for _, ev in B).most_common()),
        "B_by_source": dict(collections.Counter(ev.get("owner_source") for _, ev in B).most_common()),
        "co_owners_rows": sum(1 for _, ev in A if ev.get("co_owners")),
        "clone_actor_rows": sum(1 for _, ev in A if ev.get("clone_actor")),
    }
    if a.verify:
        import json as _j
        reg = {}
        for line in open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8"):
            line = line.strip()
            if line:
                r = _j.loads(line); i = r.get("id") or r.get("task_id")
                if i: reg[i] = r
        a_raws = {m["raw"] for m in amap.values()}
        hit = [(t, r) for t, r in allrows.items() if str(r.get("owner_raw") or "") in a_raws]
        both = [t for t, r in hit if str(r.get("owner_seat") or "").strip() and str(r.get("owner_raw") or "").strip()]
        exact = [t for t, r in hit if amap.get(str(r.get("owner_raw"))) and
                 r.get("owner_seat") == amap[str(r.get("owner_raw"))]["canonical"]]
        co_bad = [t for t, r in hit if r.get("co_owners") and list(r["co_owners"]) != sorted(r["co_owners"])]
        residual = [t for t in reg if t in allrows and str(allrows[t].get("status")) != str(reg[t].get("status"))]
        unassigned = sum(1 for r in allrows.values() if r.get("owner_seat") == "UNASSIGNED")
        out = {"batch_A_expected": 59, "rows_with_owner_raw_and_seat": len(both),
               "owner_raw_exact_match_map": len(exact), "co_owners_sorted_ok": len(co_bad) == 0,
               "state_residual_vs_registry": len(residual), "UNASSIGNED_visible": unassigned,
               "sample_owner_raw": [allrows[t].get("owner_raw") for t in both[:5]],
               "pass": len(both) == 59 and len(exact) == 59 and not co_bad and not residual}
        print(_j.dumps(out, ensure_ascii=False, indent=1))
        return 0 if out["pass"] else 1

    if not a.apply:
        print(json.dumps({"dry_run": True, "would_write": len(chosen), **summary}, ensure_ascii=False, indent=1))
        return 0
    n = 0
    for tid, ev in chosen:
        # 2026-11-22 修复（VP 09:1x 实测：批 A 后 59 单视图 status=None）：
        # 本工具原先只 append「只含 owner 字段的局部事件」，而 taskstore 的读法是
        # 「最后一行生效、不做字段合并」⇒ 局部事件一写，最后一行就没有 status/period，
        # 视图被抹成 None。现改为「全量行写入」：以当前生效行为底、叠加 owner 字段再 append。
        # 与 VP 选项②"单条写路径"同向：写进去的永远是完整行，任何读者按最后一行读都拿全量状态。
        base = taskstore.effective(tid) or {}
        row = {k: v for k, v in base.items() if k != "_events"}
        row.update(ev)
        row.update({"ev": "owner", "by": "chenxiaojiu/DP(CTO)",
                    "reason": "owner 归并写回（VP 2026-11-22 批准：批 A 别名表 + 批 B 六条裁定）",
                    "owner_canonical_applied": True,
                    "task_id": tid})
        row.pop("_events", None)
        taskstore.append_event(tid, row)
        n += 1
    taskstore.rebuild_index()
    print(json.dumps({"written": n, "mode": "full-row", **summary}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
