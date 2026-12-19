#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：字段覆盖普查（「字段存在、结构合法、大面积为空 ⇒ 答不出话」这一族）。

三阶：
  ① 正常：三档（filled / present_empty / absent_key）各归各位，覆盖 = filled/域
  ② 负控：字段整个不存在 ⇒ coverage 0 且 **absent_key == 域**（不许被报成"填了但空"）
  ③ 变异：把 absent_key 折进 present_empty ⇒ ① 必红（三档合并的本体就是这条）
  ④ 生产：同口径下 doc 覆盖 <100%、顶层 intent_hash ==0 **而** agreements[].intent_hash ==100%
     ⇒ 这一族"看起来有、实际答不出话"是**可机检**的，不是叙述
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "field-coverage-census.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def run(reg, tool=TOOL):
    e = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([sys.executable, tool, "--json"], capture_output=True, text=True, env=e, timeout=600)
    try:
        return json.loads((r.stdout or "").strip() or "{}"), r.returncode
    except Exception:                                              # noqa: BLE001
        return {"_raw": (r.stdout or "")[-300:]}, r.returncode


def fixture(rows):
    td = tempfile.mkdtemp(prefix="fcc-")
    p = os.path.join(td, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def row(i, **kw):
    d = {"id": "TSK-T-%03d" % i}
    d.update(kw)
    return d


def pick(d, field):
    for r in d.get("rows") or []:
        if r["field"] == field:
            return r
    return {}


def main():
    print("[① 三档各归各位]")
    p1 = fixture([
        row(1, doc="tools/x.py#12"),
        row(2, doc=""),                      # present_empty
        row(3),                              # absent_key
        row(4, doc=None),                    # present_empty（None）
        row(5, doc="   "),                   # present_empty（空白）
    ])
    d1, rc1 = run(p1)
    r = pick(d1, "doc")
    ck("①-1 域=5、有值=1、值为空=3、键缺失=1（三档不许合并）",
       (r.get("domain_n"), r.get("filled_n"), r.get("present_empty_n"), r.get("absent_key_n")) == (5, 1, 3, 1), r)
    ck("①-2 覆盖 = filled/域 = 0.2（不是 filled/(filled+empty) —— 分母是**域**）",
       r.get("coverage") == 0.2, r.get("coverage"))
    ck("①-3 低于阈值 ⇒ rc=3（有 findings，不许 rc=0 混成达标）", rc1 == 3, rc1)

    print("\n[② 负控：字段整个不存在]")
    p2 = fixture([row(1), row(2)])
    d2, rc2 = run(p2)
    r2 = pick(d2, "ac_baseline")
    ck("②-1 absent_key == 域（2/2），present_empty == 0：**从来没写过** 与 **写了空值** 处置相反",
       (r2.get("absent_key_n"), r2.get("present_empty_n")) == (2, 0), r2)
    ck("②-2 coverage == 0.0 但仍给出域（0.0 与 null 不同：一个是没有，一个是不可判）",
       r2.get("coverage") == 0.0 and r2.get("domain_n") == 2, r2)

    print("\n[③ 变异：absent_key 折进 present_empty ⇒ ①-1 必红]")
    src = open(TOOL, encoding="utf-8").read()
    anc = '        if not isinstance(node, dict) or p not in node:\n            return "absent_key"'
    ck("③-0 变异锚点存在", anc in src, "锚点未命中")
    if anc in src:
        mp = os.path.join(BASE, "tools", "_mut_fcc.py")
        try:
            open(mp, "w", encoding="utf-8").write(
                src.replace(anc, '        if not isinstance(node, dict) or p not in node:\n            return "present_empty"  # MUTANT', 1))
            d3, _rc = run(p1, tool=mp)
            r3 = pick(d3, "doc")
            ck("③-1 三档被合并 ⇒ ①-1 必红（「键缺失」与「值为空」混成一格正是这条族的病根）",
               (r3.get("present_empty_n"), r3.get("absent_key_n")) != (3, 1), r3)
        finally:
            if os.path.exists(mp):
                os.unlink(mp)

    print("\n[④ 生产同口径：这一族是可机检的]")
    reg = os.environ.get("TASK_REGISTRY", os.path.join(BASE, "data", "task-registry.jsonl"))
    d4, rc4 = run(reg)
    top = pick(d4, "intent_hash")
    ags = pick(d4, "（派生）agreements[].intent_hash")
    doc = pick(d4, "doc")
    ck("④-1 顶层 intent_hash 覆盖 0.0（读顶层的人拿到的是空）", top.get("coverage") == 0.0, top.get("coverage"))
    ck("④-2 而 agreements[].intent_hash 覆盖 1.0（事实在，只是不在顶层）",
       ags.get("coverage") == 1.0, (ags.get("domain_n"), ags.get("filled_n"), ags.get("coverage")))
    ck("④-3 doc 覆盖在 (0,1) 之间，且三档都非空（既有空值也有缺键 —— 不能并用一个百分比说清）",
       isinstance(doc.get("coverage"), float) and 0.0 < doc["coverage"] < 1.0
       and doc.get("present_empty_n", 0) > 0 and doc.get("absent_key_n", 0) > 0, doc)
    ck("④-4 空台账 ⇒ rc=4（不可判，不许 rc=0）", run(fixture([]))[1] == 4, run(fixture([]))[1])

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/field-coverage-census.py", "measured_domain": P + F,
                      "target_domain": P + F, "pass": P, "fail": F,
                      "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
