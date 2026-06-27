#!/usr/bin/env python3
"""任务包组装：L3 项目摘要注入（WO-CORE-02 / WO-DISPATCH-L3）。"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path("/home/cx/vcompany")
DEFAULT_PROJECT = "vcompany-v1"


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def build_l3_summary(project_id: str = DEFAULT_PROJECT) -> str:
    """5 行关键字段 + 完整规范指针。"""
    norms_path = VC / "data" / "projects" / project_id / "project-norms.json"
    norms = _load_json(norms_path)
    if not norms:
        return (
            f"[L3摘要]\nproject: {project_id} | gate: —\n"
            f"→ 完整规范: data/projects/{project_id}/project-norms.json\n"
        )
    gate = norms.get("gate") or "—"
    or_src = norms.get("orSource") or "—"
    dels = norms.get("deliverables") or {}
    arch = dels.get("arch") or "—"
    req = dels.get("reqAndSystemDesign") or dels.get("req") or "—"
    cap = norms.get("costCap") or {}
    cap_str = f"¥{cap.get('cny', '—')}/日" if cap else "—"
    roster = f"data/projects/{project_id}/roster.json"
    org = norms.get("orgChartRef") or "docs/02-org/OpenClaw_AG全编制表.md"
    ref = f"data/projects/{project_id}/project-norms.json"
    return (
        "[L3摘要]\n"
        f"project: {project_id} | gate: {gate} | OR: {or_src}\n"
        f"deliverables.req: {req}\n"
        f"deliverables.arch: {arch}\n"
        f"costCap: {cap_str} | roster: {roster}\n"
        f"orgChart: {org} | roleModelMap: {ref}#roleModelMap\n"
        f"→ 完整规范: {ref}\n"
    )


def build_l1_identity_brief(member_id: str) -> str:
    """总裁台 / 派发前注入 L1 身份，避免 OpenClaw 泛称「Agent」。"""
    import sys

    _scripts = VC / "scripts"
    if str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from ag_readiness_lib import data_root, member_row  # noqa: WPS433

    row = member_row(member_id) or {}
    if (member_id or "").startswith("human-vp"):
        return (
            "[身份] 你是陈小五-VP（memberId=human-vp-cursor，openclawAgentId=vp-agent），"
            "公司 VP / Cursor 大脑。工作区 /home/cx/vcompany。\n"
            "禁止自称泛化 AI；用 VP 身份作答。\n"
        )
    name = row.get("displayName") or member_id
    role = row.get("workRoleLabel") or row.get("orgRole") or "AG"
    agent_id = row.get("openclawAgentId") or ""
    lines = [
        f"[身份] 你是{name}（memberId={member_id}，openclawAgentId={agent_id}），岗位：{role}。",
        "工作区 /home/cx/vcompany；禁止自称 OpenClaw Agent 或泛化 AI，用本名与岗位职责作答。",
    ]
    root = data_root(member_id)
    if root and (root / "AGENTS.md").is_file():
        rel = root.relative_to(VC)
        lines.append(f"身份真源（须遵守）: {rel}/AGENTS.md")
        for line in (root / "AGENTS.md").read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("你是"):
                lines.append(s[:300])
                break
    return "\n".join(lines) + "\n"


def enrich_prompt(
    prompt: str,
    *,
    member_id: str | None = None,
    extra: dict | None = None,
    project_id: str | None = None,
) -> str:
    """在 L4 prompt 前拼 L3 摘要；extra.skipL3Inject=true 时跳过。"""
    extra = extra or {}
    if extra.get("skipL3Inject"):
        return prompt
    pid = (
        extra.get("projectId")
        or project_id
        or DEFAULT_PROJECT
    )
    summary = build_l3_summary(str(pid))
    if summary.strip() in prompt:
        return prompt
    return f"{summary}---\n{prompt}"


def enrich_president_prompt(
    prompt: str,
    *,
    member_id: str,
    extra: dict | None = None,
    project_id: str | None = None,
) -> str:
    """总裁台同步 CLI：L1 身份 + L3 摘要 + 总裁原话。"""
    l1 = build_l1_identity_brief(member_id)
    body = enrich_prompt(
        prompt, member_id=member_id, extra=extra, project_id=project_id
    )
    marker = "[身份]"
    if marker in body:
        return body
    return f"{l1}---\n{body}"
