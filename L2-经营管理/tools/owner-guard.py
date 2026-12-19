#!/usr/bin/env python3
"""owner-guard.py — 责任席/关键字段的公共校验（所有写路径共用）

为什么要有它（2026-11-22 09:2x 复盘）：VP 要求「把 owner_seat 校验抽成公共函数挡在所有写路径上」。
查证后先纠正一个前提：
  · task-register.py 181-195 行已有 owner_seat 必填 + 脏值拒收 + 建议（TSK-DEC-0402 裁 A）；
  · 166 条『unfillable』里 **157 条在建单首行时 owner_seat 是有值的**。
  ⇒ 入口校验基本有效，真正的漏点是**后续 append 把整行字段冲掉**（局部事件/整行覆盖）。
所以本工具两件事，缺一不可：

  A. validate_owner(row)  —— 入口校验（供所有建单路径调用，逻辑单点化）
  B. detect_regression(prev, new) —— 追加前的回归检测：
     关键字段（status/owner_seat/dedup_key/category/created_ts/period）
     在 prev 有值、在 new 变空 ⇒ 视为「用缺字段的行覆盖完整状态」，拒绝写入。

用法：
  python3 tools/owner-guard.py --check-json /tmp/task.json          # 入口校验单条
  python3 tools/owner-guard.py --audit                             # 扫历史，找已发生的字段回归
"""
import argparse
import json
import os
import re
import sys

ROOT = "/home/cx/dptest"
PLACEHOLDERS = {"", "none", "null", "tbd", "待定", "?", "-", "—", "n/a", "na", "x", "xx", "xxx"}
KEY_FIELDS = ("status", "owner_seat", "dedup_key", "category", "created_ts", "period")

# spec_gap（VP 2026-11-22 裁）：把"缺"表达成可统计的已知缺口；标签不许贴在已填字段上
SPEC_GAP_ENUM = ("legacy_no_acceptance", "legacy_done_no_acceptance", "legacy_no_dedup_key")
SPEC_GAP_REQUIRE_EMPTY = {"legacy_no_acceptance": "acceptance_criteria",
                          "legacy_done_no_acceptance": "acceptance_criteria",
                          "legacy_no_dedup_key": "dedup_key"}
# 2026-11-29：canceled/cancelled 两种拼写台账并存（行级 49/6）⇒ 两个都进终态集
_TERMINAL = {"done", "closed", "verified", "accepted", "canceled", "cancelled", "rejected"}
# 合法清空：这些事件本来就要把字段置空，不算回归
INTENDED_CLEAR = {
    ("period-clear", "period"),        # 0359=A 关停：摘 period 是动作本身
    ("cancel", "period"),              # 取消时清周期
}


