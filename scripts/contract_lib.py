#!/usr/bin/env python3
"""任务契约库 — OR/FT/SR/AR 读写、架构评审工作流、闸门。"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore

VC = Path("/home/cx/vcompany")
CONTRACTS_DIR = VC / "data" / "contracts" / "active"
GATE_SCRIPT = VC / "scripts" / "contract_gate.py"
ARCH_ANCHOR_DEFAULT = "docs/03-ipd/TR1-领域架构与运行时_V1.md"

# draft → in_review(OR/FT) → sr_review(架构师) → ar_review(系统工程师) → baseline → executing → done
WORKFLOW_PHASES = ("draft", "in_review", "sr_review", "ar_review", "baseline", "executing", "done")
TRANSITIONS: dict[str, set[str]] = {
    "draft": {"in_review"},
    "in_review": {"draft", "sr_review"},
    "sr_review": {"in_review", "ar_review"},
    "ar_review": {"sr_review", "baseline"},
    "baseline": {"executing", "ar_review"},
    "executing": {"done", "ar_review"},
    "done": {"in_review"},
}

REVIEWERS = {
    "sr": {
        "role": "architect",
        "memberId": "ag-chenfangzhu",
        "displayName": "陈方柱",
        "layer": "SR",
        "bridgeRoot": VC / "data" / "chenfangzhu",
        "taskType": "deep_review",
        "persona": "陈方柱",
    },
    "ar": {
        "role": "syseng",
        "memberId": "ag-chenfangsi",
        "displayName": "陈方思",
        "layer": "AR",
        "bridgeRoot": VC / "data" / "chenfangsi",
        "taskType": "routine",
        "persona": "陈方思",
    },
}

DASHBOARD_CONTRACT_URL = "http://127.0.0.1:18766/dashboard/task-contracts.html"


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


def _load_yaml(path: Path) -> dict:
    if not yaml:
        raise RuntimeError("需要 PyYAML: pip install pyyaml")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _save_yaml(path: Path, data: dict) -> None:
    if not yaml:
        raise RuntimeError("需要 PyYAML")
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
    path.write_text(text, encoding="utf-8")


_REVIEWER_PUBLIC_KEYS = ("role", "memberId", "displayName", "layer")


def _reviewer_slot(track: str) -> dict:
    meta = REVIEWERS[track]
    return {
        **{k: meta[k] for k in _REVIEWER_PUBLIC_KEYS},
        "status": "pending",
        "signedAt": None,
        "signedBy": None,
        "note": "",
    }


def _default_reviews() -> dict:
    return {"sr": _reviewer_slot("sr"), "ar": _reviewer_slot("ar")}


def _ensure_reviews(wf: dict) -> dict:
    reviews = wf.setdefault("reviews", _default_reviews())
    for track, meta in REVIEWERS.items():
        slot = reviews.setdefault(track, {})
        for k in _REVIEWER_PUBLIC_KEYS:
            slot.setdefault(k, meta[k])
        slot.setdefault("status", "pending")
        slot.setdefault("signedAt", None)
        slot.setdefault("signedBy", None)
        slot.setdefault("note", "")
        slot.pop("bridgeRoot", None)
        slot.pop("taskType", None)
        slot.pop("persona", None)
    return reviews


def list_contracts() -> list[dict]:
    rows: list[dict] = []
    for fp in sorted(CONTRACTS_DIR.glob("*.yaml")):
        try:
            c = _load_yaml(fp)
        except Exception as e:
            rows.append({"contractId": fp.stem, "error": str(e)})
            continue
        wf = c.get("workflow") or {}
        reviews = wf.get("reviews") or {}
        rows.append(
            {
                "contractId": c.get("contractId", fp.stem),
                "title": c.get("title", ""),
                "tier": c.get("tier"),
                "status": c.get("status"),
                "phase": wf.get("phase", "draft"),
                "issueId": wf.get("issueId"),
                "orId": (c.get("ipd") or {}).get("or", {}).get("orId"),
                "srReview": (reviews.get("sr") or {}).get("status"),
                "arReview": (reviews.get("ar") or {}).get("status"),
                "updatedAt": (c.get("owner") or {}).get("updatedAt"),
                "path": str(fp.relative_to(VC)),
            }
        )
    return rows


def contract_path(contract_id: str) -> Path:
    return CONTRACTS_DIR / f"{contract_id}.yaml"


def load_contract(contract_id: str) -> dict:
    path = contract_path(contract_id)
    if not path.is_file():
        raise ValueError(f"unknown contract: {contract_id}")
    return _load_yaml(path)


def save_contract(contract_id: str, data: dict) -> dict:
    path = contract_path(contract_id)
    if not path.is_file():
        raise ValueError(f"unknown contract: {contract_id}")
    data.setdefault("owner", {})["updatedAt"] = _now()
    _save_yaml(path, data)
    return data


def run_gate(contract_id: str) -> dict:
    if not GATE_SCRIPT.is_file():
        return {"ok": False, "error": "missing contract_gate.py"}
    r = subprocess.run(
        [sys.executable, str(GATE_SCRIPT), "--contract", contract_id, "--json"],
        cwd=str(VC),
        capture_output=True,
        text=True,
        timeout=60,
    )
    try:
        return json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        return {"ok": False, "error": (r.stderr or r.stdout or "")[:400]}


def _build_review_prompt(c: dict, track: str) -> str:
    ipd = c.get("ipd") or {}
    cid = c.get("contractId", "")
    issue = (c.get("workflow") or {}).get("issueId", "")
    if track == "sr":
        sr = ipd.get("sr") or {}
        layers = sr.get("archLayers") or []
        ifaces = sr.get("interfaces") or []
        layer_txt = "\n".join(
            f"- {x.get('layer')} {x.get('name')}: {', '.join(x.get('elements') or [])}"
            for x in layers
        )
        if_txt = "\n".join(
            f"- {x.get('id')} {x.get('name')} owner={x.get('owner')} callers={x.get('callers')}"
            for x in ifaces
        )
        return (
            f"【任务契约·SR 评审·{cid}】\n"
            f"关联问题单：{issue or '—'}\n"
            f"架构锚点：{sr.get('archAnchor') or ARCH_ANCHOR_DEFAULT}\n"
            f"SR ID：{sr.get('srId')}\n\n"
            f"## archLayers（须对齐 TR1）\n{layer_txt or '（空）'}\n\n"
            f"## 系统接口\n{if_txt or '（空）'}\n\n"
            f"请对照 {ARCH_ANCHOR_DEFAULT} 审 SR 分层与接口分工。\n"
            f"完成后必须写 outbox/<本任务id>.json，字段：status=done, verdict=PASS|FAIL, output=结论。\n"
            f"看板仅在 outbox 有 verdict=PASS 后才允许「核验签批 SR」（禁止空点按钮）。"
        )
    ar = ipd.get("ar") or {}
    comps = ar.get("components") or []
    comp_txt = "\n".join(
        f"- {x.get('arId')} {x.get('name')} layer={x.get('archLayer')} api={x.get('publicApi')}"
        for x in comps
    )
    return (
        f"【任务契约·AR 评审·{cid}】\n"
        f"关联问题单：{issue or '—'}\n"
        f"AR 包：{ar.get('arId')}\n\n"
        f"## 组件边界\n{comp_txt or '（空）'}\n\n"
        f"请审各组件 archLayer/publicApi/禁止越界；须跑 python3 scripts/contract_gate.py --contract {cid}\n"
        f"完成后写 outbox：status=done, verdict=PASS|FAIL, output=结论（含 gate 结果）。\n"
        f"看板仅在 verdict=PASS 后才允许「核验签批 AR」。"
    )


def notify_review_task(c: dict, track: str) -> dict:
    meta = REVIEWERS.get(track)
    if not meta:
        raise ValueError(f"unknown track: {track}")
    root: Path = meta["bridgeRoot"]
    inbox = root / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    cid = c.get("contractId", "contract")
    ts = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d-%H%M%S")
    task_id = f"contract-{track}-{cid}-{ts}"
    payload = {
        "id": task_id,
        "persona": meta["persona"],
        "taskType": meta["taskType"],
        "model_hint": "grok-4.3" if meta["taskType"] == "routine" else "opus",
        "prompt": _build_review_prompt(c, track),
        "cwd": str(VC),
        "createdBy": f"contract_lib:{cid}",
        "createdAt": _now(),
        "contractId": cid,
        "reviewTrack": track,
        "dashboardUrl": DASHBOARD_CONTRACT_URL,
    }
    out = inbox / f"{task_id}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    wf = c.setdefault("workflow", {})
    wf.setdefault("lastNotify", {})[track] = {"taskId": task_id, "path": str(out.relative_to(VC)), "ts": _now()}
    return {"taskId": task_id, "path": str(out), "track": track}


_PASS_VERDICTS = frozenset({"PASS", "APPROVE", "APPROVED", "LGTM", "OK"})
_FAIL_VERDICTS = frozenset({"FAIL", "REJECT", "REJECTED", "BLOCK", "NO"})


def _load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def check_review_deliverable(c: dict, track: str) -> dict:
    """人工签批前置：须有 bridge outbox/done 且 verdict=PASS。"""
    meta = REVIEWERS.get(track)
    if not meta:
        return {"ok": False, "state": "unknown_track"}
    wf = c.get("workflow") or {}
    notify = (wf.get("lastNotify") or {}).get(track) or {}
    task_id = notify.get("taskId")
    if not task_id:
        return {"ok": False, "state": "not_requested", "hint": "尚未投递评审任务到 inbox"}

    root: Path = meta["bridgeRoot"]
    for sub in ("inbox", "processing"):
        if (root / sub / f"{task_id}.json").is_file():
            return {
                "ok": False,
                "state": "in_progress",
                "taskId": task_id,
                "hint": f"任务仍在 {sub}，等待 {meta['displayName']} 完成并写 outbox",
            }

    deliver_path: Path | None = None
    payload: dict | None = None
    for sub in ("outbox", "done"):
        p = root / sub / f"{task_id}.json"
        data = _load_json(p)
        if data:
            deliver_path = p
            payload = data
            break

    if not payload:
        return {
            "ok": False,
            "state": "no_outbox",
            "taskId": task_id,
            "hint": f"缺少 {root.name}/outbox/{task_id}.json（须有 verdict=PASS）",
        }

    verdict = str(payload.get("verdict") or payload.get("conclusion") or "").strip().upper()
    status = str(payload.get("status") or "").strip().lower()
    if verdict in _FAIL_VERDICTS:
        return {
            "ok": False,
            "state": "verdict_fail",
            "taskId": task_id,
            "path": str(deliver_path.relative_to(VC)) if deliver_path else None,
            "verdict": verdict,
            "hint": "评审结论为 FAIL/BLOCK，请修改契约或退回",
        }
    if verdict in _PASS_VERDICTS or (status in ("done", "ok", "complete") and verdict == ""):
        # 兼容旧 outbox 仅 status=done：要求新任务必须写 verdict
        if verdict == "" and status in ("done", "ok", "complete"):
            return {
                "ok": False,
                "state": "missing_verdict",
                "taskId": task_id,
                "path": str(deliver_path.relative_to(VC)) if deliver_path else None,
                "hint": "outbox 缺 verdict 字段，请补写 verdict=PASS 或 FAIL",
            }
        return {
            "ok": True,
            "state": "ready_pass",
            "taskId": task_id,
            "path": str(deliver_path.relative_to(VC)) if deliver_path else None,
            "verdict": verdict or "PASS",
            "output": (payload.get("output") or "")[:300],
        }
    return {
        "ok": False,
        "state": "inconclusive",
        "taskId": task_id,
        "path": str(deliver_path.relative_to(VC)) if deliver_path else None,
        "hint": f"无法认定通过（status={status}, verdict={verdict or '空'}）",
    }


def add_review_note(contract_id: str, *, layer: str, text: str, author: str = "dashboard", severity: str = "NOTE") -> dict:
    c = load_contract(contract_id)
    wf = c.setdefault("workflow", {})
    notes = wf.setdefault("reviewNotes", [])
    notes.append(
        {
            "ts": _now(),
            "author": author,
            "layer": layer,
            "severity": severity,
            "text": text.strip(),
        }
    )
    wf.setdefault("history", []).append(
        {"ts": _now(), "action": "review_note", "by": author, "layer": layer, "severity": severity}
    )
    return save_contract(contract_id, c)


def signoff_review(contract_id: str, *, track: str, action: str, by: str = "dashboard", note: str = "") -> dict:
    if track not in ("sr", "ar"):
        raise ValueError("track 须为 sr 或 ar")
    if action not in ("approve", "reject"):
        raise ValueError("action 须为 approve 或 reject")

    c = load_contract(contract_id)
    wf = c.setdefault("workflow", {})
    _ensure_reviews(wf)
    phase = wf.get("phase", "draft")
    slot = wf["reviews"][track]

    if track == "sr" and phase != "sr_review":
        raise ValueError(f"SR 评审签批仅在 sr_review 阶段；当前: {phase}")
    if track == "ar" and phase != "ar_review":
        raise ValueError(f"AR 评审签批仅在 ar_review 阶段；当前: {phase}")

    if action == "approve":
        check = check_review_deliverable(c, track)
        if not check.get("ok"):
            raise ValueError(
                f"不能空签：{check.get('hint') or check.get('state')} "
                f"(task={check.get('taskId', '—')})"
            )
        slot["deliverableRef"] = check.get("path")
        slot["verdict"] = check.get("verdict")

    slot["status"] = "approved" if action == "approve" else "rejected"
    slot["signedAt"] = _now()
    slot["signedBy"] = by
    slot["note"] = note.strip()

    wf.setdefault("history", []).append(
        {"ts": _now(), "action": f"signoff:{track}:{action}", "by": by, "note": note}
    )

    notify_result: dict[str, Any] | None = None
    if action == "approve":
        if track == "sr":
            wf["phase"] = "ar_review"
            wf["reviews"]["ar"]["status"] = "pending"
            wf["reviews"]["ar"]["signedAt"] = None
            wf["reviews"]["ar"]["signedBy"] = None
            notify_result = notify_review_task(c, "ar")
        # ar approve 不自动 baseline，需显式锁定
    else:
        if track == "sr":
            wf["phase"] = "in_review"
        else:
            wf["phase"] = "sr_review"
            wf["reviews"]["sr"]["status"] = "pending"

    saved = save_contract(contract_id, c)
    if notify_result:
        return {"contract": saved, "notify": notify_result}
    return saved


def transition_phase(contract_id: str, *, target: str, by: str = "dashboard", note: str = "") -> dict:
    if target not in WORKFLOW_PHASES:
        raise ValueError(f"invalid phase: {target}")
    c = load_contract(contract_id)
    wf = c.setdefault("workflow", {})
    _ensure_reviews(wf)
    current = wf.get("phase", "draft")
    allowed = TRANSITIONS.get(current, set())
    if target not in allowed:
        raise ValueError(f"不能从 {current} 转到 {target}；允许: {sorted(allowed)}")

    if target == "sr_review":
        sr = (c.get("ipd") or {}).get("sr") or {}
        if not sr.get("archLayers") and not sr.get("interfaces"):
            raise ValueError("提交 SR 评审前须填写 archLayers 与 interfaces（对齐 TR1 架构）")

    if target == "ar_review":
        if wf["reviews"]["sr"]["status"] != "approved":
            raise ValueError("须架构师先批准 SR 才能进入 AR 评审")

    if target == "baseline":
        gate = run_gate(contract_id)
        if not gate.get("ok"):
            raise ValueError(f"基线前闸门未过: {gate.get('violations') or gate.get('error')}")
        if wf["reviews"]["sr"]["status"] != "approved":
            raise ValueError("基线前须架构师批准 SR")
        if wf["reviews"]["ar"]["status"] != "approved":
            raise ValueError("基线前须系统工程师批准 AR")

    execute_result: dict[str, Any] | None = None
    if target == "executing":
        execute_result = _execute_contract(c)

    if target in ("sr_review", "ar_review", "in_review"):
        if target == "sr_review":
            wf["reviews"]["sr"]["status"] = "pending"
            wf["reviews"]["ar"]["status"] = "pending"
        if target == "in_review":
            wf["reviews"]["sr"]["status"] = "pending"
            wf["reviews"]["ar"]["status"] = "pending"

    wf["phase"] = target
    if target == "baseline":
        wf["baselinedAt"] = _now()
        c["status"] = "active"
    if target == "done":
        wf["completedAt"] = _now()

    notify_result: dict[str, Any] | None = None
    if target == "sr_review":
        notify_result = notify_review_task(c, "sr")

    hist = wf.setdefault("history", [])
    hist.append({"ts": _now(), "action": f"phase:{current}->{target}", "by": by, "note": note})
    saved = save_contract(contract_id, c)
    out = {"ok": True, "contract": contract_summary(saved), "phase": target, "previous": current}
    if notify_result is not None:
        out["notify"] = notify_result
    if execute_result is not None:
        out["execute"] = execute_result
    return out


def _execute_contract(c: dict) -> dict:
    wf = c.get("workflow") or {}
    issue_id = wf.get("issueId")
    results: dict[str, Any] = {}

    if issue_id:
        r = subprocess.run(
            [sys.executable, str(VC / "scripts" / "issue_flow.py"), "--redispatch", issue_id],
            cwd=str(VC),
            capture_output=True,
            text=True,
            timeout=120,
        )
        try:
            results["redispatch"] = json.loads(r.stdout or "{}")
        except json.JSONDecodeError:
            results["redispatch"] = {"ok": r.returncode == 0, "log": (r.stdout or r.stderr or "")[-500:]}

    r2 = subprocess.run(
        [sys.executable, str(VC / "scripts" / "ag_dispatch.py"), "--tick"],
        cwd=str(VC),
        capture_output=True,
        text=True,
        timeout=120,
    )
    try:
        results["tick"] = json.loads(r2.stdout or "{}")
    except json.JSONDecodeError:
        results["tick"] = {"ok": r2.returncode == 0, "log": (r2.stdout or r2.stderr or "")[-500:]}

    gate = run_gate(contract_id := c.get("contractId", ""))
    results["gate"] = gate
    return results


def contract_summary(c: dict) -> dict:
    ipd = c.get("ipd") or {}
    ar = ipd.get("ar") or {}
    components = ar.get("components") or ar.get("modules") or []
    wf = c.get("workflow") or {}
    _ensure_reviews(wf)
    return {
        "contractId": c.get("contractId"),
        "title": c.get("title"),
        "summary": c.get("summary"),
        "tier": c.get("tier"),
        "status": c.get("status"),
        "workflow": wf,
        "or": ipd.get("or"),
        "ft": ipd.get("ft"),
        "sr": ipd.get("sr"),
        "ar": {
            "arId": ar.get("arId"),
            "mapsToSr": ar.get("mapsToSr"),
            "archAnchor": ar.get("archAnchor"),
            "components": components,
            "forbidden": ar.get("forbidden"),
            "acceptanceCases": ar.get("acceptanceCases"),
        },
        "acceptance": c.get("acceptance"),
        "owner": c.get("owner"),
        "deliverables": {
            "sr": check_review_deliverable(c, "sr"),
            "ar": check_review_deliverable(c, "ar"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    p = argparse.ArgumentParser(description="任务契约 CLI")
    p.add_argument("--contract", required=True)
    p.add_argument("--transition", choices=WORKFLOW_PHASES)
    p.add_argument("--signoff", choices=["sr", "ar"])
    p.add_argument("--action", choices=["approve", "reject"])
    p.add_argument("--by", default="cli")
    p.add_argument("--note", default="")
    p.add_argument("--gate", action="store_true")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    if args.gate:
        out = run_gate(args.contract)
    elif args.signoff and args.action:
        raw = signoff_review(args.contract, track=args.signoff, action=args.action, by=args.by, note=args.note)
        out = {"ok": True, "contract": contract_summary(raw if isinstance(raw, dict) and raw.get("contractId") else load_contract(args.contract))}
        if isinstance(raw, dict) and raw.get("notify"):
            out["notify"] = raw["notify"]
    elif args.transition:
        out = transition_phase(args.contract, target=args.transition, by=args.by, note=args.note)
    else:
        out = contract_summary(load_contract(args.contract))

    print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else yaml.safe_dump(out, allow_unicode=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
