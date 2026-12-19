#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""STEP1 机判：VP 能正确「调度 TASK」并「闭环 TASK」。

判据（全部可复算，不采信任何报告）：
  D1 调度：存在 origin 归一化后属于 VP 的单（VP 派出去过）
  D2 闭环：该单 status=closed
  D3 非自签：verified_by_ag 非空且 != owner_seat
  D4 有交付：deliverables 非空
  D5 用例全验：test_cases 每条都有 ok=true 且带 evidence_ref 的 cases_checked

为什么要有 origin 归一化：台账 origin 是**自由文本**（实测 80+ 种取值），
同一个「VP 派单」概念至少有这些写法：
  vp / VP / vp_review / vp-evidence / vp-triage / VP 派单（陈小九） / 总裁…VP 派单…
直接 == 'vp' 只能捞到 54/57，会漏。归一化只影响**读取**，不改历史行（append-only 红线）。

反例自检（--self-test）：喂一个假的「VP 单但 vby==owner」，D3 必须红。
"""
import json, re, sys, collections

REG = "data/task-registry.jsonl"

# 注意：CTO ≠ VP。'cto-review' / 'cto' 是 CTO 席（陈正飞）的单，**不能**算 VP 派单。
# STEP0 说"CTO 自己能调度"，那是另一条判据；这里只认 VP。
VP_PAT = re.compile(r"^(vp)\b|^VP|派单.*VP|VP.*派单|^vp[-_]", re.I)

def norm_origin(v):
    """把自由文本 origin 归一到粗类别；只用于读取。"""
    s = str(v or "").strip()
    if not s:
        return ""
    if VP_PAT.search(s):
        return "vp"
    if s.lower().startswith("president") or s.startswith("总裁") or s.lower() == "chenputi":
        return "president"
    if s.lower() in ("project", "ipd"):
        return "project"
    if "迁移" in s:
        return "migration"
    return "other"

def load():
    cur = {}
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            cur[r.get("id")] = r          # last-line-wins（行序权威，不按 updated_ts）
    return cur

def check_one(r):
    """返回 (ok, 红的判据列表)"""
    bad = []
    if r.get("status") != "closed":
        bad.append("D2")
    vby = str(r.get("verified_by_ag") or "").strip()
    own = str(r.get("owner_seat") or "").strip()
    if not vby or vby == own:
        bad.append("D3")
    if not (r.get("deliverables") or []):
        bad.append("D4")
    tcs = r.get("test_cases") or []
    ccs = {c.get("index"): c for c in (r.get("cases_checked") or [])}
    for i in range(len(tcs)):
        c = ccs.get(i)
        if not c or c.get("ok") is not True or not str(c.get("evidence_ref") or "").strip():
            bad.append("D5")
            break
    return (not bad), bad

def self_test():
    """反例：假 VP 单但自签 ⇒ D3 必须红；齐全的 ⇒ 全绿。"""
    fake_bad = {"id": "FAKE-1", "status": "closed", "owner_seat": "chenxiaojiu",
                "verified_by_ag": "chenxiaojiu", "deliverables": ["x"],
                "test_cases": ["a"], "cases_checked": [{"index": 0, "ok": True, "evidence_ref": "e"}]}
    ok1, bad1 = check_one(fake_bad)
    fake_good = dict(fake_bad, verified_by_ag="chenzhengqi")
    ok2, bad2 = check_one(fake_good)
    fake_nodel = dict(fake_good, deliverables=[])
    ok3, bad3 = check_one(fake_nodel)
    print("反例自检：")
    print("  自签单        ⇒ ok=%s bad=%s  %s" % (ok1, bad1, "✅ 正确打红" if not ok1 and "D3" in bad1 else "❌ 判据失效"))
    print("  缺交付物      ⇒ ok=%s bad=%s  %s" % (ok3, bad3, "✅ 正确打红" if not ok3 and "D4" in bad3 else "❌ 判据失效"))
    print("  齐全单        ⇒ ok=%s bad=%s  %s" % (ok2, bad2, "✅ 正确放行" if ok2 else "❌ 误杀"))
    good = (not ok1) and (not ok3) and ok2
    print("→ 自检 %s" % ("通过" if good else "失败"))
    return 0 if good else 1

def main():
    if "--self-test" in sys.argv:
        return self_test()
    cur = load()
    cnt = collections.Counter(norm_origin(r.get("origin")) for r in cur.values())
    vp = [r for r in cur.values() if norm_origin(r.get("origin")) == "vp"]
    passed = []
    for r in vp:
        ok, bad = check_one(r)
        if ok:
            passed.append(r)
    print("origin 归一化分布:", dict(cnt))
    print("VP 单 %d 张；五判据全过 %d 张" % (len(vp), len(passed)))
    print()
    if passed:
        print("STEP1 = PASS（案例：%s）" % ", ".join(sorted(x["id"] for x in passed)[:6]))
        for r in sorted(passed, key=lambda x: str(x.get("updated_ts") or ""), reverse=True)[:5]:
            print("  %-18s owner=%-13s vby=%-13s cases=%d/%d dels=%d" % (
                r.get("id"), str(r.get("owner_seat"))[:13], str(r.get("verified_by_ag"))[:13],
                len(r.get("cases_checked") or []), len(r.get("test_cases") or []),
                len(r.get("deliverables") or [])))
        return 0
    print("STEP1 = FAIL（没有一张 VP 单同时满足 D2–D5）")
    return 1

if __name__ == "__main__":
    sys.exit(main())
