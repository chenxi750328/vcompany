#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0741 判据件：**「字段存在但恒空」必须报 field_present_empty，不许只回 0**。

现场（VP 2026-11-29T12:55）：台账 1470 张、`executor_ag` 非空 **0** 张。
  查询本身成功、结果是 0 —— 而 `0` 与「压根没有对象」在输出上**同形**：
  读者无法区分「没有人当过执行者」「字段没写进去」「我查错了字段」。

口径（本件实现）：
  · 三态分开：`present_empty`（键在、值为空）/ `absent_key`（键都不在）/ `filled`
  · 恒空判定：`filled==0 且 present_empty>0` ⇒ 报 `field_present_empty=<N> domain=<M>`
  · 空处必须给**写入点分布**（via / rev）—— 不许用「日期多样 / 作者多样」推断多个写入点
  · 同一事实两个位置（`intent_hash` 顶层 vs agreements[]）必须报来源，不许静默取其一

用法：
  python3 tools/field-presence-0741.py --field executor_ag
  python3 tools/field-presence-0741.py --field entry.by_session      # 支持点路径
  python3 tools/field-presence-0741.py --intent-hash
退出码：0 有值且可与空区分 / 3 存在恒空字段或来源不一致（FINDINGS）/ 4 域为空（不可判）
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY", os.path.join(ROOT, "data", "task-registry.jsonl"))


def load_last(path=REG):
    last, n = {}, 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:                                      # noqa: BLE001
                continue
            tid = d.get("id")
            if not tid:
                continue
            n += 1
            last[tid] = (i, d)
    return last, n


def getpath(row, dotted):
    cur = row
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return ("absent_key", None)
        if part not in cur:
            return ("absent_key", None)
        cur = cur[part]
    if cur is None or (isinstance(cur, str) and not cur.strip()) or cur == [] or cur == {}:
        return ("present_empty", cur)
    return ("filled", cur)


def presence(last, field):
    state = collections.Counter()
    filled_ids, empty_ids, absent_ids = [], [], []
    by_cat = collections.defaultdict(lambda: collections.Counter())
    for tid, (_ln, row) in last.items():
        st, val = getpath(row, field)
        state[st] += 1
        cat = str(row.get("category") or "(无)")
        by_cat[cat][st] += 1
        if st == "filled":
            filled_ids.append(tid)
        elif st == "present_empty":
            empty_ids.append(tid)
        else:
            absent_ids.append(tid)
    out = {"field": field, "domain": len(last), "present_empty": state["present_empty"],
           "absent_key": state["absent_key"], "filled": state["filled"],
           "field_present_empty": state["present_empty"] if state["filled"] == 0 else 0,
           "always_empty": state["filled"] == 0 and state["present_empty"] > 0,
           "by_category": {k: dict(v) for k, v in sorted(by_cat.items())},
           "empty_ids": empty_ids[:30], "empty_ids_truncated": max(0, len(empty_ids) - 30),
           "filled_ids": filled_ids[:30]}
    return out


def via_rev_dist(last, field):
    """空处的**写入点分布**（TSK-DEL-0741 AC7）：via / rev 分开数，不许用日期多样性推断多点。

    对 `entry.by_session` 这类"同一事实的两个位置"，还要报"外层块压根没有"的第三态 ——
    否则「有 entry 但没写」与「没有 entry」会被读成同一件事（实测 26 vs 576）。
    """
    via, rev, outer_missing = collections.Counter(), collections.Counter(), 0
    outer = field.split(".")[0] if "." in field else None
    for tid, (_ln, row) in last.items():
        st, _v = getpath(row, field)
        if st == "filled":
            continue
        if outer:
            blk = row.get(outer)
            if not isinstance(blk, dict) or not blk:
                outer_missing += 1
                continue
            via[str(blk.get("via"))] += 1
            rev[str(blk.get("rev"))] += 1
        else:
            for h in (row.get("change_history") or []):
                if isinstance(h, dict) and h.get("field") == field:
                    via[str(h.get("by"))] += 1
    return {"via": dict(via), "rev": dict(rev), "outer_block_missing": outer_missing,
            "note": ("写入点由**写入端标识**判（via/rev），不是由日期/作者/id 前缀多样性推断"
                     if outer else "非点路径字段：写入点按 change_history.field 统计")}


