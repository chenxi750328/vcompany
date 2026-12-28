#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归覆盖率计量（PL 机制件）：**判据件有没有被回归集接住**。

为什么要有这件
------------
总裁：「CI 冒烟测试是指固定的验证测试集，不管改了啥都要回归测试的那一坨」「已经交付的 FT/用例都要加到回归测试里」。
但回归集是**手工维护的 cmd 字符串**（data/qa/regression-cases.json）⇒ 每新增一个判据件，
覆盖率就悄悄下降，没有任何东西会因此变红。2026-12-05 实测：判据件 `tools/_sr-*.py` **36 个，
只有 11 个**在回归集里（30.6%）。这不是"忘了加"，这是**没有计量** ⇒ 忘 25 次也没人知道。

口径
----
· 域 = `tools/_sr-*.py`（按 SR 单命名的判据件；口径件不算，纯工具不算）
· 一个判据件算"被接住"= 回归集某条 case 的 cmd 里出现它 **且** 那条 case 有 expect_rc
· 没接住的必须**数据化豁免**：`data/qa/regression-exemptions.json` 里
  {tool, reason, expires} —— reason 不许写"暂时"，expires 过期即视为未豁免（不许无限期挂着）
· 三态 rc：0 = 全部有归属（被接住或有效豁免）｜1 = 有判据件没归属，或豁免已过期｜2 = 域读不到/为空（**不是通过**）

自证：--selftest（三阶：接住／有效豁免／过期豁免必红）
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(ROOT, "data/qa/regression-cases.json")
EXEMPT = os.path.join(ROOT, "data/qa/regression-exemptions.json")
TOOLS = os.path.join(ROOT, "tools")
TZ = datetime.timezone(datetime.timedelta(hours=8))


def domain(tools_dir=None):
    pat = os.path.join(tools_dir or TOOLS, "_sr-*.py")
    return sorted(os.path.basename(p) for p in glob.glob(pat))


def covered(cases_path=None):
    """回归集里真正会跑到的工具名（要求该 case 有 expect_rc，否则只是被提到）。"""
    out = set()
    try:
        d = json.load(open(cases_path or CASES, encoding="utf-8"))
    except Exception:
        return out
    for c in (d.get("cases") or []):
        if c.get("expect_rc") is None:
            continue
        for m in re.findall(r"tools/([\w\-.]+\.py)", c.get("cmd") or ""):
            out.add(m)
    return out


def exemptions(path=None, now=None):
    now = now or datetime.datetime.now(TZ)
    try:
        raw = json.load(open(path or EXEMPT, encoding="utf-8"))
    except FileNotFoundError:
        return {}, []
    items = raw.get("items") if isinstance(raw, dict) else raw
    valid, expired = {}, []
    for it in (items or []):
        tool = it.get("tool")
        exp = it.get("expires")
        try:
            dt = datetime.datetime.strptime(exp, "%Y-%m-%d").replace(hour=23, minute=59, tzinfo=TZ)
        except Exception:
            expired.append({"tool": tool, "why": "expires 缺失/不可解析：%r（豁免必须带到期日）" % exp})
            continue
        if dt < now:
            expired.append({"tool": tool, "why": "豁免已于 %s 到期" % exp})
        else:
            valid[tool] = it
    return valid, expired


def analyze(tools_dir=None, cases_path=None, exempt_path=None, now=None):
    dom = domain(tools_dir)
    cov = covered(cases_path)
    val, exp = exemptions(exempt_path, now)
    hit = [t for t in dom if t in cov]
    exempted = [t for t in dom if t not in cov and t in val]
    uncovered = [t for t in dom if t not in cov and t not in val]
    return {"domain": len(dom), "covered": hit, "exempted": exempted,
            "uncovered": uncovered, "expired": exp,
            "rate": (len(hit) / len(dom)) if dom else None}


