#!/usr/bin/env python3
"""Plan ↔ vcompany 工单对齐：快照、核对、门禁 FAIL 时回退 todo。

用法:
  python3 scripts/cursor-plan-wo-sync.py --audit
  python3 scripts/cursor-plan-wo-sync.py --reconcile     # 默认：回退假绿 + 写快照
  python3 scripts/cursor-plan-wo-sync.py --plan NAME
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

VC = Path("/home/cx/vcompany")
REGISTRY = VC / "data" / "cursor-plan-wo-registry.json"
ACTIVE_WO = VC / "data" / "cursor-active-work-order.json"
LOG_SCRIPT = VC / "scripts" / "cursor_agent_log.py"
SNAPSHOT_BEGIN = "<!-- vc-wo-snapshot:begin -->"
SNAPSHOT_END = "<!-- vc-wo-snapshot:end -->"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _split_plan(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta = yaml.safe_load(parts[1]) or {}
    return meta, parts[2]


def _join_plan(meta: dict, body: str) -> str:
    fm = yaml.safe_dump(meta, allow_unicode=True, default_flow_style=False, sort_keys=False).rstrip()
    return f"---\n{fm}---{body}"


def _todo_summary(todos: list[dict]) -> dict:
    total = len(todos)
    done = sum(1 for t in todos if t.get("status") == "completed")
    pending = [t.get("id") for t in todos if t.get("status") != "completed"]
    return {"total": total, "completed": done, "allDone": total > 0 and done == total, "pending": pending}


def _verification_index(wo_id: str) -> dict[str, dict]:
    contract = _load_json(VC / "data" / "work-orders" / f"{wo_id}.json")
    return {v["id"]: v for v in contract.get("verification") or [] if v.get("id")}


def _resolve_verify_ok(wo_id: str | None, verify_id: str, reg: dict) -> dict:
    """合并 executionState、e2e report、人工验未跑。"""
    row: dict[str, Any] = {"id": verify_id, "ok": None, "source": None, "note": ""}
    if not wo_id:
        return row

    state = _load_json(VC / "data" / "wo-agent-execution-state" / f"{wo_id}.json")
    lv = (state.get("lastVerify") or {}).get(verify_id)
    if lv is not None:
        row.update(ok=lv.get("ok"), source="executionState", note=lv.get("note") or lv.get("probeRoute") or "")
        if row["ok"] is not None:
            return row

    e2e_path = VC / str(reg.get("e2eReport") or "")
    e2e = _load_json(e2e_path)
    er = (e2e.get("results") or {}).get(verify_id)
    if er is not None:
        row.update(ok=er.get("ok"), source="e2eReport", note=er.get("failReason") or er.get("probeRoute") or "")
        return row

    vdef = _verification_index(wo_id).get(verify_id) or {}
    if vdef.get("command") is None:
        row.update(ok=None, source="manual", note="人工验，无 lastVerify")
    else:
        row.update(ok=None, source="unrun", note="门禁未写入 lastVerify")
    return row


def _verify_ids_for_todo(todo_id: str, binding: dict) -> list[str]:
    tv = binding.get("todoVerify") or {}
    raw = tv.get(todo_id)
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    return [str(raw)]


def _local_ok(cmd: str, *, cwd: Path) -> tuple[bool, str]:
    if not cmd:
        return False, "empty command"
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=60)
        ok = r.returncode == 0
        note = (r.stderr or r.stdout or "").strip()[:200]
        return ok, note or f"exit {r.returncode}"
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except OSError as e:
        return False, str(e)


def _todo_should_complete(
    todo_id: str,
    binding: dict,
    wo_id: str | None,
    reg: dict,
) -> tuple[bool, str]:
    verify_ids = _verify_ids_for_todo(todo_id, binding)
    local_cmd = (binding.get("todoLocal") or {}).get(todo_id)

    if verify_ids:
        for vid in verify_ids:
            st = _resolve_verify_ok(wo_id, vid, reg)
            if st.get("ok") is not True:
                reason = f"{vid}:{'FAIL' if st.get('ok') is False else 'UNVERIFIED'} ({st.get('note') or st.get('source')})"
                return False, reason
        return True, f"verify PASS: {','.join(verify_ids)}"

    if local_cmd:
        ok, note = _local_ok(local_cmd, cwd=VC if wo_id else Path("/home/cx/vcompany"))
        if not ok and todo_id in ("pr4-6-remainder", "branch-reconcile"):
            ok_git, _ = _local_ok("[ -z \"$(git status --porcelain)\" ]", cwd=Path("/home/cx/vcompany"))
            if not ok_git:
                return False, f"local FAIL: working tree dirty ({note})"
            return True, "git clean"
        return ok, f"local: {note}" if ok else f"local FAIL: {note}"

    return True, "no gate mapped (unchanged)"


def reconcile_plan_todos(meta: dict, binding: dict, reg: dict) -> list[dict]:
    wo_id = binding.get("woId")
    changes: list[dict] = []
    todos = meta.get("todos") or []
    for todo in todos:
        tid = todo.get("id") or ""
        prev = todo.get("status")
        if wo_id:
            todo.setdefault("woId", wo_id)
        vids = _verify_ids_for_todo(tid, binding)
        if len(vids) == 1:
            todo.setdefault("verifyId", vids[0])
        elif len(vids) > 1:
            todo.setdefault("verifyIds", vids)

        should, reason = _todo_should_complete(tid, binding, wo_id, reg)
        new_status = "completed" if should else "pending"
        if prev == "completed" and new_status == "pending":
            changes.append({"id": tid, "from": prev, "to": new_status, "reason": reason})
            todo["status"] = "pending"
        elif prev != "completed" and new_status == "completed" and (vids or (binding.get("todoLocal") or {}).get(tid)):
            changes.append({"id": tid, "from": prev, "to": new_status, "reason": reason})
            todo["status"] = "completed"
        elif prev is None:
            todo["status"] = new_status
    meta["todos"] = todos
    return changes


def _wo_snapshot(wo_id: str | None, binding: dict, reg: dict) -> dict:
    if not wo_id:
        return {"woId": None, "syncedAt": _now(), "verifyFocus": [], "bindingNote": binding.get("note")}
    contract = _load_json(VC / "data" / "work-orders" / f"{wo_id}.json")
    state = _load_json(VC / "data" / "wo-agent-execution-state" / f"{wo_id}.json")
    active = _load_json(ACTIVE_WO)
    focus = binding.get("verifyFocus") or []
    verify_rows = [_resolve_verify_ok(wo_id, vid, reg) for vid in focus]
    issue_id = binding.get("issueId")
    issue = _load_json(VC / "data" / "issues" / f"{issue_id}.json") if issue_id else {}
    return {
        "woId": wo_id,
        "contractStatus": contract.get("status"),
        "progressNote": contract.get("progressNote") or state.get("progressNote"),
        "executionUpdatedAt": state.get("updatedAt"),
        "progressFingerprint": state.get("progressFingerprint"),
        "activeWo": active.get("woId") == wo_id,
        "cursorActiveStatus": active.get("status") if active.get("woId") == wo_id else None,
        "verifyFocus": verify_rows,
        "issueId": issue_id,
        "issueStatus": issue.get("status") if issue_id else None,
        "bindingNote": binding.get("note"),
        "syncedAt": _now(),
    }


def _render_snapshot_md(snap: dict, todo: dict, downgrades: list[dict]) -> str:
    lines = [
        SNAPSHOT_BEGIN,
        "## 工单快照（机读 · `cursor-plan-wo-sync.py --reconcile` 刷新，勿手改）",
        "",
        f"> 同步时间：`{snap['syncedAt']}`",
        "",
        "| 项 | 值 |",
        "|----|-----|",
    ]
    if snap.get("woId"):
        lines.append(f"| **工单** | `{snap['woId']}` · contract `{snap.get('contractStatus')}` |")
        lines.append(
            f"| **Cursor 激活** | {'是 · ' + str(snap.get('cursorActiveStatus') or '') if snap.get('activeWo') else '否'} |"
        )
        lines.append(f"| **executionState** | `{snap.get('progressFingerprint') or '—'}` |")
        lines.append(f"| **进度说明** | {snap.get('progressNote') or '—'} |")
    else:
        lines.append(f"| **绑定** | 无 WO · {snap.get('bindingNote') or 'local 门禁'} |")
    if snap.get("issueId"):
        lines.append(f"| **ISSUE** | `{snap['issueId']}` · `{snap.get('issueStatus') or '—'}` |")
    lines.append(
        f"| **Plan todos** | {todo['completed']}/{todo['total']} completed"
        + (" · 全绿" if todo["allDone"] else f" · pending: `{', '.join(todo['pending'])}`")
        + " |"
    )
    if downgrades:
        lines.extend(["", "### 本次回退（假绿纠正）", ""])
        for d in downgrades:
            lines.append(f"- `{d['id']}`: {d['reason']}")
    if snap.get("verifyFocus"):
        lines.extend(["", "### 关注门禁", "", "| id | ok | source | note |", "|----|----|--------|------|"])
        for v in snap["verifyFocus"]:
            ok = v.get("ok")
            mark = "PASS" if ok is True else ("FAIL" if ok is False else "—")
            lines.append(f"| {v['id']} | {mark} | {v.get('source') or '—'} | {v.get('note') or ''} |")
    lines.extend(["", SNAPSHOT_END, ""])
    return "\n".join(lines)


def _inject_snapshot(body: str, block: str) -> str:
    pattern = re.compile(re.escape(SNAPSHOT_BEGIN) + r".*?" + re.escape(SNAPSHOT_END) + r"\n?", re.S)
    if pattern.search(body):
        return pattern.sub(block.rstrip() + "\n", body, count=1)
    m = re.search(r"^(# .+\n)", body, re.M)
    if m:
        return body[: m.end()] + "\n" + block + body[m.end() :]
    return block + body


def _agent_log(kind: str, action: str, evidence: str, exit_code: int = 0) -> None:
    if not LOG_SCRIPT.is_file():
        return
    subprocess.run(
        [sys.executable, str(LOG_SCRIPT), kind, action, evidence, str(exit_code)],
        cwd=VC,
        check=False,
    )


def sync_plan(plan_path: Path, binding: dict, reg: dict, *, reconcile: bool = False, dry_run: bool = False) -> dict:
    text = plan_path.read_text(encoding="utf-8")
    meta, body = _split_plan(text)
    downgrades: list[dict] = []
    if reconcile:
        downgrades = reconcile_plan_todos(meta, binding, reg)
    todo = _todo_summary(meta.get("todos") or [])
    snap = _wo_snapshot(binding.get("woId"), binding, reg)
    block = _render_snapshot_md(snap, todo, downgrades)
    new_body = _inject_snapshot(body, block)
    new_text = _join_plan(meta, new_body) if meta else new_body
    if not dry_run and new_text != text:
        plan_path.write_text(new_text, encoding="utf-8")
    return {"plan": plan_path.name, "todo": todo, "downgrades": downgrades, "snapshot": snap}


def audit_all_plans(plans_dir: Path, bindings: dict, reg: dict) -> list[dict]:
    rows = []
    for fp in sorted(plans_dir.glob("*.plan.md")):
        meta, _ = _split_plan(fp.read_text(encoding="utf-8"))
        binding = bindings.get(fp.name) or {}
        todos = meta.get("todos") or []
        row = {"file": fp.name, "name": meta.get("name"), **_todo_summary(todos)}
        false_green = []
        for t in todos:
            if t.get("status") != "completed":
                continue
            ok, reason = _todo_should_complete(t.get("id") or "", binding, binding.get("woId"), reg)
            if not ok:
                false_green.append({"id": t.get("id"), "reason": reason})
        row["falseGreen"] = false_green
        rows.append(row)
    return rows


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--plan", help="plan 文件名")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--reconcile", action="store_true", help="回退假绿并写快照（默认开启）")
    p.add_argument("--no-reconcile", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    reconcile = not args.no_reconcile and (args.reconcile or not args.audit)

    reg = _load_json(REGISTRY)
    plans_dir = Path(reg.get("plansDir") or "/home/cx/.cursor/plans")
    bindings: dict = reg.get("bindings") or {}

    if args.audit:
        print(json.dumps({"plans": audit_all_plans(plans_dir, bindings, reg)}, ensure_ascii=False, indent=2))
        return 0

    targets = list(bindings.items())
    if args.plan:
        if args.plan not in bindings:
            print(f"no binding for {args.plan}", file=sys.stderr)
            return 1
        targets = [(args.plan, bindings[args.plan])]

    out = []
    all_downgrades: list[dict] = []
    for name, binding in targets:
        fp = plans_dir / name
        if not fp.is_file():
            out.append({"plan": name, "error": "missing"})
            continue
        result = sync_plan(fp, binding, reg, reconcile=reconcile, dry_run=args.dry_run)
        out.append(result)
        for d in result.get("downgrades") or []:
            all_downgrades.append({"plan": name, **d})

    if reconcile and all_downgrades and not args.dry_run:
        ev = json.dumps(all_downgrades, ensure_ascii=False)[:500]
        _agent_log("verify", "plan-reconcile-downgrade", ev, 0)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
