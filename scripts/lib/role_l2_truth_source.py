"""L2 岗位契约真源：skill 所链 md 必须在盘（fail-closed）。"""
from __future__ import annotations

from pathlib import Path

REQUIRED_BY_SKILL: dict[str, list[str]] = {
    "vc-ipd-compose": [
        "docs/04-ops/IPD工作手册_V1.md",
    ],
    "vc-ipd-plan": [
        "docs/04-ops/VP规划_主链与4R.md",
        "docs/04-ops/roles/副总裁.md",
    ],
    "vc-ipd-intake": [
        "docs/04-ops/roles/PO.md",
    ],
    "vc-wo-orchestrate": [
        "docs/04-ops/roles/编排器.md",
    ],
    "vc-wo-dispatch-check": [
        "docs/04-ops/roles/编排器.md",
        "docs/04-ops/roles/执行器.md",
    ],
}

# IPD 主链岗位契约（doctor / 全量 gate 用）
IPD_CORE_ROLE_CONTRACTS: list[str] = [
    "docs/04-ops/IPD工作手册_V1.md",
    "docs/04-ops/roles/副总裁.md",
    "docs/04-ops/roles/PO.md",
    "docs/04-ops/roles/编排器.md",
    "docs/04-ops/roles/执行器.md",
    "docs/04-ops/roles/系统工程师.md",
    "docs/04-ops/roles/架构师.md",
    "docs/04-ops/roles/开发.md",
    "docs/04-ops/roles/测试.md",
    "docs/04-ops/roles/QA.md",
]

# Cursor agent L2 职权链（与 ~/.cursor/agents/*.md 对齐）
REQUIRED_BY_AGENT: dict[str, list[str]] = {
    "chenfangjin": ["docs/04-ops/roles/代码评审.md"],
    "chenxiaoliu": ["docs/04-ops/roles/环境维护.md"],
}

# 默认真源集合：skill + agent 并集（--skill 未指定时）
REQUIRED_DEFAULT: list[str] = []
for _paths in list(REQUIRED_BY_SKILL.values()) + list(REQUIRED_BY_AGENT.values()):
    for _p in _paths:
        if _p not in REQUIRED_DEFAULT:
            REQUIRED_DEFAULT.append(_p)


def required_paths(skills: list[str] | None = None, *, ipd_core: bool = False) -> list[str]:
    wanted: list[str] = []
    if ipd_core:
        wanted.extend(IPD_CORE_ROLE_CONTRACTS)
    if skills:
        for s in skills:
            if s == "ipd-core":
                wanted.extend(IPD_CORE_ROLE_CONTRACTS)
                continue
            wanted.extend(REQUIRED_BY_SKILL.get(s, []))
            wanted.extend(REQUIRED_BY_AGENT.get(s, []))
    elif not ipd_core:
        wanted.extend(REQUIRED_DEFAULT)
        wanted.extend(IPD_CORE_ROLE_CONTRACTS)
    ordered: list[str] = []
    seen: set[str] = set()
    for p in wanted:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    return ordered


def check(vc: Path, skills: list[str] | None = None, *, ipd_core: bool = False) -> dict:
    ordered = required_paths(skills, ipd_core=ipd_core)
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
            else "FAIL: skill/agent 所链 L2 真源缺失——实现层不得空转；先恢复 docs/04-ops/roles 契约 md"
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
