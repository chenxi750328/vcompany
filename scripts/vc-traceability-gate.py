#!/usr/bin/env python3
"""CI-TRACE S2 · ref→registry + bidirectional orphan detection.

Reads data/projects/vcompany-v1/trace-registry.json and validates:
  1. Registry internal consistency (alias targets, parent links)
  2. Backfill-trail scoped refs resolve ref→registry (forward)
  3. Registry parent-link reverse orphans (broken parentOr/Ft/Sr)

WO-DEV-TRACE-GATE-01 · BACKFILL-V1 compatible (--gate --json).

用法:
  python3 scripts/vc-traceability-gate.py --gate --json
  python3 scripts/vc-traceability-gate.py --registry path/to/trace-registry.json --trail path/to/trail.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

VC = Path(__file__).resolve().parent.parent
DEFAULT_REGISTRY = VC / "data/projects/vcompany-v1/trace-registry.json"
DEFAULT_TRAIL = VC / "data/ops/trace-backfill/b06-backfill-trail-v1.json"
CANONICAL_RE = re.compile(r"^(OR|FT|SR|AR)-[A-Z0-9][A-Z0-9-]*$")
TRACE_ID_RE = re.compile(r"\b(OR|FT|SR|AR)-[A-Z0-9][A-Z0-9-]*\b")


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(VC))
    except ValueError:
        return str(path)


def load_registry(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"trace-registry not found: {path}")
    data = _read_json(path)
    if not data.get("schemaVersion"):
        raise ValueError("trace-registry missing schemaVersion")
    return data


def build_entity_index(registry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = registry.get("entities") or registry.get("entries") or []
    index: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for cid, ent in raw.items():
            index[str(cid)] = ent if isinstance(ent, dict) else {"canonicalId": str(cid)}
    elif isinstance(raw, list):
        for ent in raw:
            cid = ent.get("canonicalId") or ent.get("id")
            if not cid:
                continue
            index[str(cid)] = ent
    return index


def merge_aliases(registry: dict[str, Any]) -> dict[str, str]:
    merged: dict[str, str] = {}
    for key in ("dialectAliases", "aliases"):
        block = registry.get(key) or {}
        if isinstance(block, dict):
            for alias, target in block.items():
                merged[str(alias)] = str(target)
    return merged


def resolve_ref(ref: str, entities: dict[str, dict], aliases: dict[str, str]) -> str | None:
    ref = str(ref).strip()
    if ref in entities:
        return ref
    if ref in aliases:
        target = aliases[ref]
        return target if target in entities else None
    return None


def check_registry_internal(
    registry: dict[str, Any],
    entities: dict[str, dict],
    aliases: dict[str, str],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return (forward_orphans, reverse_orphans) from registry structure."""
    forward: list[dict[str, str]] = []
    reverse: list[dict[str, str]] = []

    for alias, target in aliases.items():
        if target not in entities:
            forward.append(
                {
                    "kind": "alias_target_missing",
                    "ref": alias,
                    "target": target,
                    "scope": "registry",
                }
            )
        if CANONICAL_RE.match(alias) and alias == target:
            forward.append(
                {
                    "kind": "alias_self_map",
                    "ref": alias,
                    "scope": "registry",
                }
            )

    parent_fields = (
        ("parentOr", "OR"),
        ("parentFt", "FT"),
        ("parentSr", "SR"),
    )
    for cid, ent in entities.items():
        if not CANONICAL_RE.match(cid):
            reverse.append(
                {
                    "kind": "non_canonical_id",
                    "ref": cid,
                    "scope": "registry",
                }
            )
        for field, _layer in parent_fields:
            for parent in ent.get(field) or []:
                parent = str(parent)
                if parent not in entities:
                    reverse.append(
                        {
                            "kind": "parent_orphan",
                            "ref": cid,
                            "parent": parent,
                            "field": field,
                            "scope": "registry",
                        }
                    )

    pending = set(registry.get("dialectsPending") or [])
    for item in pending:
        if item in entities:
            reverse.append(
                {
                    "kind": "dialect_pending_is_canonical",
                    "ref": str(item),
                    "scope": "registry",
                }
            )

    return forward, reverse


def load_backfill_items(trail_path: Path) -> list[dict[str, Any]]:
    if not trail_path.is_file():
        return []
    trail = _read_json(trail_path)
    items: list[dict[str, Any]] = []
    for batch in trail.get("batches") or []:
        if batch.get("status") != "completed":
            continue
        for item in batch.get("items") or []:
            deliverable = item.get("deliverable")
            if deliverable:
                items.append(item)
    return items


