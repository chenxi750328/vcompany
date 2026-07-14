#!/usr/bin/env python3
"""WO 证据 CI 门禁 · T3（陈克劳落地包）。

规则：
1) 本 commit（或工作树）若改动 data/work-orders/*.json，须有对应
   data/ops/wo-lint/<woId>-lint.txt（或同 stem）。
2) 若 WO status=done，须有 data/ops/wo-verify/<woId>-verify.txt，
   且文件内不得含未豁免的 FAIL。

用法：
  python3 scripts/wo-evidence-ci-gate.py --gate
  python3 scripts/wo-evidence-ci-gate.py --gate --diff-base origin/main
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from vcompany_paths import VC

WO_DIR = VC / "data/work-orders"
LINT_DIR = VC / "data/ops/wo-lint"
VERIFY_DIR = VC / "data/ops/wo-verify"
FAIL_RE = re.compile(r"\bFAIL\b", re.I)


def _changed_wo_files(diff_base: str | None) -> list[Path]:
    if not diff_base:
        # 工作树：所有非终态 WO + 最近修改的
        out: list[Path] = []
        for fp in sorted(WO_DIR.glob("WO-*.json")):
            try:
                wo = json.loads(fp.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                out.append(fp)
                continue
            if wo.get("status") in ("done", "closed", "cancelled"):
                # done 仍要验 verify 证据
                out.append(fp)
            else:
                out.append(fp)
        return out
    try:
        r = subprocess.run(
            ["git", "diff", "--name-only", f"{diff_base}...HEAD"],
            cwd=VC,
            capture_output=True,
            text=True,
            check=False,
        )
        names = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    except OSError:
        names = []
    paths = []
    for n in names:
        if n.startswith("data/work-orders/") and n.endswith(".json"):
            paths.append(VC / n)
    return paths


def _wo_id_from_path(p: Path) -> str:
    return p.stem


def check() -> dict:
    issues: list[str] = []
    checked: list[str] = []
    # 始终检查：open/active WO 的 lint；done WO 的 verify
    for fp in sorted(WO_DIR.glob("WO-*.json")):
        try:
            wo = json.loads(fp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            issues.append(f"{fp.name}: invalid JSON")
            continue
        wid = wo.get("id") or fp.stem
        status = wo.get("status") or "open"
        checked.append(wid)
        lint = LINT_DIR / f"{wid}-lint.txt"
        if status not in ("done", "closed", "cancelled"):
            # 活跃 WO：若有 verification 则建议有 lint（硬门：有 verification 就必须有 lint）
            if wo.get("verification") and not lint.is_file():
                issues.append(f"{wid}: active WO missing {lint.relative_to(VC)}")
        if status == "done":
            verify = VERIFY_DIR / f"{wid}-verify.txt"
            if not verify.is_file():
                issues.append(f"{wid}: done WO missing {verify.relative_to(VC)}")
            else:
                text = verify.read_text(encoding="utf-8", errors="replace")
                if FAIL_RE.search(text) and "WAIVED_FAIL" not in text:
                    issues.append(f"{wid}: verify.txt contains FAIL without WAIVED_FAIL")
    return {"ok": len(issues) == 0, "checked": checked, "issues": issues}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--diff-base", default=None, help="optional git base for changed WO list")
    args = ap.parse_args()
    LINT_DIR.mkdir(parents=True, exist_ok=True)
    VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    result = check()
    if args.diff_base:
        changed = _changed_wo_files(args.diff_base)
        result["changedWo"] = [str(p.relative_to(VC)) for p in changed]
        for p in changed:
            wid = _wo_id_from_path(p)
            lint = LINT_DIR / f"{wid}-lint.txt"
            if p.is_file() and not lint.is_file():
                msg = f"{wid}: commit touches WO but missing lint evidence {lint.relative_to(VC)}"
                if msg not in result["issues"]:
                    result["issues"].append(msg)
                    result["ok"] = False
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.gate and not result["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
