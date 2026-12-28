#!/usr/bin/env python3
"""tools/session-index-incremental.py — 活跃会话增量索引（mem0 file 通道）

把编制表活跃会话的最近 N 轮 user/assistant 文本写成 markdown，
经 mem0 /file/put + cog /ingest 入库，逻辑键：session/<短id>/turn-<n>.md

验收相关：infra-health knowledge.session_slices_indexed = file/list?prefix=session/ 条数。

用法：
  python3 tools/session-index-incremental.py --dry-run
  python3 tools/session-index-incremental.py --limit-sessions 2
  python3 tools/session-index-incremental.py          # 默认真跑全部活跃会话
"""
from __future__ import annotations

import argparse
import base64
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASE = "/home/cx/dptest"
MEM0 = os.environ.get("MEM0_URL") or "http://127.0.0.1:8766"
COG = os.environ.get("COG_URL") or "http://127.0.0.1:8768"
# TSK-DEL-0589③(e)：调用方身份只认环境变量，缺失就是「不知道」，不许回落到某个人名。
# 这份身份会进 mem0 的 x-ag-id 与 run 摘要的 caller 两处 —— 回落等于替别人签字记账。
# 缺省分支由 main() 显式拒绝（E_CALLER_UNKNOWN, rc=2 环境不可用），不在这里猜。
CALLER = (os.environ.get("SESSION_INDEX_CALLER") or "").strip()
SESS_ROOT = os.path.expanduser(os.environ.get("DSH_SESSIONS") or "~/.dsh-02/sessions")
RT_PATH = os.path.join(BASE, "reviews-site/data/resourceboard-runtime.json")
ROSTER_PATH = os.path.join(BASE, "config/dispatch/roster.json")
STATE_PATH = os.path.join(BASE, "reports/session-index-state.json")
RUN_PATH = os.path.join(BASE, "reports/session-index-run.json")
DEFAULT_TURNS = 20

NOISE_PREFIXES = (
    "<system-reminder>",
    "Current runtime context.",
    "Time sampled while preparing turn",
)
NOISE_SOURCE_KINDS = {"runtime-context", "system-reminder"}


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def http_json(method: str, url: str, body: dict | None = None, timeout: int = 180) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "content-type": "application/json",
            "x-ag-id": CALLER,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code} {url}: {err}") from e


def short_id(session_id: str) -> str:
    s = session_id.replace("session-", "")
    return s[:8]


def normalize_sid(session_id: str) -> str:
    s = str(session_id or "").strip()
    if not s:
        return ""
    return s if s.startswith("session-") else f"session-{s}"


def active_sessions() -> list[dict]:
    """编制表活跃会话：优先 resourceboard-runtime seats.*.session_id，否则 roster.ags。"""
    out: list[dict] = []
    seen: set[str] = set()

    rt = load_json(RT_PATH, {})
    seats = rt.get("seats") or {}
    if isinstance(seats, dict) and seats:
        for seat, info in seats.items():
            sid = normalize_sid((info or {}).get("session_id") or "")
            if not sid or sid in seen:
                continue
            seen.add(sid)
            out.append({"seat": seat, "session_id": sid, "source": "resourceboard-runtime"})

    if out:
        return out

    roster = load_json(ROSTER_PATH, {})
    for ag in roster.get("ags") or []:
        if not isinstance(ag, dict):
            continue
        sid = normalize_sid(ag.get("session_id") or "")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        out.append({
            "seat": ag.get("id") or ag.get("name") or "unknown",
            "session_id": sid,
            "source": "roster",
        })
    return out


def resolve_session_path(session_id: str) -> str | None:
    sid = normalize_sid(session_id)
    hits = sorted(glob.glob(os.path.join(SESS_ROOT, "*", sid, "session.v4.jsonl.zstd")))
    if hits:
        return hits[0]
    # plain jsonl fallback
    hits = sorted(glob.glob(os.path.join(SESS_ROOT, "*", sid, "session.v4.jsonl")))
    return hits[0] if hits else None


