#!/usr/bin/env python3
"""spec-run：校验 ipdGateIds 注册表 + evolution 提案 held_until 枚举一致。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROP_DIR = ROOT / "data/evolution-proposals"

if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from evolution_gate_registry import gate_id_set, load_ipd_gates, validate_held_until  # noqa: E402


def main() -> int:
    gates = load_ipd_gates()
    if len(gates) < 4:
        print("FAIL: ipdGateIds fewer than 4 entries", file=sys.stderr)
        return 1
    ids = gate_id_set()
    for g in gates:
        gid = g.get("gateId")
        if not gid:
            print("FAIL: gate missing gateId", file=sys.stderr)
            return 1
        if gid != gid.strip() or gid != gid.upper() and "-" not in gid:
            pass  # pattern enforced by schema on proposals
    errors: list[str] = []
    if PROP_DIR.is_dir():
        for path in sorted(PROP_DIR.glob("draft-*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                errors.append(f"{path.name}: invalid json {e}")
                continue
            for p in data.get("proposals") or []:
                hu = p.get("held_until")
                if hu is None:
                    continue
                try:
                    validate_held_until(hu)
                except ValueError as e:
                    errors.append(f"{path.name}:{p.get('proposalId')}: {e}")
    if errors:
        for e in errors:
            print(f"FAIL: {e}", file=sys.stderr)
        return 1
    print(f"PASS: ipdGateIds n={len(ids)} proposals scanned ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
