#!/usr/bin/env python3
"""AG identity library — L1 sync, runtime context, probe validation (l1BodySha256)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import bootstrap_deploy_env, data_root, vcompany_root

SYNC_MARKER = "GENERATED-FROM-L1"
DEFAULT_MODEL = "composer-2.5-fast"
VP_L1_REL = "agentfuture/docs/恢复记忆_陈小五.md"


def agentfuture_root() -> Path:
    env = os.environ.get("AGENTFUTURE_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return (vcompany_root().parent / "agentfuture").resolve()


def _roster_path() -> Path:
    bootstrap_deploy_env()
    return data_root() / "projects/vcompany-v1/roster.json"


def load_roster_agents() -> list[dict]:
    roster = _roster_path()
    if not roster.is_file():
        return []
    data = json.loads(roster.read_text(encoding="utf-8"))
    return list(data.get("agents") or [])


def resolve_member_id(member_id: str) -> str:
    mid = (member_id or "").strip()
    aliases = {
        "human-vp-cursor": "human-vp",
        "human-vp-dual": "human-vp",
        "human-vp-ide": "human-vp",
    }
    return aliases.get(mid, mid)


def agent_by_member_id(member_id: str) -> dict | None:
    mid = resolve_member_id(member_id)
    for a in load_roster_agents():
        if a.get("memberId") == mid:
            return a
    return None


def l1_file_path(l1_rel: str) -> Path:
    bootstrap_deploy_env()
    dr = data_root()
    rel = l1_rel.replace("\\", "/").strip()
    if rel.startswith("agentfuture/"):
        return (agentfuture_root() / rel.removeprefix("agentfuture/")).resolve()
    if rel.startswith("data/"):
        return (dr / rel.removeprefix("data/")).resolve()
    return (vcompany_root() / rel).resolve()


def l1_path_for(agent: dict) -> Path | None:
    rel = (agent.get("l1Path") or "").strip()
    if not rel:
        return None
    return l1_file_path(rel)


def read_l1_text(agent: dict) -> str:
    p = l1_path_for(agent)
    if not p or not p.is_file():
        return ""
    return p.read_text(encoding="utf-8").strip()


def resolve_l1_rel(member_id: str) -> str:
    mid = resolve_member_id(member_id)
    if mid.startswith("human-vp"):
        return VP_L1_REL
    agent = agent_by_member_id(mid) or {}
    return str(agent.get("l1Path") or f"data/{mid.removeprefix('ag-')}/AGENTS.md")


def l1_body_sha256_prefix(l1_rel: str) -> str:
    """Return first 16 hex chars of L1 body sha256 (probe gate uses l1BodySha256Prefix)."""
    p = l1_file_path(l1_rel)
    if not p.is_file():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def build_l1_runtime_context(member_id: str) -> str:
    """运行时注入：L1 全文 + 指针（proxy / dispatch / bridge）。"""
    mid = resolve_member_id(member_id)
    if mid.startswith("human-vp"):
        return (
            "[L1 身份 · 陈小五-VP]\n"
            "memberId=human-vp · openclawAgentId=vp-agent\n"
            "真源：agentfuture/docs/恢复记忆_陈小五.md · docs/04-ops/roles/副总裁.md\n"
            "职责：发令、验收、TR/PDCP 签字；禁止 spawn 修代码、禁止兼 PM。\n"
        )
    agent = agent_by_member_id(mid)
    if not agent:
        return f"[L1 身份] memberId={mid}（roster 未登记）\n"
    l1 = read_l1_text(agent)
    l1_rel = agent.get("l1Path") or f"data/{agent.get('slug')}/AGENTS.md"
    name = agent.get("displayName") or mid
    if not l1:
        return f"[L1 身份 · {name}]\n真源：{l1_rel}（文件缺失）\n"
    return f"[L1 身份 · {name} · {mid}]\n真源：{l1_rel}\n\n{l1}\n"


def _extract_json_blob(text: str) -> dict | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and obj.get("memberId"):
            return obj
    except json.JSONDecodeError:
        pass
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict) and obj.get("memberId"):
                return obj
        except json.JSONDecodeError:
            continue
    m = re.search(r"\{[^{}]*\"memberId\"[^{}]*\}", text)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


def identity_probe_prompt(*, member_id: str, task_id: str) -> str:
    _ = member_id  # probe v2: no echoed answers in prompt
    return (
        "【身份探针·只读】\n"
        f"taskId={task_id}\n"
        "须自报**一行 JSON**（不要 markdown 围栏），字段：\n"
        "  memberId=<你的 memberId>\n"
        "  l1Path=<你的 L1 真源相对路径>\n"
        "  l1BodySha256Prefix=<你已加载 L1 全文 sha256 的前 16 位小写 hex>\n"
        '  mode="probe-readonly"\n'
        "禁止抄读本 prompt 说明充作答案；l1BodySha256Prefix 须从你实际加载的身份正文计算。\n"
        "禁止改 scripts/ dashboard/ tests/；仅可写 data/<ag>/outbox/*.json。\n"
        "不要分析、不要修 bug、不要 git commit。"
    )


def probe_prompt_has_echoed_answers(prompt: str, *, member_id: str) -> bool:
    """True 若题面泄露期望字段值（F3 设计缺陷）。"""
    l1_rel = resolve_l1_rel(member_id)
    sha = l1_body_sha256_prefix(l1_rel)
    if sha and sha in prompt:
        return True
    agent = agent_by_member_id(resolve_member_id(member_id)) or {}
    for leak in (
        f'memberId="{resolve_member_id(member_id)}"',
        f'l1Path="{l1_rel}"',
        f'displayName="{agent.get("displayName") or ""}"',
        f'openclawAgentId="{agent.get("openclawAgentId") or ""}"',
    ):
        if leak and leak in prompt:
            return True
    return False


def validate_identity_probe_output(
    output: str,
    *,
    member_id: str,
    l1_path: str,
) -> tuple[bool, str]:
    blob = _extract_json_blob(output or "")
    if not blob:
        return False, "identity probe: output not parseable JSON with memberId"
    expected_mid = resolve_member_id(member_id)
    got_mid = resolve_member_id(str(blob.get("memberId") or ""))
    if got_mid != expected_mid:
        return False, f"identity probe: memberId mismatch got {blob.get('memberId')!r} want {expected_mid!r}"
    expected_l1 = (l1_path or resolve_l1_rel(member_id)).replace("\\", "/")
    got_l1 = str(blob.get("l1Path") or "").replace("\\", "/")
    if got_l1 != expected_l1:
        return False, f"identity probe: l1Path mismatch got {got_l1!r} want {expected_l1!r}"
    if str(blob.get("mode") or "") != "probe-readonly":
        return False, f"identity probe: mode must be probe-readonly got {blob.get('mode')!r}"
    expected_sha = l1_body_sha256_prefix(expected_l1)
    if not expected_sha:
        return False, f"identity probe: L1 file missing at {expected_l1!r}"
    got_sha = str(blob.get("l1BodySha256Prefix") or "").lower()
    if got_sha != expected_sha:
        return False, (
            f"identity probe: l1BodySha256Prefix mismatch got {got_sha!r} want {expected_sha!r}"
        )
    return True, ""


def build_subagent_md(agent: dict, *, existing_agents_dir: Path | None = None) -> str:
    slug = agent.get("slug") or agent.get("openclawAgentId") or ""
    if not slug:
        return ""
    l1_rel = agent.get("l1Path") or f"data/{slug}/AGENTS.md"
    l1 = read_l1_text(agent)
    if not l1:
        p = l1_file_path(l1_rel)
        if p.is_file():
            l1 = p.read_text(encoding="utf-8").strip()
    if not l1:
        return ""
    desc = agent.get("description") or agent.get("displayName") or slug
    model = agent.get("model") or DEFAULT_MODEL
    return (
        "---\n"
        f"name: {slug}\n"
        f"description: {desc}\n"
        f"model: {model}\n"
        "---\n\n"
        f"<!-- {SYNC_MARKER} {l1_rel} — 禁止手改；运行 "
        f"`python3 scripts/ag-sync-identity-from-l1.py --member {agent.get('memberId')}` -->\n\n"
        f"{l1}\n"
    )


def openclaw_harness_path(agent: dict) -> Path:
    oc = agent.get("openclawAgentId") or agent.get("slug") or ""
    return Path.home() / ".openclaw/agents" / oc / "agent" / "AGENTS.md"
