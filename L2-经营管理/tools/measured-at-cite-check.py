#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""引用 artifact 内的数时，`measured_at` 必须**从该 artifact 里取**，不许从记忆里写。

★ 起因（陈方弦 2026-11-29T04:04 §三，他抓到我一次引用方式错）：
  我在信里写 `measured_at = 2026-11-29T02:34:35+08:00`，
  而 artifact `reports/evidence/TSK-DEL-0572/a1-batch-20261129T023337.json` 里写的是 `02:32:15` —— 差 2 分 20 秒。
  227 在两个时刻都成立（267−40 与 395−168），但**我引用的是"我记得我什么时候量的"**。
  ⇒ 判据：两者不等时以 artifact 为准，并说明为何记忆里的时刻不同。

用法：
  python3 tools/measured-at-cite-check.py --letter <信> --artifact <artifact.json> [--artifact …]
  python3 tools/measured-at-cite-check.py --selftest
退出码：0 一致｜3 不一致或缺引用（判据红）｜64 用法错
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

TS = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?)")


def _norm(ts: str) -> str:
    """只比到秒：artifact 可能带小数秒，人写的一般不带 —— 精度差异不是"时刻不同"。"""
    m = TS.search(ts or "")
    if not m:
        return ""
    return m.group(1)[:19]


def artifact_measured_at(path: str):
    """从 artifact 里取 measured_at（顶层；也在常见嵌套里找一层），返回 (值, 位置)。"""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if isinstance(d, dict):
        if d.get("measured_at"):
            return str(d["measured_at"]), "top.measured_at"
        for k, v in d.items():
            if isinstance(v, dict) and v.get("measured_at"):
                return str(v["measured_at"]), "%s.measured_at" % k
    return None, None


def cited(path: str):
    txt = open(path, encoding="utf-8", errors="ignore").read()
    return [(i, m.group(1)) for i, ln in enumerate(txt.split("\n"), 1)
            for m in [re.search(r"measured_at\s*=\s*" + TS.pattern, ln)] if m]


def check(letter: str, artifacts):
    rows, arts = cited(letter), []
    for p in artifacts:
        v, where = artifact_measured_at(p)
        arts.append({"path": p, "measured_at": v, "where": where})
    have = [a for a in arts if a["measured_at"]]
    vals = {_norm(a["measured_at"]) for a in have}
    cited_n = {_norm(t) for _i, t in rows}
    out = {"rc": 0, "letter": letter, "artifacts": arts,
           "cited_lines": [{"line": i, "ts": t} for i, t in rows],
           "cited_distinct": sorted(cited_n), "artifact_distinct": sorted(vals)}
    if not rows:
        out.update(rc=3, verdict="E_MEASURED_AT_ABSENT",
                   why="信里引用了 artifact 的数却没有写 measured_at ⇒ 读者只能把它当成『现在的数』")
    elif not cited_n <= vals:
        out.update(rc=3, verdict="E_MEASURED_AT_MISMATCH",
                   why="信里的 measured_at 不在任何 artifact 里 ⇒ 那是『我记得的时刻』，不是被引用的时刻；"
                       "以 artifact 为准，并说明差异来源",
                   missing=sorted(cited_n - vals))
    else:
        out.update(verdict="OK", why="信里的每个 measured_at 都能在 artifact 里找到")
    out["stamp"] = _judge_stamp(__file__).strip("｜")
    return out


def selftest():
    import tempfile
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s｜%s" % (name, detail))

    d = tempfile.mkdtemp(prefix="matc-")
    art = os.path.join(d, "art.json")
    json.dump({"batch": 40, "measured_at": "2026-11-29T02:32:15+08:00"}, open(art, "w"))
    good = os.path.join(d, "good.md")
    open(good, "w", encoding="utf-8").write("227 未改｜measured_at=2026-11-29T02:32:15+08:00\n")
    badf = os.path.join(d, "bad.md")
    open(badf, "w", encoding="utf-8").write("227 未改｜measured_at=2026-11-29T02:34:35+08:00\n")
    none = os.path.join(d, "none.md")
    open(none, "w", encoding="utf-8").write("227 未改（没写时刻）\n")
    r1, r2, r3 = check(good, [art]), check(badf, [art]), check(none, [art])
    chk("① 一致 ⇒ rc=0", r1["rc"] == 0 and r1["verdict"] == "OK", r1["verdict"])
    chk("② 反事实（真实事故）：信里 02:34:35 vs artifact 02:32:15 ⇒ rc=3 E_MEASURED_AT_MISMATCH",
        r2["rc"] == 3 and r2["verdict"] == "E_MEASURED_AT_MISMATCH", r2["verdict"])
    chk("③ 反事实：引用了数却没写 measured_at ⇒ rc=3 E_MEASURED_AT_ABSENT",
        r3["rc"] == 3 and r3["verdict"] == "E_MEASURED_AT_ABSENT", r3["verdict"])
    chk("④ 精度差异不算不一致（artifact 带小数秒、信里只到秒 ⇒ 仍 OK）",
        _norm("2026-11-29T02:32:15.417283+08:00") == _norm("2026-11-29T02:32:15+08:00"),
        _norm("2026-11-29T02:32:15.417283+08:00"))
    print("##MEASUREDAT_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--letter")
    ap.add_argument("--artifact", action="append", default=[])
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.letter or not a.artifact:
        print("用法：--letter <信> --artifact <artifact.json>（可重复）或 --selftest", file=sys.stderr)
        return 64
    r = check(a.letter, a.artifact)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
