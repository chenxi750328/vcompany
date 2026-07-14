#!/usr/bin/env python3
"""总裁台单聊 · 身份契约门禁（默认静态）/ live E2E（--live|--http）。

默认 --gate：identity_probe_prompt + validate_identity_probe_output + l1BodySha256Prefix，
不依赖 openclaw_session_lib / president_submit。

live E2E（dashboard + journal）留给 C2：显式 --live 或 --http。

用法:
  python3 scripts/president-single-chat-gate.py --gate
  python3 scripts/president-single-chat-gate.py --live --gate
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

DASHBOARD = "http://127.0.0.1:18766"
PROXY_MODELS = "http://127.0.0.1:18793/v1/models"
JOURNAL = VC / "data" / ".president-journal.jsonl"
REPLIED = VC / "data" / ".president-dispatch-replied.jsonl"

ECHO_PROBE_BANNED = "president-single-chat-gate" + "-OK"
_RAW_JSON_MARKERS = ('"runId"', '"injectedWorkspaceFiles"', '"status":"accepted"')


def _now_tag() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _http_ok(url: str, *, timeout: float = 5.0) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200, f"status={resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except OSError as e:
        return False, str(e)[:120]


def _journal_line_count() -> int:
    if not JOURNAL.is_file():
        return 0
    return sum(1 for _ in JOURNAL.open(encoding="utf-8"))


def _read_journal_tail(after: int) -> list[dict]:
    if not JOURNAL.is_file():
        return []
    rows: list[dict] = []
    for i, line in enumerate(JOURNAL.read_text(encoding="utf-8").splitlines()):
        if i < after:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _is_readable_reply(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 8:
        return False
    if t.startswith("{") and any(m in t for m in _RAW_JSON_MARKERS):
        return False
    return True


def _count_replied(task_id: str) -> int:
    if not REPLIED.is_file():
        return 0
    n = 0
    for line in REPLIED.read_text(encoding="utf-8").splitlines():
        if task_id in line:
            n += 1
    return n


def run_static_gate() -> dict:
    """静态身份真验：不 dispatch、不假造 reply。"""
    from ag_identity_lib import (  # noqa: E402
        VP_L1_REL,
        identity_probe_prompt,
        l1_body_sha256_prefix,
        probe_prompt_has_echoed_answers,
        validate_identity_probe_output,
    )

    failures: list[str] = []
    report: dict = {"gate": "president-single-chat-gate", "mode": "static", "checks": []}

    src = (VC / "scripts" / "president-single-chat-gate.py").read_text(encoding="utf-8")
    has_sha = "l1BodySha256" in src
    no_echo = ECHO_PROBE_BANNED not in src
    has_probe_fn = "identity_probe_prompt" in src
    report["checks"].append({"id": "source_l1BodySha256", "ok": has_sha})
    report["checks"].append({"id": "source_no_echo_ok", "ok": no_echo})
    report["checks"].append({"id": "source_identity_probe_prompt", "ok": has_probe_fn})
    if not has_sha:
        failures.append("source missing l1BodySha256 (not v2)")
    if not no_echo:
        failures.append(f"source contains banned echo remnant {ECHO_PROBE_BANNED}")
    if not has_probe_fn:
        failures.append("source missing identity_probe_prompt")

    probe_member = "human-vp-cursor"
    vp_l1 = VP_L1_REL
    probe_id = f"president-single-chat-static-{_now_tag()}"
    probe = identity_probe_prompt(member_id=probe_member, task_id=probe_id)
    sha = l1_body_sha256_prefix(vp_l1)
    report["expectedL1"] = {"l1Path": vp_l1, "l1BodySha256Prefix": sha}

    no_leak = not probe_prompt_has_echoed_answers(probe, member_id=probe_member)
    report["checks"].append({"id": "probe_no_echo", "ok": no_leak})
    if not no_leak:
        failures.append("identity_probe_prompt leaks expected answers")

    has_prefix_field = "l1BodySha256Prefix" in probe
    report["checks"].append({"id": "probe_has_sha_field", "ok": has_prefix_field})
    if not has_prefix_field:
        failures.append("probe prompt missing l1BodySha256Prefix field")

    if not sha:
        failures.append(f"L1 file missing for sha check: {vp_l1}")
    else:
        sample = json.dumps(
            {
                "memberId": probe_member,
                "l1Path": vp_l1,
                "l1BodySha256Prefix": sha,
                "mode": "probe-readonly",
            },
            ensure_ascii=False,
        )
        ok, err = validate_identity_probe_output(
            sample,
            member_id=probe_member,
            l1_path=vp_l1,
        )
        report["checks"].append({"id": "validate_identity_probe_output", "ok": ok, "note": err or "ok"})
        if not ok:
            failures.append(err or "validate_identity_probe_output failed")

    report["ok"] = not failures
    report["failures"] = failures
    report["probe"] = probe
    return report


def run_live_gate(*, use_http: bool = False) -> dict:
    """live E2E：dashboard + president_submit + journal（C2 用）。"""
    failures: list[str] = []
    report: dict = {"gate": "president-single-chat-gate", "mode": "live", "checks": []}

    ok_dash, dash_note = _http_ok(f"{DASHBOARD}/api/president/messages?limit=1")
    report["checks"].append({"id": "dashboard", "ok": ok_dash, "note": dash_note})
    if not ok_dash:
        failures.append(f"dashboard unavailable: {dash_note}")

    ok_proxy, proxy_note = _http_ok(PROXY_MODELS)
    report["checks"].append({"id": "cursor_proxy", "ok": ok_proxy, "note": proxy_note})
    if not ok_proxy:
        failures.append(f"cursor proxy 18793 unavailable: {proxy_note}")

    from ag_identity_lib import (  # noqa: E402
        VP_L1_REL,
        identity_probe_prompt,
        l1_body_sha256_prefix,
        validate_identity_probe_output,
    )

    probe_id = f"president-single-chat-{_now_tag()}"
    probe = identity_probe_prompt(member_id="human-vp-cursor", task_id=probe_id)
    vp_l1 = VP_L1_REL
    report["expectedL1"] = {"l1Path": vp_l1, "l1BodySha256Prefix": l1_body_sha256_prefix(vp_l1)}
    journal_before = _journal_line_count()
    dispatch: dict

    if use_http and ok_dash:
        body = json.dumps(
            {
                "text": probe,
                "targetMemberId": "human-vp-cursor",
                "dispatchBackend": "cursor_proxy",
            },
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{DASHBOARD}/api/president/chat",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=95) as resp:
                dispatch = json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            dispatch = {"ok": False, "error": str(e)[:200]}
    else:
        from president_console_lib import president_submit  # noqa: E402

        out = president_submit(
            probe,
            target_member_id="human-vp-cursor",
            dispatch_backend="cursor_proxy",
        )
        dispatch = out.get("dispatch") or out

    report["dispatch"] = {
        "ok": dispatch.get("ok"),
        "mode": dispatch.get("mode"),
        "status": dispatch.get("status"),
        "taskId": dispatch.get("taskId"),
    }
    report["checks"].append({"id": "dispatch_ok", "ok": dispatch.get("ok") is True})
    if not dispatch.get("ok"):
        failures.append(f"dispatch failed: {dispatch.get('error') or dispatch.get('note')}")

    mode = str(dispatch.get("mode") or "")
    report["checks"].append({"id": "mode_proxy", "ok": mode == "president_cursor_proxy"})
    if mode != "president_cursor_proxy":
        failures.append(f"expected mode=president_cursor_proxy got {mode!r}")

    status = str(dispatch.get("status") or "")
    report["checks"].append({"id": "status_completed", "ok": status == "completed"})
    if status != "completed":
        failures.append(f"expected status=completed got {status!r}")

    task_id = str(dispatch.get("taskId") or "")
    if task_id:
        dup = _count_replied(task_id)
        report["checks"].append({"id": "no_duplicate_replied", "ok": dup <= 1, "count": dup})
        if dup > 1:
            failures.append(f"duplicate replied lock for {task_id}: {dup}")

    new_lines = _read_journal_tail(journal_before)
    reply_rows = [
        r
        for r in new_lines
        if r.get("kind") in ("openclaw_reply", "assistant", "vp_reply")
        or (r.get("role") not in ("president", "system") and r.get("type") == "message")
    ]
    readable = [r for r in reply_rows if _is_readable_reply(str(r.get("text") or ""))]
    report["journalNewLines"] = len(new_lines)
    report["readableReplies"] = len(readable)
    report["checks"].append({"id": "journal_readable", "ok": len(readable) >= 1})
    if not readable:
        failures.append("no readable AG reply in journal after dispatch")

    if readable:
        reply_text = str(readable[-1].get("text") or "")
        id_ok, id_err = validate_identity_probe_output(
            reply_text,
            member_id="human-vp-cursor",
            l1_path=vp_l1,
        )
        report["checks"].append({"id": "identity_probe", "ok": id_ok, "note": id_err or "ok"})
        if not id_ok:
            failures.append(id_err or "identity probe validation failed")

    report["ok"] = not failures
    report["failures"] = failures
    report["probe"] = probe
    report["evidence"] = str(JOURNAL.relative_to(VC))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="总裁台单聊身份契约（默认静态）/ live E2E")
    ap.add_argument("--gate", action="store_true", help="exit 1 on failure")
    ap.add_argument("--live", action="store_true", help="live dispatch + journal（C2 E2E）")
    ap.add_argument("--http", action="store_true", help="同 --live 且 POST via dashboard HTTP")
    args = ap.parse_args()

    if args.live or args.http:
        report = run_live_gate(use_http=args.http)
    else:
        report = run_static_gate()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