def _ids_and_names():
    ids, names = set(), {}
    p = os.path.join(ROOT, "config", "agnet", "clones.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        for c in (d.get("clones") or d.get("agents") or []):
            if isinstance(c, dict):
                for k in ("clone_id", "ag", "ag_id", "id"):
                    if c.get(k):
                        ids.add(str(c[k]))
                for k in ("display", "name", "seat", "dsh_title"):
                    if c.get(k):
                        names[str(c[k]).strip()] = c.get("clone_id") or c.get("ag") or c.get("id")
    except Exception:
        pass
    p2 = os.path.join(ROOT, "reports", "smartag-roster.json")
    try:
        d = json.load(open(p2, encoding="utf-8"))
        for a in (d.get("agents") or []):
            if isinstance(a, dict):
                aid = a.get("ag") or a.get("id")
                if aid:
                    ids.add(str(aid))
                    for k in ("display", "rosterSeat"):
                        if a.get(k):
                            names[str(a[k]).strip()] = aid
                    for old in (a.get("oldIds") or []):
                        names[str(old).strip()] = aid
    except Exception:
        pass
    ids.add("president")
    return ids, names


def validate_owner(row, category=None):
    """返回 (ok, problems, normalised_owner)。category=DEC 且等待总裁裁时允许 president。"""
    ids, names = _ids_and_names()
    owner = str(row.get("owner_seat") or "").strip()
    cat = str(category or row.get("category") or "").upper()
    if owner.lower() in PLACEHOLDERS:
        if cat == "DEC" and str(row.get("owner_seat") or "").strip().lower() in ("president",):
            return True, [], "president"
        return False, ["owner_seat（责任席）缺失 —— 建单必须显式指定（可为未定，但要写清由谁承接）"], ""
    parts = [p.strip() for p in owner.replace("＋", "+").split("+") if p.strip()]
    bad = [p for p in parts if p not in ids]
    if bad:
        sug = "；".join("%s → %s" % (b, names.get(b) or ("编制表无此名（若为显示名，请改 ag_id）")) for b in bad)
        return False, ["owner_seat 含非法值 %s（须为编制表 ag_id）%s" % (bad, "；建议：" + sug)], owner
    norm = "+".join(parts)
    if len(parts) == 1 and owner in names and names[owner]:
        norm = names[owner]      # 显示名 → ag_id（入口默认归一）
    return True, [], norm


def validate_spec_gap(row):
    """校验 spec_gap 标签：枚举合法 + 对应字段确实为空 + *_done_* 要求终态"""
    gaps = row.get("spec_gap") or []
    if not isinstance(gaps, (list, tuple)):
        return False, ["spec_gap 必须是列表"]
    probs = []
    for g in gaps:
        if g not in SPEC_GAP_ENUM:
            probs.append("spec_gap 含非法值 %r（枚举：%s）" % (g, list(SPEC_GAP_ENUM)))
            continue
        f = SPEC_GAP_REQUIRE_EMPTY.get(g)
        if f and str(row.get(f) or "").strip():
            probs.append("spec_gap=%s 但 %s 已有值 —— 缺口标签不能贴在已填字段上" % (g, f))
        if g == "legacy_done_no_acceptance" and str(row.get("status") or "") not in _TERMINAL:
            probs.append("spec_gap=legacy_done_no_acceptance 要求终态，当前 status=%r" % row.get("status"))
    return (not probs), probs


def detect_regression(prev, new):
    """prev 有值、new 变空 的关键字段 → 视为回归（用缺字段的行覆盖完整状态）"""
    out = []
    for f in KEY_FIELDS:
        pv = prev.get(f)
        nv = new.get(f)
        if pv not in (None, "", []) and nv in (None, "", []):
            out.append(f)
    return out


def audit():
    """扫 data/tasks/*.jsonl：找出真实发生过的字段回归（相邻两行比对）"""
    d = os.path.join(ROOT, "data", "tasks")
    hits = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".jsonl"):
            continue
        tid = fn[:-6]
        rows = []
        for line in open(os.path.join(d, fn), encoding="utf-8"):
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        prev = None
        for i, r in enumerate(rows):
            if prev:
                lost = [f for f in detect_regression(prev, r)
                        if (str(r.get("ev")), f) not in INTENDED_CLEAR]
                if lost:
                    hits.append({"task_id": tid, "row": i + 1, "lost_fields": lost,
                                 "by": r.get("by"), "ev": r.get("ev")})
            # 只把"有内容"的行当作基线，避免拿空行反复比
            if any(r.get(f) not in (None, "", []) for f in KEY_FIELDS):
                prev = r
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-json", default="")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.check_json:
        row = json.load(open(a.check_json, encoding="utf-8"))
        ok, probs, norm = validate_owner(row)
        print(json.dumps({"ok": ok, "problems": probs, "normalised_owner": norm}, ensure_ascii=False, indent=1))
        return 0 if ok else 1
    if a.audit:
        hits = audit()
        out = {"rows_with_field_regression": len(hits),
               "by_ev": {}, "sample": hits[:10]}
        for h in hits:
            out["by_ev"][str(h.get("ev"))] = out["by_ev"].get(str(h.get("ev")), 0) + 1
        print(json.dumps(out, ensure_ascii=False, indent=1))
        if a.json:
            json.dump(out, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