def decompress_lines(path: str) -> list[str]:
    if path.endswith(".zstd"):
        r = subprocess.run(
            ["zstd", "-dc", "--", path],
            capture_output=True,
            timeout=300,
        )
        if r.returncode != 0:
            err = r.stderr.decode("utf-8", "replace")[:200]
            raise RuntimeError(f"zstd failed: {err}")
        raw = r.stdout.decode("utf-8", "replace")
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = f.read()
    return raw.splitlines()


def extract_text(event: dict) -> str:
    d = event.get("data") or {}
    content = d.get("content")
    if content is None:
        msg = d.get("message") or {}
        content = msg.get("content")
    text = ""
    if isinstance(content, list):
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                text += c.get("text") or ""
            elif isinstance(c, str):
                text += c
    elif isinstance(content, str):
        text = content
    return text


def is_noise(event: dict, text: str) -> bool:
    d = event.get("data") or {}
    src = d.get("source") or {}
    kind = str(src.get("kind") or "")
    if kind in NOISE_SOURCE_KINDS:
        return True
    s = text.lstrip()
    if not s:
        return True
    for p in NOISE_PREFIXES:
        if s.startswith(p):
            return True
    # injected skill / AGENTS dumps often arrive as system-reminder blocks mid-turn
    if "<system-reminder>" in s[:200]:
        return True
    return False


def parse_turns(lines: list[str]) -> dict[int, dict]:
    """按 turn/start 归组；无 turn 标记时用伪 turn（每条真实消息独立递增）。"""
    turns: dict[int, dict] = {}
    cur: int | None = None
    pseudo = 0

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        t = str(o.get("type") or "")
        if t == "turn/start":
            cur = int((o.get("data") or {}).get("turn") or 0) or None
            if cur is not None and cur not in turns:
                turns[cur] = {"turn": cur, "messages": [], "seqs": []}
            continue
        if t not in ("user/message", "assistant/message"):
            continue
        text = extract_text(o)
        if is_noise(o, text):
            continue
        role = "user" if t.startswith("user") else "assistant"
        # assistant may nest under data.message
        d = o.get("data") or {}
        if not role:
            role = (d.get("role") or (d.get("message") or {}).get("role") or "unknown")
        if cur is None:
            pseudo += 1
            cur = pseudo
            turns.setdefault(cur, {"turn": cur, "messages": [], "seqs": []})
        turns.setdefault(cur, {"turn": cur, "messages": [], "seqs": []})
        turns[cur]["messages"].append({"role": role, "text": text, "seq": o.get("seq")})
        if o.get("seq") is not None:
            turns[cur]["seqs"].append(o.get("seq"))
    # drop empty
    return {k: v for k, v in turns.items() if v.get("messages")}


def _clip_text(text: str) -> str:
    text = (text or "").rstrip()
    if len(text) > 12000:
        return text[:12000] + "\n\n…(truncated)"
    return text


