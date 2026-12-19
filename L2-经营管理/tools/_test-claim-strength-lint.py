#!/usr/bin/env python3
"""_test-claim-strength-lint.py —— `tools/claim-strength-lint.py` 的召回/负控夹具（陈方思 2026-12-08）

为什么要这份夹具：
    那只 lint 的四阶自证证的是「能咬到设计时想到的形状」，
    但**能咬住 ≠ 咬得住**。我拿 13 句真实形状的句子喂它，打红 2 句、漏 7 句 ⇒ 召回 2/9。
    这份夹具把漏掉的形状写成断言：将来补词表/收紧证据规则后，它们会一条条转绿。

用法：
    python3 tools/_test-claim-strength-lint.py [--strict] [-v]
    python3 tools/_test-claim-strength-lint.py --lint /tmp/mutant.py --strict   # 变异体试判据

分类：
    judge   回归断言（必须绿；红了就是判据退化）
    gap     已知缺口（现在是红的；修 lint 后自动转绿；--strict 才计入 rc）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINT = os.path.join(ROOT, "tools", "claim-strength-lint.py")
_LINT = [LINT]
results: list[tuple[str, str, bool, str]] = []


def case(cat: str, name: str, ok: bool, detail: str = "") -> None:
    results.append((cat, name, bool(ok), detail))


def run_on(text: str) -> dict | str:
    d = tempfile.mkdtemp(prefix="csl_", dir="/tmp")
    fp = os.path.join(d, "case.md")
    with open(fp, "w", encoding="utf-8") as f:
        f.write(text)
    p = subprocess.run([sys.executable, _LINT[0], "--json", fp],
                       capture_output=True, text=True, cwd=ROOT)
    try:
        return json.loads(p.stdout)
    except Exception:
        return (p.stdout + p.stderr)[:300]


def flagged(text: str) -> list[str]:
    r = run_on(text)
    if not isinstance(r, dict):
        return []
    return [(x.get("text") or x.get("s") or x.get("sentence") or "") for x in (r.get("flagged") or [])]


# ---- 漏掉的 7 种形状（来自 2026-12-07 复算/今晚回执里真实出现过的句子）
RECALL = [
    ("不输", "SNN 不输 ANN。"),
    ("不靠谱", "两个版本都不靠谱。"),
    ("没问题 + 3/3（存在性证据冒充比率证据）", "SDK 本体没问题，直调 3/3 finished。"),
    ("从未", "这条流程从未失败过。"),
    ("一样（无否定词但就是无差别命题）", "两个版本一样。"),
    ("不存在", "该方案不存在风险。"),
    ("均未", "这些错误均未复现。"),
]

# ---- 假绿：证据规则太宽（\d+% 或"样本"两个字就免检）
FALSE_GREEN = [
    ("百分比冒充分母", "全部通过，100% 稳定。"),
    ("提到'样本'两字就免检", "测不出来，需要更多样本。"),
]

# ---- 负控：真的带了可复算量，不许报
NEG_CONTROL = [
    ("带 n=/p=/CI 的无差别结论", "两个版本没有差别（n=6/6 组；Fisher p=1.0；95%CI 33%~17%）。"),
    ("带分母的否定结论", "12 次采样中 TCP 成功 5 次，失败 7 次，故不判为'慢'。"),
]

# ---- 豁免（行内标记有效；实测块式标记不生效，见 BLOCK_EXEMPT）
EXEMPT = "引用原文：版本不是决定因素。<!-- claim-lint: off -->\n"
BLOCK_EXEMPT = "<!-- claim-lint: off -->\n引用原文：版本不是决定因素。\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--lint", default=LINT)
    a = ap.parse_args()
    _LINT[0] = a.lint

    # 一阶：负控 —— 真带证据的句子不许被报（否则夹具会把"对的"也改坏）
    for name, s in NEG_CONTROL:
        case("judge", "负控·不被误报：%s" % name, not flagged(s), "flagged=%s" % flagged(s))

    # 二阶：豁免行生效
    case("judge", "豁免·claim-lint: off 行跳过", not flagged(EXEMPT), "flagged=%s" % flagged(EXEMPT))

    # 表格/代码行豁免的反例（陈方思 2026-12-08）：比较结论写在表格里也不能免检。
    case("judge", "表格行含「无差异」不得豁免",
         bool(flagged("| 模型A | 模型B | 无差异 |")),
         "flagged=%s" % flagged("| 模型A | 模型B | 无差异 |"))
    case("judge", "规则行（== / ⇒，无比较结论）仍豁免",
         not flagged("绿次数 == 跑次数 且 跑次数 ≥ 20 ⇒ 进清单。"),
         "flagged=%s" % flagged("绿次数 == 跑次数 且 跑次数 ≥ 20 ⇒ 进清单。"))

    # 跳过规则的召回（陈方思 2026-12-09）：同一句否定结论，散文里红，表格行里就不许绿。
    for s in ("性能没有差别", "SDK 没问题", "该方案不存在风险", "这些错误均未复现"):
        row = "| 结论 | %s |" % s
        case("judge", "表格行召回·与散文同判：%s" % s,
             bool(flagged(s + "。")) == bool(flagged(row)),
             "prose=%s row=%s" % (flagged(s + "。"), flagged(row)))
    case("judge", "⇒ 开头的无差别结论仍红",
         bool(flagged("⇒ 结论：性能没有差别。")),
         "flagged=%s" % flagged("⇒ 结论：性能没有差别。"))

    # 二阶半：块式豁免（注释独占一行）实测不生效 —— markdown 里注释通常就是独占一行，
    # 这条不修，引用原文时必然误报，人是会为了消红而去删句子的。
    case("gap", "豁免·块式标记（独占一行）应豁免下一行", not flagged(BLOCK_EXEMPT),
         "flagged=%s（现在是 1：只有行内标记生效）" % flagged(BLOCK_EXEMPT))

    # 三阶：召回（现在是红的 = 已知缺口）
    for name, s in RECALL:
        case("gap", "召回·该红未红：%s" % name, bool(flagged(s)), "flagged=%s" % flagged(s))

    # 四阶：假绿（证据规则太宽）
    for name, s in FALSE_GREEN:
        case("gap", "假绿·无分母却因规则太宽而通过：%s" % name, bool(flagged(s)), "flagged=%s" % flagged(s))

    judge = [x for x in results if x[0] == "judge"]
    gaps = [x for x in results if x[0] == "gap"]
    jbad = [x for x in judge if not x[2]]
    open_gaps = [x for x in gaps if not x[2]]

    for cat, name, ok, detail in judge:
        print(("✅ " if ok else "❌ ") + name + (("   ← " + detail) if (a.verbose or not ok) else ""))
    print("-" * 74)
    print("回归断言：✅%d ❌%d" % (len(judge) - len(jbad), len(jbad)))
    if gaps:
        print("\n已知缺口（现在是红的，修 lint 后自动转绿）：")
        for _c, name, ok, detail in gaps:
            print(("✅ " if ok else "🔴 ") + name + "   ← " + detail)
    if open_gaps and a.strict:
        return 1
    return 0 if not jbad else 1


if __name__ == "__main__":
    sys.exit(main())
