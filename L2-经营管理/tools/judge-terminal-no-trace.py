#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge-terminal-no-trace.py —— 终态卡「无状态转移留痕」读侧判据（VP chat-20261201-081029 §四②）

为什么放读侧（VP 立，本件只实现它）：
  「①同一道 Python 函数」在 Python 层**不可强制** —— 实测 18 个文件直接 open(…,'a') 写台账，
   它们根本不 import 那个函数；三处主写入者还用 TASK_REGISTRY 环境变量可把台账指到别处。
  ⇒ 写入侧无法强制时，判据应当**前移到读取侧**，否则是在跟"所有未来的写入者"赛跑。

★★ 本件必须报**两个口径**，因为写入器把语义放在 action、把 field 留空：
   严格口径 field=="status"        —— 名字正确、语义从未被使用 ⇒ 恒为 0
   宽松口径 field|action 含 status  —— 实际留痕
  VP 实测：911 张终态卡，严格 0（0.0%）｜宽松 128（14.1%）⇒ 无留痕 783（85.9%）
  **只报一个口径 = 报了个不可比较的数**（按 field 查得"没留痕"，按 action 查得"留了痕"，两者都不报错）。

用法：
  python3 tools/judge-terminal-no-trace.py                 # 读默认台账
  python3 tools/judge-terminal-no-trace.py --selftest      # 一阶/二阶/三阶自证
退出码（rc = 责任归属，不是严重程度）：0 无红｜1 有红｜4 不可判（分母为 0）
"""
import argparse, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
TERMINAL = ("closed", "verified", "done", "withdrawn", "superseded", "executed", "ruled")


def load(path=None):
    by = {}
    with open(path or LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id"):
                by.setdefault(r["id"], []).append(r)
    return by


def judge(by):
    """★ 分母 = 末行 status ∈ TERMINAL 的卡（末行唯一；不是行、不是首行）。"""
    term = {i: rs[-1] for i, rs in by.items() if str(rs[-1].get("status")) in TERMINAL}
    d = len(term)
    out = {"denominator": d, "as_of_field": "status(末行)",
           "unit": "card", "family": "n/a",
           "strict": {"desc": "field=='status'", "with_trace": 0},
           "loose": {"desc": "field|action 含 'status'", "with_trace": 0}}
    if d == 0:
        return out, 4, ["分母为 0 ⇒ 不可判（不是绿）"]
    problems = []
    for i, rs in by.items():
        if i not in term:
            continue
        hist = [h for r in rs for h in (r.get("change_history") or [])]
        if any(str(h.get("field")) == "status" for h in hist):
            out["strict"]["with_trace"] += 1
        if any("status" in str(h.get("field") or "") or "status" in str(h.get("action") or "") for h in hist):
            out["loose"]["with_trace"] += 1
    s, lo = out["strict"]["with_trace"], out["loose"]["with_trace"]
    out["strict"]["without"] = d - s
    out["loose"]["without"] = d - lo
    # ★ 红判据：宽松口径下仍有卡无留痕（严格口径恒 0，不单独判红）
    if lo < d:
        problems.append("宽松口径仍有 %d/%d 张终态卡无 status 转移留痕（%.1f%%）" % (d - lo, d, 100.0 * (d - lo) / d))
        return out, 1, problems
    return out, 0, problems


def report(out, rc, problems):
    print("域：单位=%s｜as_of=末行 status｜字段域=%s｜族=%s" % (out["unit"], out["as_of_field"], out["family"]))
    print("分母（末行终态卡）= **%d**" % out["denominator"])
    print("  严格口径 %-22s 有留痕 **%d**（%.1f%%）｜无 %d" % (
        out["strict"]["desc"], out["strict"]["with_trace"],
        100.0 * out["strict"]["with_trace"] / max(1, out["denominator"]), out["strict"]["without"]))
    print("  宽松口径 %-22s 有留痕 **%d**（%.1f%%）｜无 **%d（%.1f%%）**" % (
        out["loose"]["desc"], out["loose"]["with_trace"],
        100.0 * out["loose"]["with_trace"] / max(1, out["denominator"]),
        out["loose"]["without"], 100.0 * out["loose"]["without"] / max(1, out["denominator"])))
    print("★ 两个口径都必须报：只报严格口径 ⇒ 恒 0（字段名对、语义从未使用）；只报宽松 ⇒ 看不出结构性缺陷")
    for p in problems:
        print("  ✗ " + p)
    print("rc=%d" % rc)


def selftest():
    ok = bad = 0
    def ck(name, cond, got=""):
        nonlocal ok, bad
        if cond: ok += 1; print("  ✅ " + name)
        else: bad += 1; print("  ❌ %s｜%s" % (name, got))
    # 一阶：坏 fixtures 必须红
    bad_fx = {"A": [{"id": "A", "status": "open"},
                    {"id": "A", "status": "closed"}]}          # 末行终态、无 history
    o, rc, _ = judge(bad_fx)
    ck("一阶 终态无留痕 ⇒ rc=1", rc == 1, "rc=%s" % rc)
    ck("一阶 分母=1 且印出", o["denominator"] == 1, o["denominator"])
    ck("一阶 严格口径=0", o["strict"]["with_trace"] == 0, o["strict"])
    # 二阶：正控必须绿
    good_fx = {"B": [{"id": "B", "status": "open"},
                     {"id": "B", "status": "closed",
                      "change_history": [{"action": "status_change", "from": "open", "to": "closed"}]}]}
    o2, rc2, _ = judge(good_fx)
    ck("二阶 宽松口径有留痕 ⇒ rc=0", rc2 == 0, "rc=%s" % rc2)
    # 二阶反例 B：field 留空、语义在 action ⇒ 宽松口径必须看得见（否则判据等于只认 field）
    ck("二阶反例 field=None + action=status_change 必须算留痕",
       o2["loose"]["with_trace"] == 1 and o2["strict"]["with_trace"] == 0, o2)
    # 三阶：分母为 0 ⇒ rc=4 不可判，不是绿
    o3, rc3, _ = judge({})
    ck("三阶 空台账 ⇒ rc=4 不可判（不是 rc=0 绿）", rc3 == 4, "rc=%s" % rc3)
    o4, rc4, _ = judge({"C": [{"id": "C", "status": "open"}]})
    ck("三阶 无终态卡 ⇒ rc=4 不可判", rc4 == 4, "rc=%s" % rc4)
    print("\n判据：✅ %d ❌ %d" % (ok, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    o, rc, p = judge(load())
    if a.json:
        print(json.dumps({"out": o, "rc": rc, "problems": p}, ensure_ascii=False, indent=1))
    else:
        report(o, rc, p)
    sys.exit(rc)