def check_backfill_refs(
    items: list[dict[str, Any]],
    entities: dict[str, dict],
    aliases: dict[str, str],
    *,
    root: Path,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    forward: list[dict[str, str]] = []
    reverse: list[dict[str, str]] = []

    for item in items:
        rel = str(item.get("deliverable") or "")
        path = root / rel if not Path(rel).is_absolute() else Path(rel)
        if not path.is_file():
            forward.append(
                {
                    "kind": "deliverable_missing",
                    "ref": rel,
                    "scope": "backfill",
                }
            )
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")

        for dialect in item.get("dialectRefs") or []:
            dialect = str(dialect)
            canonical = resolve_ref(dialect, entities, aliases)
            if canonical is None:
                forward.append(
                    {
                        "kind": "dialect_unresolved",
                        "ref": dialect,
                        "deliverable": rel,
                        "scope": "backfill",
                    }
                )

        for canonical in item.get("canonicalRefs") or []:
            canonical = str(canonical)
            if canonical not in entities:
                forward.append(
                    {
                        "kind": "canonical_missing_in_registry",
                        "ref": canonical,
                        "deliverable": rel,
                        "scope": "backfill",
                    }
                )

        declared = {str(x) for x in (item.get("canonicalRefs") or [])} | {
            str(x) for x in (item.get("dialectRefs") or [])
        }
        # forward: declared trace IDs in deliverable must resolve ref→registry
        for match in TRACE_ID_RE.finditer(text):
            ref = match.group(0)
            if ref not in declared:
                continue
            if resolve_ref(ref, entities, aliases) is None:
                forward.append(
                    {
                        "kind": "declared_trace_unresolved",
                        "ref": ref,
                        "deliverable": rel,
                        "scope": "backfill",
                    }
                )

    return forward, reverse


def run_gate(
    *,
    registry_path: Path | None = None,
    trail_path: Path | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    root = root or VC
    reg_path = registry_path or DEFAULT_REGISTRY
    if not reg_path.is_absolute():
        reg_path = root / reg_path

    registry = load_registry(reg_path)
    entities = build_entity_index(registry)
    aliases = merge_aliases(registry)

    reg_forward, reg_reverse = check_registry_internal(registry, entities, aliases)

    trail = trail_path or DEFAULT_TRAIL
    if not trail.is_absolute():
        trail = root / trail
    backfill_items = load_backfill_items(trail)
    bf_forward, bf_reverse = check_backfill_refs(
        backfill_items, entities, aliases, root=root
    )

    forward_orphans = reg_forward + bf_forward
    reverse_orphans = reg_reverse + bf_reverse
    failures = [
        *(f"forward:{o['kind']}:{o.get('ref', '')}@{o.get('scope', '')}" for o in forward_orphans),
        *(f"reverse:{o['kind']}:{o.get('ref', '')}@{o.get('scope', '')}" for o in reverse_orphans),
    ]

    scan_paths = sorted(
        {
            str(item.get("deliverable"))
            for item in backfill_items
            if item.get("deliverable")
        }
    )

    ok = not failures
    return {
        "ok": ok,
        "gate": "vc-traceability-gate",
        "registry": _rel(reg_path),
        "trail": _rel(trail) if trail.is_file() else None,
        "entityCount": len(entities),
        "aliasCount": len(aliases),
        "scanPaths": scan_paths,
        "backfillItems": len(backfill_items),
        "orphans": {
            "forward": forward_orphans,
            "reverse": reverse_orphans,
        },
        "orphanCount": len(forward_orphans) + len(reverse_orphans),
        "failures": failures,
        "evidence": "scripts/vc-traceability-gate.py",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CI-TRACE S2 traceability gate")
    ap.add_argument("--gate", action="store_true", help="exit 1 when ok=false")
    ap.add_argument("--json", action="store_true", help="emit JSON report (default when no other mode)")
    ap.add_argument("--registry", type=Path, default=None, help="trace-registry.json path")
    ap.add_argument("--trail", type=Path, default=None, help="backfill trail JSON path")
    ap.add_argument("--root", type=Path, default=VC, help="vcompany root for relative paths")
    args = ap.parse_args(argv)

    try:
        report = run_gate(
            registry_path=args.registry,
            trail_path=args.trail,
            root=args.root,
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        report = {
            "ok": False,
            "gate": "vc-traceability-gate",
            "error": str(exc),
            "orphans": {"forward": [], "reverse": []},
            "orphanCount": 0,
            "failures": [str(exc)],
        }

    emit_json = args.json or not args.gate
    if emit_json or args.gate:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
