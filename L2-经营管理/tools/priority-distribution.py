#!/usr/bin/env python3
"""priority 分布（只读）—— 「未分级」必须单列，并进分母。

VP 2026-11-28 19:36 裁定①（0672 同批）：
  ① 建单入口必须显式声明「空 = **未分级**」，不是「未填」；
  ② 报表把「未分级」**单列**，不许并进 P1/P2；
  ③ 空值计数必须进报表**分母**。
  ❌ 不推"建单必填"：88.8% 空（1216/1370），强推 ⇒ 建单失败率暴涨 ⇒ 有人往 payload 里塞 P2 让它过
     ⇒ **"为了过门禁而填"比空着更坏**（949：只加一个符号是迎合判据）。

★ 本件的关键区分（VP 894 三态 / 我 0672 三行报法同构）：
    `P0/P1/P2`  ｜  `未分级`（键在/值空）  ｜  `键不存在`（那次调用里根本没有这个键）
   三者修法不同：价值分级 / 补值 / 改入口。合成一个"空 1216"会派错人。
用法：python3 tools/priority-distribution.py [--json] [--registry <path>]
退出码：0 恒为只读读数（本件不是门禁，不拿 rc 判数据好坏）；2 = 台账读不到
"""
import datetime
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(BASE, "data", "task-registry.jsonl")
GRADES = ("P0", "P1", "P2")


def load_last(path):
    """同一卡取最后一行（台账 append-only，最后一行是真值）。"""
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if d.get("id"):
                last[d["id"]] = d
    return last


def classify(rows):
    """三态分类 —— 键不存在与键在值为空**必须分开**（修法不同：改入口 vs 补值）。"""
    buckets = {g: [] for g in GRADES}
    buckets["未分级"] = []          # 键在、值为空
    buckets["键不存在"] = []        # 那次调用里没有这个键
    buckets["其他值"] = []          # 非 P0/P1/P2 的非空值（不是"未分级"，是错值）
    for tid, r in rows.items():
        if "priority" not in r:
            buckets["键不存在"].append(tid)
            continue
        v = r.get("priority")
        if v is None or str(v).strip() == "":
            buckets["未分级"].append(tid)
        elif str(v).strip() in GRADES:
            buckets[str(v).strip()].append(tid)
        else:
            buckets["其他值"].append(tid)
    return buckets


def _other_words(rows, buckets):
    words = {}
    for tid in buckets["其他值"]:
        w = str((rows.get(tid) or {}).get("priority")).strip()
        words.setdefault(w, []).append(tid)
    return {k: sorted(v) for k, v in sorted(words.items())}


def report(rows):
    b = classify(rows)
    total = len(rows)
    graded = sum(len(b[g]) for g in GRADES)
    ungraded = len(b["未分级"])
    absent = len(b["键不存在"])
    other = len(b["其他值"])
    return {
        "measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        # ★ 分母：三个数加起来必须等于 total（读者能自己复算）
        "denominator": {"cards": total},
        "breakdown": {g: len(b[g]) for g in GRADES},
        "ungraded": ungraded,
        "key_absent": absent,
        "other_value": other,
        "graded": graded,
        "graded_ratio": round(graded / total, 4) if total else None,
        "partition_sum": graded + ungraded + absent + other,
        "partition_ok": (graded + ungraded + absent + other) == total,
        "priority_semantics": "空 = 未分级（不是未填）；键不存在 = 那次调用里没有这个键 ⇒ 修法不同",
        "note": "未分级/键不存在/其他值 三类**不许并进 P1/P2**，也不许合成一句『空 N 张』",
        "samples": {k: b[k][:5] for k in ("未分级", "键不存在", "其他值")},
        # ★ 错值必须按词聚合：只说"10 张错值"没人能改；说"P3×6 / 中×3 / high×1"才能派活
        "other_value_words": _other_words(rows, b),
    }


