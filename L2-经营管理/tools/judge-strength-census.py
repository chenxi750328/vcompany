#!/usr/bin/env python3
"""判据件强度分级普查（陈方弦 2026-11-29T15:38 §9.362 判据 ④）

## 为什么
```
④ **判据必须自标强度等级**（行为 / 结构 / 形状）；弱判据**不许被引用为强判据**。
   起因是我自己把一条只跑 sweep 形状的判据标成"形状判据、不许当行为判据引用"——他把它抬成通则。
```
三级的区别（决定它能被谁引用）：
```
行为 behavior：真跑被测件、真读它的输出/副作用 ⇒ 结论可当"它现在确实这样"引用
结构 structure：读代码/静态扫描/构造成本高但未实跑 ⇒ 只能当"实现里有/没有 X"引用
形状 shape：只断言输出字段形状或命令能跑通 ⇒ **不许**当"功能正常"引用
```
## 「0 怎么知道是 0」（arch §9.362 铁句的正向用法）
光报"没标强度的有 N 个"是没用的 —— 必须同时给分母与读取状态：
本件输出 `denom_n`（扫到几个文件）、`declared_n`、`undeclared_n`、`source_read`（读失败的文件数）。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STRENGTH_RE = re.compile(r"STRENGTH\s*=\s*[\"']?(behavior|structure|shape)", re.I)
LOOSE_RE = re.compile(r"强度[:：]\s*(行为|结构|形状)|judge_strength", re.I)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--path", default=HERE)
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.path, "_test-*.py")))
    # ★★ 2026-11-29T17:56（陈方弦 §9.377 判据 5/6）：**分母必须带域**。
    #   他实测全仓 225 个 _test-*.py，本件只扫 tools/ 下 220 个 ⇒ 差 5 个**连"未标"都没被数到**，
    #   而其中 4 个在 scripts/checklist/ —— **门禁判据所在的地方，最不该漏**。
    #   "220 个判据件"读起来像全覆盖；写成 scope + out_of_scope 就不会。
    _root = os.path.dirname(HERE)
    out_of_scope = []
    for _dir in ("scripts", "data", "reports"):
        for f in glob.glob(os.path.join(_root, _dir, "**", "_test-*.py"), recursive=True):
            if "/.worktrees/" in f or "/node_modules/" in f:
                continue
            out_of_scope.append(os.path.relpath(f, _root))
    read_fail, declared, undeclared = [], [], []
    for f in files:
        try:
            body = open(f, encoding="utf-8", errors="ignore").read()
        except OSError:
            read_fail.append(os.path.basename(f))
            continue        # 读失败 ≠ 未声明：两件事必须分开计数，否则"我读不到"会被读成"它没写"
        m = STRENGTH_RE.search(body) or LOOSE_RE.search(body)
        (declared if m else undeclared).append(
            {"file": os.path.basename(f), "strength": (m.group(1).lower() if m and m.re.groups else "named")}
            if m else {"file": os.path.basename(f)})

    out = {"scope": os.path.relpath(a.path, _root) + "/", "denom_n": len(files),
           "out_of_scope_n": len(out_of_scope), "out_of_scope": sorted(out_of_scope),
           "declared_n": len(declared), "undeclared_n": len(undeclared),
           "read_fail_n": len(read_fail), "source_read": ("ok" if not read_fail else "partial"),
           "read_failed": read_fail[:10], "undeclared_sample": [x["file"] for x in undeclared[:15]],
           "declared": declared}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("判据件 %d 个（denom_n）｜已标强度 %d｜未标 %d｜读失败 %d（source_read=%s）"
              % (out["denom_n"], out["declared_n"], out["undeclared_n"], out["read_fail_n"], out["source_read"]))
        # ★ 分母的域：没有这一行，"220 个"会被读成"全仓 220 个"
        print("scope=%s｜denom_n=%d｜out_of_scope_n=%d（未扫，不算未标也不算已标）%s"
              % (out["scope"], out["denom_n"], out["out_of_scope_n"],
                 ("｜" + "、".join(out["out_of_scope"][:6]) if out["out_of_scope"] else "")))
        print("未标样例：", "、".join(out["undeclared_sample"][:8]))
        print("★ 未标 ≠ 弱：未标只说明它没告诉你能不能引用；引用前必须自己判。")
    # 有未标 ⇒ 3（FINDINGS）；全标 ⇒ 0；有读失败但全标 ⇒ 5（分母不可信）
    if read_fail and not undeclared:
        return 5
    return 3 if undeclared else 0


if __name__ == "__main__":
    sys.exit(main())
