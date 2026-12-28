#!/usr/bin/env python3
"""
post-check-watcher.py — POST-CHECK 外部 Watcher（兜底）

监控 session 文件，检测新的 AG 输出，自动触发 POST-CHECK。
不依赖 AG 自己记得跑命令。

用法：
  python3 tools/post-check-watcher.py --once          # 单次扫描（适合 cron）
  python3 tools/post-check-watcher.py --watch         # 持续监控（inotify/polling）
  python3 tools/post-check-watcher.py --ag chenxiaojiu --session /path/to/session.jsonl
  python3 tools/post-check-watcher.py --dry-run
"""
import json
import os
import re
import subprocess
import sys
import time
import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path

# === 常量 ===
# Only scan the active DSH_HOME sessions dir. Do NOT scan .dsh legacy dirs
# (avoids double-scan and stale-session keyword hits).
SESSION_DIRS = [
    Path("/home/cx/.dsh-02/sessions"),
]
POST_CHECK = Path("/home/cx/dptest/tools/post-check.py")
STATE_FILE = Path("/home/cx/dptest/reports/post-check-watcher-state.json")
AUDIT_FILE = Path("/home/cx/dptest/reports/post-check-watcher-audit.jsonl")
CONFIG_FILE = Path("/home/cx/dptest/reports/check-agent-config.json")

# AG id → session 目录名映射（从 preset 推断）
AG_SESSION_MAP = {
    "chenxiaojiu": "vcompany-chenxiaojiu",
    "chenxiaoliu": "vcompany-chenxiaoliu",
    "chenfangse": "vcompany-chenfangse",
    "chenfangxian": "vcompany-chenfangxian",
    "chenfangduan": "vcompany-chenfangduan",
    "chenfangjin": "vcompany-chenfangjin",
    "chenfangsi": "vcompany-chenfangsi",
    "chenfangzhu": "vcompany-chenfangzhu",
    "chenzhengchang": "vcompany-chenzhengchang",
    "chenzhenggong": "vcompany-chenzhenggong",
    "chenzhengluo": "vcompany-chenzhengluo",
    "chenzhengqiu": "vcompany-chenzhengqiu",
    "chenzhengshui": "vcompany-chenzhengshui",
    "chenzhengtian": "vcompany-chenzhengtian",
    "chenzhengxia": "vcompany-chenzhengxia",
    "chenzhengyi": "vcompany-chenzhengyi",
    "chenzhengyu": "vcompany-chenzhengyu",
    "chenxiaoqi": "vcompany-chenxiaoqi",
}


