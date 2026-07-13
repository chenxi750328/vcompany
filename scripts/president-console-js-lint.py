#!/usr/bin/env python3
"""president-console.html 内联 script · node --check parse gate（L0-S 可选）。

WO-TEST-PRESIDENT-CONSOLE-FULL-01 · PCFULL-TST-05（optional）

用法:
  python3 scripts/president-console-js-lint.py --gate
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
PRIMARY = VC / "dashboard" / "president-console.html"
INTEGRATION = Path(
    "/home/cx/.cursor/worktrees/integration-m0-runtime/dashboard/president-console.html"
)


def _extract_script(html_path: Path) -> str:
    text = html_path.read_text(encoding="utf-8")
    match = re.search(r"<script[^>]*>(.*?)</script>", text, re.DOTALL | re.IGNORECASE)
    if not match:
        raise ValueError(f"no inline script in {html_path}")
    return match.group(1)


def _node_check(js: str) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(js)
        path = f.name
    try:
        p = subprocess.run(
            ["node", "--check", path],
            capture_output=True,
            text=True,
            check=False,
        )
        tail = (p.stderr or p.stdout or "").strip()[-500:]
        return p.returncode == 0, tail
    finally:
        Path(path).unlink(missing_ok=True)


def run_gate() -> dict:
    checks: list[dict] = []
    failures: list[str] = []
    for label, html in (("primary", PRIMARY), ("integration", INTEGRATION)):
        if not html.is_file():
            checks.append({"id": f"parse_{label}", "ok": False, "skip": "missing"})
            failures.append(f"missing {html}")
            continue
        try:
            script = _extract_script(html)
            ok, tail = _node_check(script)
            checks.append({"id": f"parse_{label}", "ok": ok, "path": str(html)})
            if not ok:
                failures.append(f"{label}: node --check failed: {tail}")
        except (OSError, ValueError) as e:
            checks.append({"id": f"parse_{label}", "ok": False})
            failures.append(f"{label}: {e}")
    return {"ok": not failures, "checks": checks, "failures": failures}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    report = run_gate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