def report(a):
    st = analyze(a.tools, a.cases, a.exempt, now=None)
    print("=== 回归覆盖率（判据件 _sr-*.py 有没有被回归集接住）===")
    if st["domain"] == 0:
        print("  ⏭️ 不可判：域为空（%s 下没有 _sr-*.py）⇒ 不是通过" % (a.tools or TOOLS))
        return 2
    print("  域 = %d 个判据件｜被接住 %d｜数据化豁免 %d｜**没归属 %d**｜覆盖率 %.1f%%"
          % (st["domain"], len(st["covered"]), len(st["exempted"]), len(st["uncovered"]),
             100.0 * (st["rate"] or 0)))
    if st["covered"]:
        print("    ✅ 已接住：%s" % "、".join(st["covered"]))
    if st["exempted"]:
        print("    ⏳ 已豁免（有到期日，过期自动转红）：")
        for t in st["exempted"]:
            it = exemptions(a.exempt)[0][t]
            print("       · %-46s 到期 %s｜%s" % (t, it.get("expires"), (it.get("reason") or "")[:58]))
    if st["uncovered"]:
        print("    ❌ 没有归属（既不在回归集、也没有豁免）：")
        for t in st["uncovered"]:
            print("       · %s" % t)
    if st["expired"]:
        print("    ❌ 豁免失效（必须补回归或重新说明为什么还不能）：")
        for it in st["expired"]:
            print("       · %s：%s" % (it.get("tool"), it.get("why")))
    bad = len(st["uncovered"]) + len(st["expired"])
    print("  结论：%s ⇒ rc=%d" % (
        "全部有归属" if bad == 0 else "%d 个判据件没有有效归属" % bad, 0 if bad == 0 else 1))
    if a.json:
        print(json.dumps({k: st[k] for k in ("domain", "rate", "uncovered", "expired")},
                         ensure_ascii=False))
    return 0 if bad == 0 else 1


def selftest():
    import shutil
    import tempfile
    ok = fail = 0

    def chk(n, c, d=""):
        nonlocal ok, fail
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))
        if c:
            ok += 1
        else:
            fail += 1

    d = tempfile.mkdtemp(prefix="regcov-")
    try:
        for name in ("_sr-A.py", "_sr-B.py", "_sr-C.py"):
            open(os.path.join(d, name), "w").write("# x\n")
        cases = os.path.join(d, "cases.json")
        json.dump({"cases": [{"case_id": "X", "cmd": "python3 tools/_sr-A.py", "expect_rc": 0},
                             # 只在 cmd 里出现、但没 expect_rc ⇒ 不算接住（提到 ≠ 回归）
                             {"case_id": "Y", "cmd": "python3 tools/_sr-B.py"}]},
                  open(cases, "w"))
        ex = os.path.join(d, "ex.json")
        json.dump({"items": [{"tool": "_sr-B.py", "reason": "历史遗留", "expires": "2099-12-31"}]},
                  open(ex, "w"))
        st = analyze(d, cases, ex)
        chk("阶1 被 cmd 提到且有 expect_rc ⇒ 算接住；只有 cmd 没有 expect_rc ⇒ 不算", st["covered"] == ["_sr-A.py"],
            "covered=%s" % st["covered"])
        chk("阶2 有效豁免（带到期日）⇒ 计入豁免、不判红", st["exempted"] == ["_sr-B.py"] and st["uncovered"] == ["_sr-C.py"],
            "exempted=%s uncovered=%s" % (st["exempted"], st["uncovered"]))
        json.dump({"items": [{"tool": "_sr-B.py", "reason": "历史遗留", "expires": "2000-01-01"},
                             {"tool": "_sr-C.py", "reason": "x", "expires": "2026-12-31"}]},
                  open(ex, "w"))
        st2 = analyze(d, cases, ex)
        chk("阶3 负控：豁免过期 ⇒ 必须进 expired（含 C 因过期变成未豁免前仍是豁免）",
            any(x["tool"] == "_sr-B.py" for x in st2["expired"]), "expired=%s" % [x["tool"] for x in st2["expired"]])
        # rc 三态
        _a = argparse.Namespace(tools=d, cases=cases, exempt=ex, json=False)
        chk("阶4 有未豁免/过期 ⇒ rc=1", report(_a) == 1, "")
        # 阶5 全部接住：三个判据件都要有带 expect_rc 的 case（只接住一个不是"全部接住"——
        #   我第一版只给 C 写了 case，却断言 rc=0，红得对：判据没问题，是我的期望写错了）
        json.dump({"cases": [{"case_id": "ZA", "cmd": "python3 tools/_sr-A.py", "expect_rc": 0},
                             {"case_id": "ZB", "cmd": "python3 tools/_sr-B.py", "expect_rc": 0},
                             {"case_id": "ZC", "cmd": "python3 tools/_sr-C.py", "expect_rc": 1}]},
                  open(cases, "w"))
        json.dump({"items": []}, open(ex, "w"))
        chk("阶5 全部接住 ⇒ rc=0", report(_a) == 0, "")
        e = os.path.join(d, "empty")
        os.makedirs(e, exist_ok=True)
        _b = argparse.Namespace(tools=e, cases=cases, exempt=ex, json=False)
        chk("阶6 域为空 ⇒ rc=2（不是通过）", report(_b) == 2, "")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("\n自证：%d/%d 通过" % (ok, ok + fail))
    return 0 if fail == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--tools", default=None, help="判据件目录（默认 tools/；自证用）")
    ap.add_argument("--cases", default=None)
    ap.add_argument("--exempt", default=None)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    return report(a)


if __name__ == "__main__":
    sys.exit(main())