def render_markdown(seat: str, session_id: str, turn_no: int, messages: list[dict]) -> str:
    lines = [
        f"# session turn {turn_no}",
        "",
        f"- seat: `{seat}`",
        f"- session: `{session_id}`",
        f"- turn: {turn_no}",
        f"- indexed_at: {now_iso()}",
        "",
    ]
    for m in messages:
        role = m.get("role") or "unknown"
        text = _clip_text(m.get("text") or "")
        lines.append(f"## {role}")
        lines.append("")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def turn_stable_hash(seat: str, session_id: str, turn_no: int, messages: list[dict]) -> str:
    """幂等哈希：不含 indexed_at，避免每次重跑都当作新内容。"""
    payload = {
        "seat": seat,
        "session_id": session_id,
        "turn": turn_no,
        "messages": [
            {"role": m.get("role"), "seq": m.get("seq"), "text": _clip_text(m.get("text") or "")}
            for m in messages
        ],
    }
    return content_hash(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def file_put(key: str, content: str, dry: bool) -> dict:
    if dry:
        return {"key": key, "size": len(content.encode("utf-8")), "dry_run": True}
    body = {
        "content": content,
        "content_type": "text/markdown",
        "key": key,
        "scope": "seat",
        "metadata": {"source": "session-index-incremental"},
    }
    return http_json("POST", f"{MEM0}/file/put", body, timeout=180)


def file_ingest(file_id: str | None, key: str, content: str, dry: bool) -> dict:
    if dry:
        return {"path": key, "chunks": 0, "written": 0, "dry_run": True}
    if file_id:
        return http_json("POST", f"{COG}/ingest", {"id": file_id, "scope": "seat"}, timeout=300)
    return http_json(
        "POST",
        f"{COG}/ingest",
        {"content": content, "name": key, "scope": "seat"},
        timeout=300,
    )


def index_session(
    seat: str,
    session_id: str,
    turns_n: int,
    dry: bool,
    state: dict,
) -> dict:
    path = resolve_session_path(session_id)
    result = {
        "seat": seat,
        "session_id": session_id,
        "short_id": short_id(session_id),
        "path": path,
        "status": "ok",
        "turns_found": 0,
        "turns_selected": 0,
        "put": 0,
        "ingest": 0,
        "skipped": 0,
        "errors": [],
    }
    if not path:
        result["status"] = "missing"
        result["errors"].append("session file not found")
        return result

    st = os.stat(path)
    sess_state = (state.setdefault("sessions", {})).setdefault(session_id, {})
    prev_mtime = sess_state.get("mtime")
    prev_size = sess_state.get("size")
    hashes: dict[str, str] = dict(sess_state.get("content_hashes") or {})
    prev_indexed = list(sess_state.get("indexed_turns") or [])

    # unchanged file + already indexed enough turns → skip before zstd
    if (
        prev_mtime == st.st_mtime
        and prev_size == st.st_size
        and hashes
        and prev_indexed
    ):
        result["status"] = "unchanged"
        result["turns_found"] = int(sess_state.get("turns_found") or len(prev_indexed))
        result["turns_selected"] = min(turns_n, len(prev_indexed)) if turns_n > 0 else len(prev_indexed)
        result["skipped"] = result["turns_selected"]
        return result

    try:
        lines = decompress_lines(path)
        turns = parse_turns(lines)
    except Exception as e:  # noqa: BLE001
        result["status"] = "error"
        result["errors"].append(str(e)[:200])
        return result

    turn_nos = sorted(turns.keys())
    result["turns_found"] = len(turn_nos)
    selected = turn_nos[-turns_n:] if turns_n > 0 else turn_nos
    result["turns_selected"] = len(selected)

    sid_short = short_id(session_id)
    for n in selected:
        msgs = turns[n]["messages"]
        h = turn_stable_hash(seat, session_id, n, msgs)
        key = f"session/{sid_short}/turn-{n}.md"
        if hashes.get(str(n)) == h:
            result["skipped"] += 1
            continue
        md = render_markdown(seat, session_id, n, msgs)
        try:
            put_r = file_put(key, md, dry=dry)
            result["put"] += 1
            fid = put_r.get("id")
            ing_r = file_ingest(fid, key, md, dry=dry)
            result["ingest"] += 1
            if not dry:
                hashes[str(n)] = h
            _ = ing_r  # silence lint
        except Exception as e:  # noqa: BLE001
            result["errors"].append(f"turn-{n}: {str(e)[:160]}")
            result["status"] = "partial"

    if not dry:
        sess_state.update({
            "seat": seat,
            "short_id": sid_short,
            "path": path,
            "mtime": st.st_mtime,
            "size": st.st_size,
            "turns_found": len(turn_nos),
            "last_turn": selected[-1] if selected else sess_state.get("last_turn"),
            "indexed_turns": sorted({int(x) for x in hashes.keys()}),
            "content_hashes": hashes,
            "updated_at": now_iso(),
        })
    return result


def list_session_items(limit: int = 2000) -> list[dict]:
    q = f"{MEM0}/file/list?prefix={urllib.parse.quote('session/')}&limit={limit}"
    r = http_json("GET", q, None, timeout=60)
    return list(r.get("items") or [])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="增量索引编制表活跃会话到 mem0 session/ 前缀")
    ap.add_argument("--dry-run", action="store_true", help="只解析/计划，不 put/ingest，不改 state")
    ap.add_argument("--limit-sessions", type=int, default=0, help="最多处理 N 个会话（0=全部）")
    ap.add_argument("--turns", type=int, default=DEFAULT_TURNS, help=f"每会话最近 N 轮（默认 {DEFAULT_TURNS}）")
    ap.add_argument("--seat", default="", help="只索引指定 seat id")
    args = ap.parse_args(argv)

    if not CALLER:
        # rc=2 = 环境不可用（判不了），不是「跑通了没事」。绝不退回某个人名。
        print("E_CALLER_UNKNOWN: 未设置 SESSION_INDEX_CALLER —— 调用方身份未知。",
              file=sys.stderr)
        print("  该身份会写进 mem0 的 x-ag-id（http_json）与 run 摘要里的 caller；"
              "缺省填一个固定人名 = 替别人记账。", file=sys.stderr)
        print("  请显式注入后再跑：SESSION_INDEX_CALLER=<ag_id> python3 " + __file__,
              file=sys.stderr)
        return 2

    sessions = active_sessions()
    if args.seat:
        sessions = [s for s in sessions if s["seat"] == args.seat]
    if args.limit_sessions and args.limit_sessions > 0:
        sessions = sessions[: args.limit_sessions]

    state = load_json(STATE_PATH, {"sessions": {}})
    started = now_iso()
    t0 = time.time()
    results = []
    for s in sessions:
        print(f"[index] seat={s['seat']} session={s['session_id']} source={s['source']}", flush=True)
        r = index_session(s["seat"], s["session_id"], args.turns, args.dry_run, state)
        results.append(r)
        print(
            f"  -> status={r['status']} found={r['turns_found']} selected={r['turns_selected']} "
            f"put={r['put']} ingest={r['ingest']} skipped={r['skipped']} errs={len(r['errors'])}",
            flush=True,
        )
        if r["errors"]:
            for e in r["errors"][:3]:
                print(f"     ! {e}", flush=True)

    if not args.dry_run:
        state["updated_at"] = now_iso()
        save_json(STATE_PATH, state)

    items = []
    items_err = None
    try:
        items = list_session_items()
    except Exception as e:  # noqa: BLE001
        items_err = str(e)[:200]

    summary = {
        "started_at": started,
        "finished_at": now_iso(),
        "elapsed_sec": round(time.time() - t0, 2),
        "dry_run": bool(args.dry_run),
        "turns_per_session": args.turns,
        "sessions_planned": len(sessions),
        "put_total": sum(r["put"] for r in results),
        "ingest_total": sum(r["ingest"] for r in results),
        "skipped_total": sum(r["skipped"] for r in results),
        "error_total": sum(len(r["errors"]) for r in results),
        "session_items": len(items),
        "session_items_error": items_err,
        "sample_keys": [x.get("key") for x in items[:8]],
        "results": results,
        "state_path": STATE_PATH,
        "caller": CALLER,
    }
    save_json(RUN_PATH, summary)

    print("==== summary ====", flush=True)
    print(json.dumps({
        "dry_run": summary["dry_run"],
        "sessions": summary["sessions_planned"],
        "put_total": summary["put_total"],
        "ingest_total": summary["ingest_total"],
        "skipped_total": summary["skipped_total"],
        "error_total": summary["error_total"],
        "session_items": summary["session_items"],
        "sample_keys": summary["sample_keys"],
        "report": RUN_PATH,
    }, ensure_ascii=False, indent=2), flush=True)

    # hard acceptance for real run: items > 0 and no catastrophic failure
    if args.dry_run:
        return 0 if summary["sessions_planned"] > 0 else 2
    if summary["session_items"] <= 0:
        return 3
    if summary["put_total"] == 0 and summary["skipped_total"] == 0 and summary["error_total"]:
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
