"""L2 岗位契约真源：skill 所链 md 必须在盘（fail-closed）。"""
from __future__ import annotations

from pathlib import Path

REQUIRED_BY_SKILL: dict[str, list[str]] = {
    "vc-wo-orchestrate": [
        "docs/04-ops/roles/编排器.md",
    ],
    "vc-wo-dispatch-check": [
        "docs/04-ops/roles/编排器.md",
        "docs/04-ops/roles/执行器.md",
    ],
}


def required_paths(skills: list[str] | None = None) -> list[str]:
    wanted: list[str] = []
    if skills:
        for s in skills:
            wanted.extend(REQUIRED_BY_SKILL.get(s, []))
    else:
        for paths in REQUIRED_BY_SKILL.values():
            wanted.extend(paths)
    ordered: list[str] = []
    seen: set[str] = set()
    for p in wanted:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered


def check(vc: Path, skills: list[str] | None = None) -> dict:
    ordered = required_paths(skills)
    missing: list[str] = []
    present: list[str] = []
    for rel in ordered:
        fp = vc / rel
        if fp.is_file() and fp.stat().st_size > 0:
            present.append(rel)
        else:
            missing.append(rel)
    return {
        "ok": not missing,
        "vcRoot": str(vc),
        "required": ordered,
        "present": present,
        "missing": missing,
        "ruling": (
            "PASS: L2 真源在盘"
            if not missing
            else "FAIL: skill 所链 L2 真源缺失——实现层不得空转；先恢复 docs/04-ops/roles 契约 md"
        ),
    }


def truth_source_issues(vc: Path) -> list[str]:
    """供 wo-verify-command-lint 嵌入：缺真源则整次 lint 不得 ok。"""
    r = check(vc)
    if r["ok"]:
        return []
    return [
        f"L2_TRUTH_SOURCE_MISSING: {p} (skill-linked contract; restore before lint-pass)"
        for p in r["missing"]
    ]
