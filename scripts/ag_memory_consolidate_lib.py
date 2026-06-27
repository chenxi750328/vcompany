#!/usr/bin/env python3
"""AG IDE 初始化 · agent-transcripts 增量整理进叙事记忆（全 AG · 免工单）。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

VC = Path("/home/cx/vcompany")
AF = Path("/home/cx/agentfuture")
REGISTRY_PATH = VC / "data/ag-memory-consolidate-registry.json"
IDENTITY_PATH = Path("/home/cx/.cursor/current_identity.txt")

_NOISE_USER = re.compile(
    r"^(HEARTBEAT_OK|Briefly inform the user|【开工打卡】|Write a dream diary)",
    re.I,
)
_USER_Q = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.S)
_TS = re.compile(r"<timestamp>([^<]+)</timestamp>")


def load_registry() -> dict:
    if REGISTRY_PATH.is_file():
        try:
            return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"defaults": {}, "members": {}, "transcriptDir": str(IDENTITY_PATH.parent / "projects")}


def read_current_identity() -> str:
    if IDENTITY_PATH.is_file():
        line = IDENTITY_PATH.read_text(encoding="utf-8").strip().splitlines()
        if line:
            return line[0].strip()
    return ""


def resolve_member_id(hint: str | None = None) -> tuple[str, dict]:
    """Return (member_id, profile dict)."""
    reg = load_registry()
    members = reg.get("members") or {}

    def _match(text: str) -> str | None:
        t = text.strip()
        if not t:
            return None
        if t in members:
            return t
        tl = t.lower()
        for mid, prof in members.items():
            if mid.lower() == tl:
                return mid
            if prof.get("displayName") == t:
                return mid
            for kw in prof.get("matchKeywords") or []:
                if kw.lower() in tl or tl in kw.lower():
                    return mid
        return None

    if hint:
        mid = _match(hint)
        if mid:
            return mid, members[mid]

    ident = read_current_identity()
    mid = _match(ident)
    if mid:
        return mid, members[mid]

    # 动态：中文名 → shared_rag 镜像
    if ident and re.search(r"[\u4e00-\u9fff]", ident):
        name = re.sub(r"-?(VP|AG).*", "", ident, flags=re.I).strip() or ident
        dyn_id = f"dyn-{name}"
        prof = {
            "displayName": name,
            "matchKeywords": [name, f"恢复记忆_{name}"],
            "recentMemory": str(AF / "shared_rag/private" / name / "近期记忆.md"),
            "recentTitle": f"{name} · 近期记忆",
            "statePath": str(AF / "shared_rag/private" / name / ".memory-consolidate-state.json"),
            "recoveryDoc": str(AF / "docs" / f"恢复记忆_{name}.md"),
            "scope": "session",
        }
        return dyn_id, prof

    return "human-vp", members.get("human-vp", {})


def member_id_from_bridge_channel(channel: str) -> str | None:
    reg = load_registry()
    return (reg.get("channelMap") or {}).get(channel)


def build_member_cfg(member_id: str | None = None, profile: dict | None = None) -> dict:
    reg = load_registry()
    defaults = reg.get("defaults") or {}
    members = reg.get("members") or {}
    if profile is None:
        if member_id and member_id in members:
            mid = member_id
            profile = members[mid]
        else:
            mid, profile = resolve_member_id(member_id)
    else:
        mid = member_id or profile.get("displayName") or "unknown"
    vp_cfg = {}
    vp_path = VC / "data/vp-cerebellum-config.json"
    if member_id == "human-vp" and vp_path.is_file():
        try:
            vp_cfg = json.loads(vp_path.read_text(encoding="utf-8")).get("memory_consolidate") or {}
        except json.JSONDecodeError:
            pass

    cfg: dict[str, Any] = {
        "member_id": member_id,
        "display_name": profile.get("displayName") or member_id,
        "enabled": defaults.get("enabled", True),
        "interval_sec": defaults.get("intervalSec", 14400),
        "session_start_always": defaults.get("sessionStartAlways", True),
        "transcript_dir": reg.get("transcriptDir") or str(IDENTITY_PATH.parent / "projects/home-cx/agent-transcripts"),
        "primary_transcript_id": profile.get("primaryTranscriptId") or "",
        "state_path": profile.get("statePath") or "",
        "last_report_path": profile.get("lastReportPath") or "",
        "recent_memory_path": profile.get("recentMemory") or "",
        "recent_title": profile.get("recentTitle") or "近期记忆",
        "daily_memory_dir": profile.get("dailyMemoryDir") or defaults.get("dailyMemoryDir") or str(AF / "memory"),
        "recovery_doc": profile.get("recoveryDoc") or "",
        "max_transcripts_scan": defaults.get("maxTranscriptsScan", 8),
        "max_new_entries_per_run": defaults.get("maxNewEntriesPerRun", 40),
        "max_new_entries_first_run": defaults.get("maxNewEntriesFirstRun", 120),
        "min_user_chars": defaults.get("minUserChars", 15),
        "min_assistant_chars": defaults.get("minAssistantChars", 80),
        "seen_hash_cap": defaults.get("seenHashCap", 800),
        "scope": profile.get("scope") or defaults.get("scope") or "session",
        "match_keywords": profile.get("matchKeywords") or [],
    }
    cfg.update({k: v for k, v in vp_cfg.items() if v is not None and k != "_comment"})
    return cfg


def load_cerebellum_config() -> dict:
    p = VC / "data/vp-cerebellum-config.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def memory_consolidate_cfg(member_id: str | None = None) -> dict:
    mid, prof = resolve_member_id(member_id)
    return build_member_cfg(mid, prof)


def _load_state(path: Path) -> dict:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"files": {}, "seen_hashes": [], "last_run_at": None}


def _save_state(path: Path, state: dict, cap: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sh = state.get("seen_hashes") or []
    if len(sh) > cap:
        state["seen_hashes"] = sh[-cap:]
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _norm_hash(text: str) -> str:
    t = re.sub(r"\s+", " ", text.strip())[:240]
    return hashlib.sha256(t.encode("utf-8")).hexdigest()[:16]


def _parse_date_from_ts(ts: str | None) -> str:
    if not ts:
        return datetime.now().astimezone().strftime("%Y-%m-%d")
    m = re.search(r"(\d{4}-\d{2}-\d{2})", ts)
    if m:
        return m.group(1)
    part = ts.split("(")[0].strip().rstrip(",")
    for fmt in ("%A, %b %d, %Y", "%A, %B %d, %Y"):
        try:
            return datetime.strptime(part, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return datetime.now().astimezone().strftime("%Y-%m-%d")


def _is_noise(text: str, role: str, min_user: int, min_asst: int) -> bool:
    t = text.strip()
    if not t or t == "[REDACTED]":
        return True
    if role == "user":
        if _NOISE_USER.match(t):
            return True
        if len(t) < min_user:
            return True
    elif len(t) < min_asst:
        return True
    return False


def _entry_matches_member(text: str, cfg: dict) -> bool:
    scope = cfg.get("scope") or "session"
    if scope in ("all", "session"):
        return True
    kws = cfg.get("match_keywords") or []
    if not kws:
        return True
    tl = text.lower()
    return any(kw.lower() in tl for kw in kws)


def _extract_entries_from_line(obj: dict, *, cfg: dict) -> list[dict]:
    role = obj.get("role") or ""
    if role not in ("user", "assistant"):
        return []
    min_user = int(cfg.get("min_user_chars") or 15)
    min_asst = int(cfg.get("min_assistant_chars") or 80)
    out: list[dict] = []
    msg = obj.get("message") or {}
    ts_hint = None
    for block in msg.get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "text":
            continue
        raw = block.get("text") or ""
        mts = _TS.search(raw)
        if mts:
            ts_hint = mts.group(1).strip()
        body = raw
        if role == "user":
            mq = _USER_Q.search(raw)
            body = mq.group(1).strip() if mq else raw.strip()
        if _is_noise(body, role, min_user, min_asst):
            continue
        if not _entry_matches_member(body, cfg):
            continue
        out.append(
            {
                "role": role,
                "text": body[:2000],
                "ts_hint": ts_hint,
                "date": _parse_date_from_ts(ts_hint),
            }
        )
    return out


def _transcript_candidates(cfg: dict) -> list[Path]:
    tdir = Path(cfg["transcript_dir"])
    if not tdir.is_dir():
        return []
    all_files = sorted(tdir.glob("*/*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True)
    files: list[Path] = []
    primary = cfg.get("primary_transcript_id") or ""
    if primary:
        for p in all_files:
            if primary in p.name:
                files.append(p)
    scope = cfg.get("scope") or "session"
    if scope == "session":
        if not files and all_files:
            files = [all_files[0]]
        elif files:
            files = files[:1]
        return files
    limit = int(cfg.get("max_transcripts_scan") or 8)
    for p in all_files:
        if p not in files:
            files.append(p)
    return files[:limit]


def _scan_file(path: Path, cfg: dict, state: dict, seen: set[str]) -> tuple[list[dict], int]:
    rel = str(path)
    finfo = (state.get("files") or {}).get(rel) or {}
    start_line = int(finfo.get("line_offset") or 0)
    entries: list[dict] = []
    line_no = 0
    max_new = int(cfg.get("max_new_entries_per_run") or 40)

    with path.open(encoding="utf-8") as f:
        for line in f:
            line_no += 1
            if line_no <= start_line:
                continue
            if len(entries) >= max_new:
                break
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            for ent in _extract_entries_from_line(obj, cfg=cfg):
                h = _norm_hash(f"{ent['role']}:{ent['text'][:200]}")
                if h in seen:
                    continue
                seen.add(h)
                ent["hash"] = h
                ent["source"] = rel
                ent["line"] = line_no
                entries.append(ent)

    new_offset = line_no if line_no > start_line else start_line
    return entries, new_offset


def _write_daily(entries: list[dict], cfg: dict, dry_run: bool) -> list[str]:
    daily_dir = Path(cfg["daily_memory_dir"])
    member = cfg.get("display_name") or cfg.get("member_id")
    by_date: dict[str, list[dict]] = {}
    for e in entries:
        by_date.setdefault(e["date"], []).append(e)
    written: list[str] = []
    now = datetime.now().astimezone()
    for date, group in sorted(by_date.items()):
        path = daily_dir / f"{date}.md"
        header = f"\n\n## {member} transcript 自动整理 · {now.strftime('%H:%M')}\n\n"
        header += f"> ag-memory-consolidate · {cfg.get('member_id')} · {len(group)} 条\n\n"
        body_parts: list[str] = []
        users = [g for g in group if g["role"] == "user"]
        assts = [g for g in group if g["role"] == "assistant"]
        if users:
            body_parts.append("### 用户要点\n")
            for u in users[:20]:
                body_parts.append(f"- {u['text'].replace(chr(10), ' ').strip()[:400]}\n")
        if assts:
            body_parts.append("\n### 会话结论摘录\n")
            for a in assts[:15]:
                body_parts.append(f"- {a['text'].replace(chr(10), ' ').strip()[:500]}\n")
        chunk = header + "".join(body_parts)
        if dry_run:
            written.append(str(path))
            continue
        daily_dir.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            path.write_text(f"# {date} · 会话流水（自动）\n\n> agent-transcripts → memory\n", encoding="utf-8")
        with path.open("a", encoding="utf-8") as f:
            f.write(chunk)
        written.append(str(path))
    return written


def _append_recent(entries: list[dict], cfg: dict, dry_run: bool) -> bool:
    if not entries:
        return False
    recent_path = cfg.get("recent_memory_path")
    if not recent_path:
        return False
    recent = Path(recent_path)
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    marker = f"## {today}（transcript 自动整理"
    if recent.is_file() and marker in recent.read_text(encoding="utf-8"):
        return False
    users = [e for e in entries if e["role"] == "user"][:8]
    assts = [e for e in entries if e["role"] == "assistant"][:5]
    if not users and not assts:
        return False
    member = cfg.get("display_name") or cfg.get("member_id")
    now = datetime.now().astimezone().strftime("%H:%M")
    block = f"\n\n## {today}（transcript 自动整理 · {now}）\n\n"
    block += f"> ag-memory-consolidate · {member} · 免工单 IDE 初始化\n\n"
    if users:
        block += "### 要点\n"
        for u in users:
            block += f"- {u['text'].replace(chr(10), ' ')[:300]}\n"
    if assts:
        block += "\n### 结论摘录\n"
        for a in assts:
            block += f"- {a['text'].replace(chr(10), ' ')[:400]}\n"
    if dry_run:
        return True
    recent.parent.mkdir(parents=True, exist_ok=True)
    title = cfg.get("recent_title") or f"{member} · 近期记忆"
    if not recent.is_file():
        recent.write_text(f"# {title}\n\n", encoding="utf-8")
    text = recent.read_text(encoding="utf-8")
    anchor = "---\n\n"
    if anchor in text:
        insert_at = text.find(anchor) + len(anchor)
        new_text = text[:insert_at] + block + "\n---\n\n" + text[insert_at:]
    else:
        new_text = text.rstrip() + block
    recent.write_text(new_text, encoding="utf-8")
    return True


def tick_memory_consolidate(
    *,
    member_id: str | None = None,
    if_stale: bool = False,
    force: bool = False,
    dry_run: bool = False,
    trigger: str = "manual",
) -> dict[str, Any]:
    mid, prof = resolve_member_id(member_id)
    cfg = build_member_cfg(mid, prof)
    if not cfg.get("enabled", True):
        return {"ran": False, "skipped": "disabled", "memberId": mid, "trigger": trigger}

    state_path = Path(cfg.get("state_path") or "")
    if not state_path:
        return {"ran": False, "skipped": "no_state_path", "memberId": mid, "trigger": trigger}

    state = _load_state(state_path)
    if not state.get("last_run_at"):
        cfg = dict(cfg)
        cfg["max_new_entries_per_run"] = int(cfg.get("max_new_entries_first_run") or 120)

    now = datetime.now().astimezone()
    last = state.get("last_run_at")
    interval = int(cfg.get("interval_sec") or 14400)
    if if_stale and not force and last:
        try:
            age = (now - datetime.fromisoformat(last)).total_seconds()
            if age < interval:
                return {
                    "ran": False,
                    "skipped": "fresh",
                    "memberId": mid,
                    "age_sec": int(age),
                    "interval_sec": interval,
                    "trigger": trigger,
                }
        except ValueError:
            pass

    seen = set(state.get("seen_hashes") or [])
    all_entries: list[dict] = []
    file_updates: dict[str, int] = {}

    for path in _transcript_candidates(cfg):
        if not path.is_file():
            continue
        ents, new_off = _scan_file(path, cfg, state, seen)
        if ents:
            all_entries.extend(ents)
        rel = str(path)
        prev = (state.get("files") or {}).get(rel) or {}
        if new_off > int(prev.get("line_offset") or 0):
            file_updates[rel] = new_off

    if not all_entries and not force:
        state["last_run_at"] = now.isoformat()
        if not dry_run:
            _save_state(state_path, state, int(cfg.get("seen_hash_cap") or 800))
        return {
            "ran": True,
            "new_entries": 0,
            "skipped_write": True,
            "memberId": mid,
            "trigger": trigger,
        }

    daily_written = _write_daily(all_entries, cfg, dry_run)
    recent_appended = _append_recent(all_entries, cfg, dry_run)

    if not dry_run:
        files = state.setdefault("files", {})
        for rel, off in file_updates.items():
            files[rel] = {"line_offset": off, "updated_at": now.isoformat()}
        cap = int(cfg.get("seen_hash_cap") or 800)
        state["seen_hashes"] = list(seen)[-cap:]
        state["last_run_at"] = now.isoformat()
        state["last_trigger"] = trigger
        state["last_new_entries"] = len(all_entries)
        state["memberId"] = mid
        _save_state(state_path, state, cap)
        report_path = cfg.get("last_report_path") or str(state_path.parent / ".memory-consolidate-last.json")
        Path(report_path).parent.mkdir(parents=True, exist_ok=True)
        Path(report_path).write_text(
            json.dumps(
                {
                    "ts": now.isoformat(),
                    "memberId": mid,
                    "displayName": cfg.get("display_name"),
                    "trigger": trigger,
                    "new_entries": len(all_entries),
                    "daily_files": daily_written,
                    "recent_appended": recent_appended,
                    "recovery_doc": cfg.get("recovery_doc"),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    summary = f"[{cfg.get('display_name')}] 整理 {len(all_entries)} 条 → 日流水 {len(daily_written)} 文件"
    if recent_appended:
        summary += " · 已追加近期记忆"

    return {
        "ran": True,
        "memberId": mid,
        "displayName": cfg.get("display_name"),
        "new_entries": len(all_entries),
        "daily_files": daily_written,
        "recent_appended": recent_appended,
        "recovery_doc": cfg.get("recovery_doc"),
        "summary": summary,
        "trigger": trigger,
    }


def read_order_for_member(member_id: str | None = None) -> list[str]:
    cfg = build_member_cfg(*resolve_member_id(member_id) if member_id else resolve_member_id())
    order: list[str] = []
    if cfg.get("recovery_doc"):
        order.append(str(Path(cfg["recovery_doc"]).relative_to(AF.parent) if str(cfg["recovery_doc"]).startswith(str(AF.parent)) else cfg["recovery_doc"]))
    if cfg.get("recent_memory_path"):
        order.append(cfg["recent_memory_path"])
    order.append(str(Path(cfg["daily_memory_dir"]) / f"{datetime.now().strftime('%Y-%m-%d')}.md"))
    return order
