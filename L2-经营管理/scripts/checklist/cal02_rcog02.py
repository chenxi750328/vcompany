#!/usr/bin/env python3
"""CAL-02 / R-COG-02 功能指标判据（TSK-DEL-0445 · 提案 C1/C2 的可执行核心）。

作用：把「功能是否真的达标」变成一个**可复算的判定函数**，供门禁（批准后）调用。
现在不接 gates.py（等 GOV-CHANGE 批），先以独立模块 + 负例测试交付。

判据口径（沿用 tools/cog-acceptance.py::case_rcog02_golden，不新造口径）：
  aHits == 5 且 bFalse == 0 且 p95Tok <= p95TokMax
阈值真源：reports/evidence/TSK-DEL-0445/threshold-baseline.json（禁止在本文件硬编码第二份）
版本号真源：reports/baseline.json 的 baseline_version（同 cog-acceptance._default_version 口径）

用法：
  python3 scripts/checklist/cal02_rcog02.py --result <RESULT.json>
  rc=0 达标 / rc=1 不达标（输出逐项原因）/ rc=2 材料不可用（环境或字段缺失，≠不达标）

纪律（陈方瑟 2026-11-25T05:43 独立核验 P1/P2 整改）：
  · 版本号**只从 RESULT 自身读**，缺失即 rc=2（材料不可用）。绝不回填 reports/baseline.json 的值——
    回填会把「旧基线跑的、漏写版本号的件」贴成当前版本号并通过，版本错配永远发现不了。
  · 字段缺失/类型错 ⇒ rc=2 并点名缺哪一项，**不得**退化成 "None != 5" 这种「不达标」。
    两者的处置相反：字段缺失=重跑/补件，不达标=拦发布。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
THRESHOLDS = ROOT / "reports/evidence/TSK-DEL-0445/threshold-baseline.json"
BASELINE = ROOT / "reports/baseline.json"


def load_thresholds(path: Path = THRESHOLDS) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    for k in ("topK", "thr", "aHits", "bFalse", "p95TokMax"):
        if k not in d:
            raise ValueError(f"阈值基线缺字段 {k}: {path}")
    return d


def baseline_version() -> str:
    try:
        return json.loads(BASELINE.read_text(encoding="utf-8")).get("baseline_version") or ""
    except Exception:
        return ""


NUM_FIELDS = ("aHits", "bFalse", "p95Tok", "topK", "thr")
INT_FIELDS = ("aHits", "bFalse", "topK")


def validate(rec: dict) -> list[str]:
    """字段齐备性检查。返回问题列表（空=可判定）。有问题 ⇒ rc=2，不是 rc=1。"""
    best = rec.get("best") or rec
    problems: list[str] = []
    for k in NUM_FIELDS:
        if k not in best or best.get(k) is None:
            problems.append(f"字段缺失 best.{k}")
        elif k in INT_FIELDS and not isinstance(best[k], int):
            problems.append(f"字段类型错 best.{k}={best.get(k)!r}（应为整数）")
        elif k not in INT_FIELDS and not isinstance(best[k], (int, float)):
            problems.append(f"字段类型错 best.{k}={best.get(k)!r}（应为数值）")
    if not (rec.get("baseline_version") or rec.get("version")):
        problems.append("字段缺失 baseline_version（版本号必填，禁止回填）")
    return problems


def evaluate(rec: dict, th: dict, current_version: str = "") -> tuple[bool, list[str], dict]:
    """rec: cog-acceptance RESULT（含 best 或直接含 aHits/bFalse/p95Tok）。"""
    best = rec.get("best") or rec
    got = {
        "topK": best.get("topK"),
        "thr": best.get("thr"),
        "aHits": best.get("aHits"),
        "bFalse": best.get("bFalse"),
        "p95Tok": best.get("p95Tok"),
        "version": rec.get("baseline_version") or rec.get("version") or "",
    }
    bad: list[str] = []
    if got["aHits"] != th["aHits"]:
        bad.append(f"aHits {got['aHits']} != {th['aHits']}")
    if got["bFalse"] != th["bFalse"]:
        bad.append(f"bFalse {got['bFalse']} != {th['bFalse']}（误注必须为 0）")
    p95 = got["p95Tok"]
    if not isinstance(p95, (int, float)) or p95 > th["p95TokMax"]:
        bad.append(f"p95Tok {p95} > {th['p95TokMax']}")
    if got["topK"] != th["topK"] or got["thr"] != th["thr"]:
        bad.append(f"best 组合 {got['topK']}/{got['thr']} != 基线 {th['topK']}/{th['thr']}"
                   "（改组合须走阈值回归审批）")
    if not got["version"]:
        bad.append("缺 baseline_version（版本号唯一真源 reports/baseline.json，不得回填）")
    elif current_version and got["version"] != current_version:
        bad.append(f"版本错配：RESULT baseline_version={got['version']} != 当前基线 {current_version}"
                   "（旧基线跑出的结论不能当本次证据）")
    return (not bad), bad, got


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True, help="cog-acceptance RESULT json 路径")
    a = ap.parse_args(argv)
    try:
        th = load_thresholds()
        rec = json.loads(Path(a.result).read_text(encoding="utf-8"))
    except Exception as e:  # 材料不可用 ≠ 不达标
        print(f"MATERIAL_UNAVAILABLE: {e}")
        return 2
    problems = validate(rec)
    if problems:
        print("MATERIAL_UNAVAILABLE: " + "；".join(problems))
        return 2
    ok, bad, got = evaluate(rec, th, baseline_version())
    print(f"CAL-02/R-COG-02 {'PASS' if ok else 'FAIL'} | got={got} | thresholds={th}")
    for b in bad:
        print(f"  - {b}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
