#!/usr/bin/env python3
"""
Apply evolution proposals to capability matrix (VP gate only).

Fail-closed: status=held or applyBlocked=true → exit 2, no matrix write.
M0/TR1: default --dry-run; --apply requires --vp-sign and vp_approved proposals only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = ROOT / "scripts"
MATRIX = ROOT / "data/ag-capability-matrix.json"
EXIT_BLOCKED = 2

if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from evolution_gate_registry import validate_held_until  # noqa: E402


class ApplyBlockedError(Exception):
    pass


def load_proposals(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "proposals" in data:
        return list(data["proposals"])
    if isinstance(data, dict) and "proposalId" in data:
        return [data]
    raise ValueError("expected proposal list or {proposals: [...]}")


def assert_applyable(p: dict) -> None:
    pid = p.get("proposalId", "?")
    st = p.get("status")
    hu = p.get("held_until")
    if hu is not None:
        try:
            validate_held_until(str(hu))
        except ValueError as e:
            raise ApplyBlockedError(f"{pid}: {e}") from e
    if st == "held":
        raise ApplyBlockedError(
            f"{pid}: fail-closed status=held held_until={p.get('held_until', '?')}"
        )
    if p.get("applyBlocked") is True:
        raise ApplyBlockedError(f"{pid}: fail-closed applyBlocked=true")
    if st != "vp_approved":
        raise ApplyBlockedError(
            f"{pid}: status={st!r} — only vp_approved may apply (held/proposed/rejected blocked)"
        )


def main() -> int:
    ap = argparse.ArgumentParser(description="Apply evolution proposals (fail-closed on held)")
    ap.add_argument("proposal_file", type=Path, help="draft-*.json or single proposal")
    ap.add_argument("--dry-run", action="store_true", default=True, help="validate only (default)")
    ap.add_argument("--apply", action="store_true", help="write matrix after validation")
    ap.add_argument("--vp-sign", default="", help="required with --apply, e.g. VP-TB-001-20260527")
    args = ap.parse_args()
    dry = not args.apply
    if args.apply and not args.vp_sign.strip():
        print("error: --apply requires --vp-sign", file=sys.stderr)
        return 1

    proposals = load_proposals(args.proposal_file)
    blocked: list[str] = []
    ok: list[dict] = []
    for p in proposals:
        try:
            assert_applyable(p)
            ok.append(p)
        except ApplyBlockedError as e:
            blocked.append(str(e))

    if blocked:
        for msg in blocked:
            print(msg, file=sys.stderr)
        print(f"blocked={len(blocked)} ok={len(ok)}", file=sys.stderr)
        return EXIT_BLOCKED

    print(json.dumps({"dryRun": dry, "applyable": len(ok), "vpSign": args.vp_sign or None}, ensure_ascii=False))
    if dry:
        print("ok: all proposals pass apply gate (dry-run; matrix unchanged)", file=sys.stderr)
        return 0

    if not MATRIX.is_file():
        print(f"error: matrix missing: {MATRIX}", file=sys.stderr)
        return 1
    print(
        f"note: matrix write not implemented in M0 — validated {len(ok)} with vp_sign={args.vp_sign}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
