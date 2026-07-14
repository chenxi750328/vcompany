#!/usr/bin/env python3
"""PR / CI 验证 gate · 总裁纪律：INT+SYS+UAT 全跑；仅未受影响架构元素 UT 可豁免。

  python3 scripts/m0-pr-verification-gate.py --slice ft-exec-03-president-ui --gate
  python3 scripts/m0-pr-verification-gate.py --tier full --gate   # main/integration push
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
POLICY = VC / "data/ops/vc-v1-verification-policy-v1.json"
SLICE_REG = VC / "data/ops/m0-branch-ft-sr-registry-v1.json"


def _load_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _slice(sl_id: str) -> dict | None:
    for s in _load_json(SLICE_REG).get("slices", []):
        if s["id"] == sl_id:
            return s
    return None


def _match_element(path: str, hints: dict[str, str]) -> str | None:
    for prefix, el in sorted(hints.items(), key=lambda x: -len(x[0])):
        if path.startswith(prefix) or prefix.rstrip("/") in path:
            return el
    return None


def affected_elements(sl: dict, policy: dict) -> set[str]:
    out: set[str] = set()
    el = sl.get("architectureElement")
    if el:
        out.add(el)
    hints = policy.get("pathScopeElementHints") or {}
    for p in sl.get("pathScope") or []:
        matched = _match_element(p.replace("*", ""), hints)
        if matched:
            out.add(matched)
        for prefix, hint_el in hints.items():
            if p.startswith(prefix.replace("*", "")):
                out.add(hint_el)
    return out


def unit_paths_for_elements(elements: set[str], policy: dict) -> list[str]:
    by_el = policy.get("unitTestsByElement") or {}
    paths: list[str] = []
    seen: set[str] = set()
    for el in sorted(elements):
        for rel in by_el.get(el, []):
            if rel not in seen and (VC / rel).is_file():
                seen.add(rel)
                paths.append(rel)
    return paths


def all_unit_paths(policy: dict) -> list[str]:
    seen: set[str] = set()
    paths: list[str] = []
    for rels in (policy.get("unitTestsByElement") or {}).values():
        for rel in rels:
            if rel not in seen and (VC / rel).is_file():
                seen.add(rel)
                paths.append(rel)
    return paths


def _pytest(paths: list[str], label: str) -> dict:
    if not paths:
        return {"ok": True, "label": label, "skipped": True, "tests": 0}
    abs_paths = [str(VC / p) for p in paths]
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=line"] + abs_paths
    p = subprocess.run(cmd, cwd=VC, capture_output=True, text=True, check=False)
    return {
        "ok": p.returncode == 0,
        "label": label,
        "exitCode": p.returncode,
        "tests": len(paths),
        "paths": paths,
        "command": " ".join(cmd),
        "stdout": (p.stdout or "")[-2000:],
        "stderr": (p.stderr or "")[-800:],
    }


def _shell_gate(cmd: str, label: str, *, cwd: Path | None = None) -> dict:
    p = subprocess.run(
        cmd,
        cwd=cwd or VC,
        shell=True,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "ok": p.returncode == 0,
        "label": label,
        "exitCode": p.returncode,
        "command": cmd,
        "stdout": (p.stdout or "")[-2000:],
        "stderr": (p.stderr or "")[-800:],
    }


def run(*, slice_id: str | None, tier: str, skip_uat: bool) -> dict:
    policy = _load_json(POLICY)
    sl = _slice(slice_id) if slice_id else None
    if slice_id and not sl:
        return {"ok": False, "error": f"unknown slice: {slice_id}"}

    if tier == "full" or not slice_id:
        ut_paths = all_unit_paths(policy)
        affected = sorted(set((policy.get("unitTestsByElement") or {}).keys()))
        ut_exempt_note = "tier=full: all UT"
    else:
        affected_set = affected_elements(sl, policy)
        ut_paths = unit_paths_for_elements(affected_set, policy)
        all_ut = all_unit_paths(policy)
        affected = sorted(affected_set)
        ut_exempt_note = f"UT run {len(ut_paths)}/{len(all_ut)} files; exempt unaffected elements"

    int_paths = [p for p in policy.get("mandatoryIntegrationTests", []) if (VC / p).is_file()]
    sys_paths = [p for p in policy.get("mandatorySystemTests", []) if (VC / p).is_file()]

    steps: list[dict] = []
    steps.append(_pytest(ut_paths, "UT-affected-elements"))
    steps.append(_pytest(int_paths, "INT-mandatory-all"))
    steps.append(_pytest(sys_paths, "SYS-mandatory-all"))

    uat_skipped: list[str] = []
    if not skip_uat:
        base = os.environ.get("CI_INTEGRATION_URL", "http://127.0.0.1:18766").rstrip("/")
        steps.append(
            _shell_gate(
                f"python3 scripts/m0-deploy-api-gate.py --gate --base {base}",
                "UAT-TRY-DEP",
            )
        )
        if os.environ.get("VCOMPANY_PROFILE"):
            prof = os.environ["VCOMPANY_PROFILE"]
            code_root = VC
            try:
                from vcompany_paths import load_deploy_profile

                prof_obj = load_deploy_profile()
                code_root = Path(prof_obj.get("codeRoot") or VC).expanduser()
            except Exception:
                pass
            steps.append(
                _shell_gate(
                    f"VCOMPANY_PROFILE={prof} python3 scripts/m0-integration-try-int-gate.py --gate",
                    "UAT-TRY-INT-FULL",
                    cwd=code_root,
                )
            )
        else:
            uat_skipped.append("TRY-INT-FULL (set VCOMPANY_PROFILE in CI to enable)")
    else:
        uat_skipped.append("all UAT (--skip-uat)")

    ok = all(s.get("ok") or s.get("skipped") for s in steps)
    return {
        "ok": ok,
        "policy": policy.get("schemaVersion"),
        "sliceId": slice_id,
        "tier": tier,
        "affectedArchitectureElements": affected,
        "utExemptionNote": ut_exempt_note,
        "steps": steps,
        "uatSkipped": uat_skipped,
        "userAuditNote": "UAT-GA（陈克劳用户终验）仅 GA 关单；非 CI 阻塞",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slice", help="FT/SR slice id from registry")
    ap.add_argument("--tier", default="slice", choices=["slice", "full"], help="full = all UT + mandatory INT/SYS/UAT")
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--skip-uat", action="store_true", help="dev only; CI must not use")
    args = ap.parse_args()

    if args.tier == "slice" and not args.slice:
        ap.error("--slice required unless --tier full")

    out = run(slice_id=args.slice, tier=args.tier, skip_uat=args.skip_uat)
    if args.gate:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for s in out.get("steps", []):
            print(s.get("label"), "OK" if s.get("ok") else "FAIL")
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