def intent_hash_audit(last):
    """TSK-DEL-0741 AC8：`intent_hash` 两处可落（顶层 / agreements[]），顶层恒空会让消费方误判未签。"""
    both, top_only, ag_only, neither, mismatch = [], [], [], [], []
    for tid, (_ln, row) in last.items():
        top = str(row.get("intent_hash") or "")
        ags = [a for a in (row.get("agreements") or []) if isinstance(a, dict) and a.get("intent_hash")]
        agl = str(ags[-1].get("intent_hash") or "") if ags else ""
        if top and agl:
            (both if top == agl else mismatch).append(tid)
        elif top:
            top_only.append(tid)
        elif agl:
            ag_only.append(tid)
        else:
            neither.append(tid)
    return {"top_and_agreements_equal": len(both), "top_only": len(top_only),
            "agreements_only": len(ag_only), "neither": len(neither),
            "mismatch": len(mismatch), "mismatch_ids": mismatch[:30],
            "intent_hash_source": {"top": len(both) + len(top_only),
                                   "agreements": len(ag_only), "none": len(neither)},
            "code": ("E_INTENT_HASH_SOURCE_MISMATCH" if mismatch else None),
            "note": "读方必须打印 intent_hash_source，不得静默 none；两处不一致不许择一当真"}



def session_kind_audit(last):
    """TSK-DEL-0741 AC6：`entry.by_session=null` 与「漏写了」在数据上不可区分。

    要求写入端落 `by_session_kind ∈ {resolved, unresolved_at_register}`：
      · kind=unresolved_at_register ⇒ by_session 允许 null（建单那一刻 sid 尚不可得）
      · kind 缺失而 by_session 为 null ⇒ 判红 `E_SESSION_UNRESOLVED_NO_KIND`
    """
    resolved, unresolved, no_kind_null, other = [], [], [], []
    for tid, (_ln, row) in last.items():
        e = row.get("entry") if isinstance(row.get("entry"), dict) else {}
        kind = str(e.get("by_session_kind") or "")
        sid = str(e.get("by_session") or "").strip()
        if not e:
            continue
        if kind == "resolved":
            resolved.append(tid)
        elif kind == "unresolved_at_register":
            unresolved.append(tid)
        elif not sid:
            no_kind_null.append(tid)
        else:
            other.append(tid)
    return {"with_entry": len(resolved) + len(unresolved) + len(no_kind_null) + len(other),
            "by_session_kind_resolved": len(resolved),
            "by_session_kind_unresolved": len(unresolved),
            "null_without_kind": len(no_kind_null), "null_without_kind_ids": no_kind_null[:30],
            "code": ("E_SESSION_UNRESOLVED_NO_KIND" if no_kind_null else None),
            "rc": 3 if no_kind_null else 0,
            "note": "裸 null 不许同形：null 必须带 kind=unresolved_at_register；kind 缺失而 null ⇒ 判红"}


def backfill_evidence(last, field="executor_ag"):
    """TSK-DEL-0741 AC4：可回填的证据源与张数（**无据不回填**，证据不足者标 unrecoverable）。"""
    ag_role_field = {"executor_ag": "executor", "dispatcher_ag": "dispatcher"}
    role = ag_role_field.get(field.split(".")[-1])
    ev, unrecoverable = [], []
    for tid, (_ln, row) in last.items():
        if getpath(row, field)[0] == "filled":
            continue
        hit = None
        for ag in (row.get("agreements") or []):
            if isinstance(ag, dict) and role and ag.get("role") == role:
                who = str(ag.get("by") or "")
                if who and who not in ("executor", "dispatcher"):
                    hit = {"id": tid, "source": "agreements[role=%s].by" % role, "value": who,
                           "at": ag.get("at")}
        if hit:
            ev.append(hit)
        else:
            unrecoverable.append(tid)
    return {"field": field, "evidence_n": len(ev), "unrecoverable_n": len(unrecoverable),
            "evidence": ev[:30], "unrecoverable_ids": unrecoverable[:30],
            "note": "无据不回填：只有 agreements 里明确写了 role+by 的才算证据；其余标 unrecoverable，不得静默留空"}

