#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0728 —— coverage 不得单独出现，且「被分母稀释」必须能被机械识别。

陈小九-VP 2026-11-29 05:06 §二/§三 的口径（我认，并做成本判据的判据）：
```
洞恒为 92，只要新写入正常：
  现在        1466/1558  = 94.09%
  +100000 行 99908/100000= 99.91%
⇒ 不是修好了，是被分母稀释了。而那时报表会说"归因覆盖率 99.9%"—— 92 个洞一个没补。
★ 比例会被分母稀释，绝对值不会。
```
本件自造环境（临时台账 + 临时历史文件），不读真台账、不碰 reports/ 下的真历史：
  三档输入各自判一次 —— **稀释 / 真补洞 / 洞变大**，再加首次无基线与变异。
判据若只跑真台账，它断的就是"今天的数"，明天会自己变（同族：0679 的 ⑦-2）。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
TOOL = os.path.join(BASE, "tools", "attribution-census.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def put_row(f, tid, attributed, missing, seq=0):
    """往台账追加**一行**某卡的快照（台账语义：同 id 后行覆盖前行）。"""
    ch = [{"action": "intent_changed", "by_session": "session-x%d" % i,
           "ts": "2026-11-29T00:00:00+08:00"} for i in range(attributed)]
    ch += [{"action": "intent_changed", "by": "task-amend.py",
            "ts": "2026-11-29T00:00:00+08:00"} for _ in range(missing)]
    f.write(json.dumps({"id": tid, "seq": seq, "change_history": ch}, ensure_ascii=False) + "\n")


def build(root, spec, dup=1):
    """spec: [(tid, attributed, missing)…]；dup=N ⇒ 每张卡写 N 行（模拟台账行复制）。"""
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    led = os.path.join(root, "data", "task-registry.jsonl")
    with open(led, "w", encoding="utf-8") as f:
        for seq in range(dup):
            for tid, a, m in spec:
                put_row(f, tid, a, m, seq)
    return led


def env_for(root, hist):
    return dict(os.environ, ATTRIBUTION_ROOT=root, ATTRIBUTION_HISTORY=hist)


def go(env, extra=()):
    r = subprocess.run([PY, TOOL, "--json"] + list(extra), capture_output=True, text=True,
                       env=env, timeout=180)
    try:
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:
        d = {}
    return r.returncode, d, (r.stdout or "") + (r.stderr or "")


def plain(env, extra=()):
    r = subprocess.run([PY, TOOL] + list(extra), capture_output=True, text=True,
                       env=env, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    tmp = tempfile.mkdtemp(prefix="attrdil-")

    # ---------- ① 首次无基线 ----------
    print("\n[① 首次运行：不许拿 0 当基线]")
    root1 = os.path.join(tmp, "r1"); hist1 = os.path.join(tmp, "h1.jsonl")
    build(root1, [("TSK-C1", 9, 1)])
    rc, d, out = go(env_for(root1, hist1))
    dl = (d.get("change_level") or {}).get("dilution") or {}
    ck("①-1 无历史 ⇒ tag=no_baseline（不是 no_change / 不是改善）",
       dl.get("tag") == "no_baseline", {"tag": dl.get("tag"), "out": out[:200]})
    ck("①-2 无基线时不许编出 fixed_old_holes/added_attributed 数字",
       dl.get("fixed_old_holes") is None and dl.get("added_attributed") is None, dl)

    # ---------- ② 稀释档 ----------
    print("\n[② 稀释档：洞数不变、新增归因变多 ⇒ diluted_not_fixed]")
    root2 = os.path.join(tmp, "r2"); hist2 = os.path.join(tmp, "h2.jsonl")
    build(root2, [("TSK-C1", 9, 1)])                       # 10 条，缺 1
    go(env_for(root2, hist2))
    build(root2, [("TSK-C1", 9, 1)] + [("TSK-CN%d" % i, 1, 0) for i in range(19)])   # 29 条，缺仍 1
    rc, d, out = go(env_for(root2, hist2))
    dl = (d.get("change_level") or {}).get("dilution") or {}
    cl = d.get("change_level") or {}
    ck("②-1 打标 diluted_not_fixed（比例涨了，但洞一个没补）",
       dl.get("tag") == "diluted_not_fixed", {"tag": dl.get("tag"), "prev": dl.get("prev_missing")})
    ck("②-2 同时给出两量：added_attributed=19、fixed_old_holes=0",
       dl.get("added_attributed") == 19 and dl.get("fixed_old_holes") == 0, dl)
    ck("②-3 覆盖率确实升了（否则这条断言空转）", (cl.get("coverage") or 0) > 0.90, cl.get("coverage"))

    # ---------- ③ 真补洞档 ----------
    print("\n[③ 真补洞：同一张卡被修好（缺 1 → 0）⇒ fixed_old_holes]")
    build(root2, [("TSK-C1", 10, 0)] + [("TSK-CN%d" % i, 1, 0) for i in range(19)])  # 缺 0
    rc, d, out = go(env_for(root2, hist2))
    dl = (d.get("change_level") or {}).get("dilution") or {}
    ck("③-1 打标 fixed_old_holes 且 fixed_old_holes=1",
       dl.get("tag") == "fixed_old_holes" and dl.get("fixed_old_holes") == 1, dl)

    # ---------- ④ 洞变大档 ----------
    print("\n[④ 洞变大：又漏了 2 条 ⇒ holes_increased（既不是改善也不是稀释）]")
    build(root2, [("TSK-C1", 10, 2)] + [("TSK-CN%d" % i, 1, 0) for i in range(19)])
    rc, d, out = go(env_for(root2, hist2))
    dl = (d.get("change_level") or {}).get("dilution") or {}
    ck("④-1 打标 holes_increased", dl.get("tag") == "holes_increased",
       {"tag": dl.get("tag"), "prev": dl.get("prev_missing")})

    # ---------- ④b 行复制必须去重 ----------
    print("\n[④b 同一张卡写 5 行 ⇒ 卡级计数不变（行级只用于对账）]")
    root4 = os.path.join(tmp, "r4"); hist4 = os.path.join(tmp, "h4.jsonl")
    build(root4, [("TSK-C1", 9, 1)], dup=5)
    rc, d, out = go(env_for(root4, hist4))
    cl = d.get("change_level") or {}
    rw = d.get("change_level_rowwise") or {}
    dup = d.get("duplication") or {}
    ck("④b-1 卡级仍 10 条/缺 1（不因写 5 行变成 50 条/缺 5）",
       cl.get("total") == 10 and cl.get("missing") == 1, cl)
    ck("④b-2 行级对账数 = 50 条/缺 5，且 duplication.factor=5",
       rw.get("total") == 50 and rw.get("missing") == 5 and dup.get("factor") == 5.0,
       {"rw": rw, "dup": dup})

    # ---------- ④c 口径变更必须判不可比 ----------
    print("\n[④c 历史里是旧口径 basis=row ⇒ basis_changed，不许记改善]")
    import json as _j
    hist5 = os.path.join(tmp, "h5.jsonl")
    open(hist5, "w", encoding="utf-8").write(_j.dumps(
        {"ts": "2026-11-29T00:00:00+08:00", "total": 100, "attributed": 90,
         "missing": 10, "coverage": 0.9, "basis": "row", "tag": "no_baseline"},
        ensure_ascii=False) + "\n")
    root5 = os.path.join(tmp, "r5")
    build(root5, [("TSK-C1", 9, 1)])
    rc, d, out = go(env_for(root5, hist5))
    dl = (d.get("change_level") or {}).get("dilution") or {}
    ck("④c-1 tag=basis_changed 且不给任何增减数字",
       dl.get("tag") == "basis_changed" and dl.get("fixed_old_holes") is None
       and dl.get("added_attributed") is None, dl)

    # ---------- ⑤ 比例不许单独出现 ----------
    print("\n[⑤ 纯文本输出：出现百分比的同一行必须带绝对缺口]")
    root6 = os.path.join(tmp, "r6"); hist6 = os.path.join(tmp, "h6.jsonl")
    build(root6, [("TSK-C1", 19, 1)])
    rc, txt = plain(env_for(root6, hist6))
    pct_lines = [ln for ln in txt.splitlines() if "%" in ln]
    ck("⑤-1 有百分比行（否则本断言空转）", len(pct_lines) >= 1, txt[:200])
    ck("⑤-2 每个含百分比的行都同时含缺失绝对值（'缺' + 数字）",
       all(("缺" in ln) for ln in pct_lines), pct_lines)

    # ---------- ⑥ 变异：去掉稀释打标 ----------
    print("\n[⑥ 变异：把「洞没补但比例涨」判成 no_change ⇒ ②-1 必须翻红]")
    src = open(TOOL, encoding="utf-8").read()
    old = '''    elif added > 0 and (cc or 0) > (pc or 0):
        tag = "diluted_not_fixed"      # 洞没补，比例却涨了：分母把它稀释了'''
    assert old in src, "变异锚点不在（判据要修，不是跳过）"
    mut = src.replace(old, '''    elif added > 0 and (cc or 0) > (pc or 0):
        tag = "no_change"              # 变异：不再区分稀释''', 1)
    mp = os.path.join(BASE, "tools", "_mut_attrdil_0728.py")
    global TOOL_BAK
    try:
        open(mp, "w", encoding="utf-8").write(mut)
        root7 = os.path.join(tmp, "r7"); hist7 = os.path.join(tmp, "h7.jsonl")
        build(root7, [("TSK-C1", 9, 1)])
        go(env_for(root7, hist7))
        build(root7, [("TSK-C1", 9, 1)] + [("TSK-CN%d" % i, 1, 0) for i in range(19)])
        r = subprocess.run([PY, mp, "--json"], capture_output=True, text=True,
                           env=env_for(root7, hist7), timeout=180)
        dm = json.loads(r.stdout[r.stdout.find("{"):]) if "{" in r.stdout else {}
        dlm = (dm.get("change_level") or {}).get("dilution") or {}
        ck("⑥-1 变异体上不再是 diluted_not_fixed ⇒ ②-1 的绿由这段代码产生",
           dlm.get("tag") != "diluted_not_fixed", dlm.get("tag"))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    # ---------- ⑦ 快照确实是 append（不重写） ----------
    print("\n[⑦ 快照只 append：跑两次 ⇒ 历史两行，且第一行还在]")
    root8 = os.path.join(tmp, "r8"); hist8 = os.path.join(tmp, "h8.jsonl")
    build(root8, [("TSK-C1", 9, 1)])
    go(env_for(root8, hist8))
    first = open(hist8, encoding="utf-8").read() if os.path.exists(hist8) else ""
    go(env_for(root8, hist8))
    second = open(hist8, encoding="utf-8").read() if os.path.exists(hist8) else ""
    ck("⑦-1 两次运行后历史是 2 行且首行内容未被改写",
       len(second.splitlines()) == 2 and second.startswith(first.splitlines()[0] if first else "~"),
       {"lines": len(second.splitlines())})

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/attribution-census.py@dilution",
                      "by": {"tool": os.path.basename(__file__)},
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