def selftest():
    """三阶自证：①三态分得开 ②分项和 == 分母 ③**变异：把『键不存在』并进『未分级』⇒ 必须红**。
    ★ 第三条最要紧：VP 裁定① 的原始表述就是"空 = 未分级"，而这个变异体**恰是那句话的实现** ——
      它会把 1226 张"没这个字段"的卡说成"没分级"，于是派活去补 1226 个值。"""
    ok = bad = 0

    def ck(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("  ✅ %s" % name)
        else:
            bad += 1
            print("  ❌ %s %s" % (name, str(detail)[:200]))

    fx = {"A": {"id": "A", "priority": "P1"},          # 已分级
          "B": {"id": "B"},                            # 键不存在
          "C": {"id": "C", "priority": None},          # 键在、值空
          "D": {"id": "D", "priority": "P3"},          # 错值
          "E": {"id": "E", "priority": ""}}            # 键在、值空串
    r = report(fx)
    ck("① 键不存在与键在值空必须分开（B 进 key_absent，C/E 进 ungraded）",
       r["key_absent"] == 1 and r["ungraded"] == 2, (r["key_absent"], r["ungraded"]))
    ck("② 错值单列并按词聚合（P3×1，不许算成未分级）",
       r["other_value"] == 1 and list(r["other_value_words"]) == ["P3"], r["other_value_words"])
    ck("③ 分项和 == 分母", r["partition_ok"] is True, (r["partition_sum"], r["denominator"]))
    ck("④ 已分级只数 P0/P1/P2", r["graded"] == 1, r["graded"])

    # 变异：把"键不存在"并进"未分级"（= VP 原话"空 = 未分级"的字面实现）
    def mutant_classify(rows):
        b = {g: [] for g in GRADES}
        b["未分级"], b["其他值"], b["键不存在"] = [], [], []
        for tid, x in rows.items():
            v = str(x.get("priority") or "").strip()
            if v in GRADES:
                b[v].append(tid)
            elif v:
                b["其他值"].append(tid)
            else:
                b["未分级"].append(tid)   # ← 键不存在也被算进来
        return b
    _orig = globals()["classify"]
    try:
        globals()["classify"] = mutant_classify
        rm = report(fx)
    finally:
        globals()["classify"] = _orig
    ck("⑤ 变异（键不存在并入未分级）⇒ key_absent 塌成 0、ungraded 变 3 ⇒ 断言①必红",
       rm["key_absent"] == 0 and rm["ungraded"] == 3, (rm["key_absent"], rm["ungraded"]))
    ck("⑥ 且该变异体仍『分项和 == 分母』——总数对得上不等于分对了（合并即消音）",
       rm["partition_ok"] is True, rm["partition_ok"])
    print("\n自证：✅%d ❌%d" % (ok, bad))
    return 0 if bad == 0 else 1


def main():
    ap = _UP()
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.exists(a.registry):
        print(json.dumps({"error": "E_NO_REGISTRY", "path": a.registry}, ensure_ascii=False))
        return 2
    r = report(load_last(a.registry))
    line = json.dumps(r, ensure_ascii=False)
    if a.json:
        print(line)
        return 0
    print("priority 分布（只读）｜台账 %s｜measured_at=%s" % (a.registry, r["measured_at"]))
    print("  分母：%d 张卡" % r["denominator"]["cards"])
    print("  已分级：P0=%d｜P1=%d｜P2=%d（合计 %d，占 %.1f%%）"
          % (r["breakdown"]["P0"], r["breakdown"]["P1"], r["breakdown"]["P2"],
             r["graded"], 100.0 * (r["graded_ratio"] or 0)))
    print("  **未分级**（键在、值空）：%d  ← 不是『未填』，是『没分级』；处置=补值" % r["ungraded"])
    print("  **键不存在**（那次调用里没这个键）：%d  ← 处置=改入口，不是去补 %d 个值" % (r["key_absent"], r["key_absent"]))
    print("  其他值（非 P0/P1/P2）：%d  ← 错值，不是未分级" % r["other_value"])
    for w, ids in (r["other_value_words"] or {}).items():
        print("      %-6s ×%d  %s" % (w, len(ids), ",".join(ids[:4])))
    print("  分项和 = %d + %d + %d + %d = %d %s 分母 %d"
          % (r["graded"], r["ungraded"], r["key_absent"], r["other_value"],
             r["partition_sum"], "==" if r["partition_ok"] else "!=", r["denominator"]["cards"]))
    print("  priority_semantics = %s" % r["priority_semantics"])
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