def main():
    ap = argparse.ArgumentParser(description="字段存在但恒空 ⇒ field_present_empty（不许只回 0）")
    ap.add_argument("--field", default="executor_ag")
    ap.add_argument("--intent-hash", action="store_true")
    ap.add_argument("--session-kind", action="store_true", help="AC6：裸 null 与「漏写」必须可分")
    ap.add_argument("--backfill", action="store_true", help="AC4：可回填证据清单（无据不回填）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    last, _n = load_last()
    if not last:
        print(json.dumps({"domain": 0, "field_present_empty": 0, "rc": 4,
                          "note": "域为空 ⇒ 不可判（空检不等于全绿）"}, ensure_ascii=False))
        return 4

    if a.session_kind:
        d = session_kind_audit(last)
        d["domain"] = len(last)
        if a.json:
            print(json.dumps(d, ensure_ascii=False))
        else:
            print("entry.by_session_kind ｜有 entry 的卡 %d ｜resolved %d ｜unresolved_at_register %d ｜**裸 null 无 kind %d**"
                  % (d["with_entry"], d["by_session_kind_resolved"], d["by_session_kind_unresolved"],
                     d["null_without_kind"]))
            if d["code"]:
                print("  ❌ %s：%s" % (d["code"], ", ".join(d["null_without_kind_ids"])))
        return d["rc"]

    if a.backfill:
        d = backfill_evidence(last, a.field)
        d["domain"] = len(last)
        d["rc"] = 0 if d["evidence_n"] or not d["unrecoverable_n"] else 3
        if a.json:
            print(json.dumps(d, ensure_ascii=False))
        else:
            print("可回填证据（%s）｜域 %d ｜有据可回填 %d 张 ｜**无据标 unrecoverable %d 张**"
                  % (a.field, len(last), d["evidence_n"], d["unrecoverable_n"]))
            for e in d["evidence"][:5]:
                print("  ├ %s ← %s = %r" % (e["id"], e["source"], e["value"]))
            print("  %s" % d["note"])
        return d["rc"]

    if a.intent_hash:
        d = intent_hash_audit(last)
        d["domain"] = len(last)
        d["rc"] = 3 if d["mismatch"] else 0
        if a.json:
            print(json.dumps(d, ensure_ascii=False))
        else:
            print("intent_hash 两处落点（域 %d）：顶层与 agreements 相等 %d ｜ 仅顶层 %d ｜ **仅 agreements %d** ｜ 都没有 %d ｜ **不一致 %d**"
                  % (len(last), d["top_and_agreements_equal"], d["top_only"],
                     d["agreements_only"], d["neither"], d["mismatch"]))
            print("  intent_hash_source = %s（读方必须打印这一行，不得静默 none）"
                  % json.dumps(d["intent_hash_source"], ensure_ascii=False))
            if d["mismatch"]:
                print("  ❌ %s：%s" % (d["code"], ", ".join(d["mismatch_ids"])))
        return d["rc"]

    p = presence(last, a.field)
    p.update(via_rev_dist(last, a.field))
    p["rc"] = 3 if (p["always_empty"] or p["filled"] == 0) else 0
    if a.json:
        print(json.dumps(p, ensure_ascii=False))
    else:
        print("字段 %s ｜域 %d ｜有值 %d ｜**field_present_empty=%d** ｜键不存在 %d"
              % (a.field, p["domain"], p["filled"], p["present_empty"], p["absent_key"]))
        if p["always_empty"]:
            print("  ★ 该字段**存在且恒空**：%d 张全是空值 ⇒ 只回 0 会把『有字段但没写过』读成『没有对象』"
                  % p["present_empty"])
        print("  按 category：%s" % json.dumps(p["by_category"], ensure_ascii=False))
        print("  空处的写入点分布：via=%s rev=%s ｜外层块压根没有 %d（第三态，不许并进上面两格）"
              % (json.dumps(p["via"], ensure_ascii=False), json.dumps(p["rev"], ensure_ascii=False),
                 p["outer_block_missing"]))
        print("  %s" % p["note"])
    return p["rc"]


if __name__ == "__main__":
    sys.exit(main())