def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def load_state():
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {"processed": {}}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def log_audit(entry):
    AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(AUDIT_FILE, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def find_session_files():
    """Find all session files (plain .jsonl and zstd-compressed .jsonl.zstd)."""
    sessions = []
    seen = set()
    for d in SESSION_DIRS:
        if not d.exists():
            continue
        # Plain jsonl
        for sf in d.rglob("session.jsonl"):
            if sf not in seen:
                sessions.append(sf)
                seen.add(sf)
        # zstd compressed
        for sf in d.rglob("session.v4.jsonl.zstd"):
            if sf not in seen:
                sessions.append(sf)
                seen.add(sf)
        for sf in d.rglob("session.jsonl.zstd"):
            if sf not in seen:
                sessions.append(sf)
                seen.add(sf)
    return sessions


def read_session_tail(session_path, tail_lines=500):
    """Read the tail of a session file, handling zstd compression.
    
    For zstd files, uses `zstd -dc | tail -N` to avoid full decompression.
    For plain files, reads the last N lines.
    Returns (lines, is_zstd).
    """
    if str(session_path).endswith(".zstd"):
        try:
            r = subprocess.run(
                f"zstd -dc '{session_path}' | tail -{tail_lines}",
                shell=True, capture_output=True, text=True, timeout=30)
            return r.stdout.splitlines() if r.returncode == 0 else [], True
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return [], True
    else:
        try:
            with open(session_path, errors="replace") as f:
                lines = f.readlines()
            return [l.rstrip('\n') for l in lines[-tail_lines:]], False
        except (OSError, IOError):
            return [], False


def extract_ag_id(session_path):
    """Infer AG id from session path or content.
    
    Handles zstd files and the 'standard' preset (live DSH sessions).
    """
    # Try path-based inference
    parts = session_path.parts
    for i, part in enumerate(parts):
        if part.startswith("vcompany-"):
            ag_name = part.replace("vcompany-", "")
            if ag_name in AG_SESSION_MAP.values():
                for k, v in AG_SESSION_MAP.items():
                    if v == ag_name:
                        return k
            return ag_name
    
    # Try content-based: read first line (header) for agentPreset
    try:
        first_line = ""
        if str(session_path).endswith(".zstd"):
            # Read only the first line, then kill the decompressor (avoids full decompress)
            proc = subprocess.Popen(
                ["zstd", "-dc", str(session_path)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                first_line = proc.stdout.readline().decode('utf-8', errors='replace').rstrip('\n')
            finally:
                proc.kill()
                proc.wait()
        else:
            with open(session_path, errors="replace") as f:
                first_line = f.readline().rstrip('\n')
        
        if first_line:
            try:
                header = json.loads(first_line)
                # DSH v4 header: {"type":"session", "agentPreset":"standard", ...}
                preset = header.get("agentPreset", "")
                if preset in AG_SESSION_MAP:
                    return preset
                elif preset.startswith("vcompany-"):
                    return preset.replace("vcompany-", "")
                # "standard" and other generic presets: do not guess a specific AG.
                # Return unknown so the _default profile is used.
                if preset:
                    return "unknown"
            except json.JSONDecodeError:
                pass
        
        # Fallback: scan first few lines for ag_id or agent field
        if not str(session_path).endswith(".zstd"):
            with open(session_path, errors="replace") as f:
                for line in f:
                    if "ag_id" in line:
                        try:
                            row = json.loads(line)
                            if "ag_id" in row:
                                return row["ag_id"]
                        except json.JSONDecodeError:
                            pass
                    if line.startswith("{") and "agent" in line.lower():
                        try:
                            row = json.loads(line)
                            if "agent" in row:
                                return row["agent"]
                        except json.JSONDecodeError:
                            pass
                    # Stop scanning after 50 lines (avoid full file read)
                    if line == "}" or (len(line) > 100 and "session" in line):
                        break
    except (OSError, IOError, subprocess.TimeoutExpired):
        pass
    return "unknown"


def extract_last_assistant_text(session_path, tail_lines=500):
    """Extract the last assistant message text from session file (tail-based).
    
    Uses zstd -dc | tail for compressed files, last-N-lines for plain files.
    Handles DSH v4 format and legacy formats.
    """
    lines, is_zstd = read_session_tail(session_path, tail_lines)
    texts = []
    for line in reversed(lines):  # Scan from newest to oldest
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            # DSH v4 format: type = "assistant/message"
            if row.get("type") == "assistant/message":
                msg = row.get("data", {}).get("message", {})
                content = msg.get("content", [])
                if isinstance(content, list):
                    for block in reversed(content):
                        if isinstance(block, dict) and block.get("type") == "text":
                            t = block.get("text", "")
                            if t:
                                texts.append(t)
                elif isinstance(content, str) and content:
                    texts.append(content)
                if texts:
                    break  # Found the most recent, stop
            # Legacy: role-based format
            elif row.get("role") == "assistant":
                content = row.get("content", "") or row.get("text", "")
                if isinstance(content, list):
                    for block in reversed(content):
                        if isinstance(block, dict) and "text" in block:
                            texts.append(block["text"])
                elif isinstance(content, str) and content:
                    texts.append(content)
                if texts:
                    break
            # Legacy: data.role format
            elif isinstance(row.get("data"), dict):
                data = row["data"]
                if data.get("role") == "assistant" or data.get("message", {}).get("role") == "assistant":
                    msg = data.get("message", data)
                    content = msg.get("content", [])
                    if isinstance(content, list):
                        for block in reversed(content):
                            if isinstance(block, dict) and "text" in block:
                                texts.append(block["text"])
                    elif isinstance(content, str) and content:
                        texts.append(content)
                    if texts:
                        break
        except json.JSONDecodeError:
            continue
    return texts[-1] if texts else None, len(texts)


def run_post_check(ag_id, text, dry_run=False):
    """Run POST-CHECK on the given text.
    
    Uses a temp file to pass text (avoids ARG_MAX for long responses).
    """
    import tempfile
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as tf:
        tf.write(text)
        tmp_path = tf.name
    try:
        cmd = ["python3", str(POST_CHECK), "--ag", ag_id, "--response-file", tmp_path]
        if dry_run:
            cmd.append("--dry-run")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return {
            "rc": r.returncode,
            "stdout": r.stdout[:500],
            "stderr": r.stderr[:200] if r.stderr else "",
        }
    except subprocess.TimeoutExpired:
        return {"rc": -1, "stdout": "", "stderr": "timeout"}
    except Exception as e:
        return {"rc": -1, "stdout": "", "stderr": str(e)}
    finally:
        os.unlink(tmp_path)


def scan_once(dry_run=False, verbose=True):
    """Single scan of all session files."""
    state = load_state()
    processed = state.get("processed", {})
    sessions = find_session_files()
    
    results = []
    for sf in sessions:
        try:
            stat = sf.stat()
            file_size = stat.st_size
            mtime = stat.st_mtime
        except OSError:
            continue
        
        # Check if we've already processed this file at this size
        key = str(sf)
        prev = processed.get(key, {})
        if prev.get("size") == file_size and prev.get("mtime") == mtime:
            continue  # No change
        
        # Infer AG id
        ag_id = extract_ag_id(sf)
        
        # Extract last assistant text
        text, msg_count = extract_last_assistant_text(sf)
        if not text:
            # Mark as processed to avoid re-scanning every tick.
            # Size/mtime check above will re-scan if the file grows.
            processed[key] = {"size": file_size, "mtime": mtime, "ag": ag_id, "ts": now_iso(), "note": "no assistant text"}
            continue
        
        # Run POST-CHECK
        result = run_post_check(ag_id, text, dry_run=dry_run)
        
        # Update state
        processed[key] = {"size": file_size, "mtime": mtime, "ag": ag_id, "ts": now_iso()}
        
        audit_entry = {
            "ts": now_iso(),
            "session": str(sf),
            "ag": ag_id,
            "file_size": file_size,
            "text_len": len(text),
            "dry_run": dry_run,
            "result": result,
        }
        log_audit(audit_entry)
        results.append(audit_entry)
        
        if verbose:
            status = "⚡" if result.get("rc") == 0 and "staged" in result.get("stdout", "") else "✅"
            print(f"  {status} {sf} → {ag_id} (size={file_size}, rc={result.get('rc')})")
            if result.get("stdout"):
                for line in result["stdout"].split("\n"):
                    if line.strip():
                        print(f"     {line}")
    
    save_state({"processed": processed})
    return results


def watch_mode(interval=5, dry_run=False):
    """Continuous monitoring mode."""
    print(f"[post-check-watcher] watching (interval={interval}s, dry_run={dry_run})")
    print(f"[post-check-watcher] session dirs: {[str(d) for d in SESSION_DIRS]}")
    try:
        while True:
            results = scan_once(dry_run=dry_run, verbose=True)
            if results:
                print(f"[post-check-watcher] {len(results)} sessions processed at {now_iso()}")
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[post-check-watcher] stopped")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="POST-CHECK Watcher (fallback)")
    parser.add_argument("--once", action="store_true", help="Single scan (for cron)")
    parser.add_argument("--watch", action="store_true", help="Continuous monitoring")
    parser.add_argument("--interval", type=int, default=15, help="Poll interval in seconds (default: 15)")
    parser.add_argument("--dry-run", action="store_true", help="Don't actually stage")
    parser.add_argument("--ag", help="Specific AG id (scan only its sessions)")
    parser.add_argument("--session", help="Specific session file")
    args = parser.parse_args()

    if args.session:
        # Scan specific session file
        sf = Path(args.session)
        ag_id = args.ag or extract_ag_id(sf)
        text, _ = extract_last_assistant_text(sf)
        if text:
            result = run_post_check(ag_id, text, dry_run=args.dry_run)
            log_audit({"ts": now_iso(), "session": str(sf), "ag": ag_id, "text_len": len(text), "dry_run": args.dry_run, "result": result})
            print(json.dumps({"ag": ag_id, "text_len": len(text), "result": result}, ensure_ascii=False, indent=2))
        else:
            print("No assistant text found in session file")
    elif args.watch:
        watch_mode(interval=args.interval, dry_run=args.dry_run)
    else:
        # Default: single scan
        results = scan_once(dry_run=args.dry_run, verbose=True)
        print(f"\n[post-check-watcher] scan complete: {len(results)} sessions processed")


if __name__ == "__main__":
    main()
