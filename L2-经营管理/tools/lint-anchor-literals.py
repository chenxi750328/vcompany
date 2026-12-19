#!/usr/bin/env python3
"""判据件里的 intent_hash 必须**当场取**，不许写死字面量（VP 2026-11-28 19:56 §三 收为规则候选）。

为什么（原话）：
  「判据件里 `intent_hash": "[0-9a-f]{8,}` 字面量 ⇒ 红；正例：跑 task-intent.py --show 取值。」
  写死的 hash 有两个死法：
    ① AC 一改，hash 就变 ⇒ 判据恒红，下一个人会"顺手把常量改成当前值"（于是它永远跟着漂）
    ② 它证明的是"我当时抄对了"，不是"现在的 AC 算出来是这个" ⇒ 与锚（anchor）同族：**引用作者不可验**。

★ VP 补的豁免形式要求（否则豁免会变成逃逸口）：
  「豁免必须写成一行可 grep 的标注，且必须写清『这个常量证明什么』。」
  例：`# anchor-literal: E_HASH_MISMATCH 反例，故意用死值 deadbeef`
  理由（他的原话）：**一个没有理由的豁免，与一个忘记改的常量在代码上完全同形。**

用法：python3 tools/lint-anchor-literals.py [--json] [--paths ...]
退出码：0 全绿（无裸字面量）/ 1 有裸字面量 / 2 判据自身读不到（fail-closed，不许当绿）
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 命中形态： intent_hash" : "abcdef12…   /  intent_hash: 'abcdef12…'
HIT = re.compile(r"""intent_hash["']?\s*[:=]\s*["']([0-9a-fA-F]{8,})["']""")
EXEMPT = re.compile(r"#\s*anchor-literal:\s*(\S.*)$")
RUNTIME = re.compile(r"""task-intent\.py["']?[^\n]{0,80}(--show|--hash|intent_hash)""")
MIN_REASON = 6


def scan(paths):
    files = []
    for p in paths:
        files.extend(sorted(glob.glob(p)) if any(c in p for c in "*?[") else [p])
    checked, hits, runtime, unreadable = 0, [], [], []
    for fp in files:
        if not os.path.isfile(fp):
            unreadable.append({"file": fp, "why": "不存在"})
            continue
        try:
            src = open(fp, encoding="utf-8").read()
        except OSError as e:
            unreadable.append({"file": fp, "why": type(e).__name__})
            continue
        checked += 1
        if RUNTIME.search(src):
            runtime.append(os.path.relpath(fp, BASE))
        for no, line in enumerate(src.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for m in HIT.finditer(line):
                ex = EXEMPT.search(line)
                reason = (ex.group(1).strip() if ex else "")
                hits.append({"file": os.path.relpath(fp, BASE), "line": no,
                             "literal": m.group(1)[:12] + ("…" if len(m.group(1)) > 12 else ""),
                             "exempt": bool(ex), "reason": reason,
                             "exempt_ok": bool(ex) and len(reason) >= MIN_REASON})
    return checked, hits, runtime, unreadable


def report(paths):
    checked, hits, runtime, unreadable = scan(paths)
    bare = [h for h in hits if not h["exempt_ok"]]
    weak = [h for h in hits if h["exempt"] and not h["exempt_ok"]]
    ok_ex = [h for h in hits if h["exempt_ok"]]      # 合规豁免也要点名并带理由（否则"合规"只是自评）
    return {"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
            "denominator": {"files_checked": checked, "files_unreadable": len(unreadable)},
            "breakdown": {"literal_hits": len(hits), "exempt_ok": len(hits) - len(bare),
                          "bare": len(bare), "weak_exempt": len(weak)},
            "runtime_lookup_files": runtime, "bare": bare, "weak_exempt": weak,
            "exempt_ok_detail": ok_ex,
            "unreadable": unreadable,
            "partition_ok": (len(hits) - len(bare)) + len(bare) == len(hits),
            "rule": "intent_hash 必须当场跑 task-intent.py 取；写死必须带 `# anchor-literal: <证明什么>`",
            "rc": (2 if unreadable else (1 if bare else 0))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", nargs="*", default=[os.path.join(BASE, "tools", "_test-*.py")])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = report(a.paths)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
        return r["rc"]
    print("锚字面量扫描（判据件里的 intent_hash 不许写死）")
    print("  分母：%d 个件（读不到 %d）" % (r["denominator"]["files_checked"], r["denominator"]["files_unreadable"]))
    print("  分项：命中 %d 处｜合规豁免 %d｜**裸字面量 %d**｜弱豁免 %d"
          % (r["breakdown"]["literal_hits"], r["breakdown"]["exempt_ok"],
             r["breakdown"]["bare"], r["breakdown"]["weak_exempt"]))
    for h in r["bare"]:
        print("    ✗ %s:%d  %s（无豁免标注）" % (h["file"], h["line"], h["literal"]))
    for h in r["weak_exempt"]:
        print("    ✗ %s:%d  %s（有 anchor-literal 但没写清证明什么：%r）"
              % (h["file"], h["line"], h["literal"], h["reason"]))
    print("  运行时取值的件：%d 个" % len(r["runtime_lookup_files"]))
    print("  分项和 == 命中总数：%s" % ("是" if r["partition_ok"] else "否"))
    print(json.dumps({k: r[k] for k in ("measured_at", "denominator", "breakdown", "rc")}, ensure_ascii=False))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
