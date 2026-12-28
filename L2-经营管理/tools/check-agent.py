#!/usr/bin/env python3
"""
check-agent.py — 全局合规中间层（外部 wrapper，不碰 DSH 内核）

架构：
  AG 会话 → [PRE-CHECK] → AG 执行 → [POST-CHECK] → 完成
               ↑                    ↑
          轻量/可选            异步/可慢

配置真源：reports/check-agent-config.json
  - 管哪些 AG：ag_profiles 里列谁管谁
  - PRE/POST 各开关：per-AG 配置
  - 检测插件：detection-plugins/*.json（热加载）
  - 版本兼容：纯外部脚本，DSH 升级不影响

用法：
  python3 tools/check-agent.py pre  <ag_id> [--session <file>]
  python3 tools/check-agent.py post <ag_id> [--session <file>] [--response <text>]
  python3 tools/check-agent.py status
  python3 tools/check-agent.py --config    # 打印当前配置
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

CONFIG_FILE = Path("/home/cx/dptest/reports/check-agent-config.json")
PLUGIN_DIR = Path("/home/cx/dptest/tools/detection-plugins")
STAGED_LOG = Path("/home/cx/dptest/reports/staged-rulings.jsonl")
LIVE_RULES = Path("/home/cx/dptest/reports/live-rules.json")

def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()

def load_config():
    with open(CONFIG_FILE) as f:
        return json.load(f)

def get_ag_profile(config, ag_id):
    """Get AG-specific profile, falling back to _default."""
    profiles = config.get("ag_profiles", {})
    if ag_id in profiles:
        return profiles[ag_id]
    return profiles.get("_default", {"pre": {"enabled": False}, "post": {"enabled": True}})

def load_plugins(plugin_dir):
    plugins = []
    if not plugin_dir.exists():
        return plugins
    for pf in sorted(plugin_dir.glob("*.json")):
        try:
            with open(pf) as f:
                p = json.load(f)
            if p.get("enabled", True):
                plugins.append(p)
        except (json.JSONDecodeError, OSError):
            continue
    return plugins

def log_event(log_dir, ag_id, phase, event):
    d = Path(log_dir)
    d.mkdir(parents=True, exist_ok=True)
    logfile = d / f"check-{datetime.now().strftime('%Y%m%d')}.jsonl"
    with open(logfile, "a") as f:
        f.write(json.dumps({"ts": now_iso(), "ag": ag_id, "phase": phase, **event}, ensure_ascii=False) + "\n")

def cmd_pre(config, ag_id, session_file=None):
    """PRE-CHECK: lightweight, fast, optional per AG."""
    profile = get_ag_profile(config, ag_id)
    pre = profile.get("pre", {"enabled": False})
    log_dir = config.get("global", {}).get("log_dir", "/home/cx/dptest/reports/check-agent-logs")

    if not pre.get("enabled", False):
        print(f"[pre:{ag_id}] disabled — skipping")
        return

    t0 = time.time()
    max_delay = pre.get("max_delay_ms", 200)

    # 1. Inject live rules (lightweight: just read the file)
    if pre.get("inject_rules", False) and LIVE_RULES.exists():
        try:
            with open(LIVE_RULES) as f:
                rules = json.load(f)
            rule_count = len(rules.get("rules", []))
            print(f"[pre:{ag_id}] 📋 {rule_count} active rules (v{rules.get('_version', '?')})")
            for rule in rules.get("rules", []):
                if rule.get("enforcement") == "hard":
                    print(f"  🔴 {rule['id']}: {rule['action'][:60]}")
        except (json.JSONDecodeError, OSError) as e:
            print(f"[pre:{ag_id}] WARN: failed to load rules: {e}")

    # 2. Check pending (optional, heavier)
    if pre.get("check_pending", False):
        print(f"[pre:{ag_id}] checking pending rulings...")
        # (implementation: check if this AG has un-staged items)

    elapsed = int((time.time() - t0) * 1000)
    if elapsed > max_delay:
        print(f"[pre:{ag_id}] ⚠️ PRE took {elapsed}ms (budget {max_delay}ms) — consider disabling")
    else:
        print(f"[pre:{ag_id}] done in {elapsed}ms (budget {max_delay}ms)")

    log_event(log_dir, ag_id, "pre", {"elapsed_ms": elapsed, "rules_injected": pre.get("inject_rules", False)})

def extract_and_stage(response_text, plugins, config, ag_id, profile):
    """Core detection + staging logic (shared by POST)."""
    post = profile.get("post", {})
    enabled_plugins = set(post.get("detection_plugins", []))
    active_plugins = [p for p in plugins if p["id"] in enabled_plugins]

    detections = []
    for plugin in active_plugins:
        if "pattern" in plugin:
            try:
                flags = re.DOTALL if plugin.get("flags") == "DOTALL" else 0
                pattern = re.compile(plugin["pattern"], flags)
                for match in pattern.finditer(response_text):
                    raw = match.group(1)
                    data = None
                    for candidate in (raw, raw.replace('\\"', '"')):
                        try:
                            data = json.loads(candidate)
                            break
                        except json.JSONDecodeError:
                            continue
                    if data and data.get("category") and data.get("by"):
                        data["_matched_by"] = plugin["id"]
                        data["_confidence"] = "high"
                        detections.append(data)
            except (re.error, IndexError):
                continue
        elif "keywords" in plugin:
            matched_kws = [kw for kw in plugin.get("keywords", []) if kw in response_text]
            if matched_kws:
                detections.append({
                    "category": "UNCLASSIFIED_RULING_REQUEST",
                    "doc": "session-text",
                    "note": f"Keyword: {matched_kws[:3]}",
                    "by": ag_id,
                    "_matched_by": plugin["id"],
                    "_confidence": "low",
                })

    # Deduplicate: if a high-confidence match exists, drop low-confidence for same content
    high_conf = [d for d in detections if d.get("_confidence") == "high"]
    if high_conf:
        detections = [d for d in detections if d.get("_confidence") != "low"]

    return detections

def stage_detections(detections, config, ag_id, dry_run=False):
    """Stage detected rulings."""
    staged_count = 0
    for d in detections:
        category = d["category"]
        doc = d.get("doc", "unknown")
        note = d.get("note", "")
        by = d.get("by", ag_id)
        target = d.get("target", "")
        confidence = d.get("_confidence", "high")

        ruling_id = f"RUL-{category}-{doc}"
        if target:
            ruling_id += f"-{target.replace(',', '-')}"

        # Check if already staged
        if STAGED_LOG.exists():
            with open(STAGED_LOG) as f:
                for line in f:
                    try:
                        row = json.loads(line)
                        if row.get("id") == ruling_id:
                            continue
                    except json.JSONDecodeError:
                        pass

        if confidence == "low" and not (ag_id and "chen" in ag_id):
            continue  # Skip low-confidence for non-VP AGs

        if dry_run:
            print(f"  [dry-run] would stage: {ruling_id} ({confidence})")
            staged_count += 1
            continue

        stage_tool = config.get("stage_tool", "/home/cx/dptest/tools/stage-president-item.py")
        cmd = ["python3", stage_tool, "--category", category, "--doc", doc, "--note", note, "--by", by]
        if target:
            cmd += ["--target", target]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            print(f"  [staged] {ruling_id}")
            staged_count += 1
            # Log
            with open(STAGED_LOG, "a") as f:
                f.write(json.dumps({"ts": now_iso(), "id": ruling_id, "category": category, "doc": doc, "by": by, "via": "check-agent"}, ensure_ascii=False) + "\n")
        else:
            print(f"  [ERROR] stage failed: {result.stderr.strip()}")

    return staged_count

def cmd_post(config, ag_id, session_file=None, response_text=None, dry_run=False):
    """POST-CHECK: async, can be slow, always on for monitored AGs."""
    profile = get_ag_profile(config, ag_id)
    post = profile.get("post", {"enabled": True})
    log_dir = config.get("global", {}).get("log_dir", "/home/cx/dptest/reports/check-agent-logs")

    if not post.get("enabled", True):
        print(f"[post:{ag_id}] disabled — skipping")
        return

    # Get text to scan
    text = response_text or ""
    if not text and session_file:
        try:
            with open(session_file, errors="replace") as f:
                # Extract all "text" fields from JSON lines
                for line in f:
                    try:
                        row = json.loads(line)
                        if "text" in row:
                            text += row["text"]
                        elif isinstance(row.get("data"), dict) and "text" in row["data"]:
                            text += row["data"]["text"]
                    except json.JSONDecodeError:
                        continue
        except (OSError, IOError):
            pass

    if not text:
        print(f"[post:{ag_id}] no text to scan — skipping")
        return

    # Load plugins
    plugins = load_plugins(PLUGIN_DIR)
    if not plugins:
        print(f"[post:{ag_id}] no detection plugins loaded")
        return

    # Detect
    detections = extract_and_stage(text, plugins, config, ag_id, profile)
    if not detections:
        print(f"[post:{ag_id}] ✅ no pending rulings detected")
        log_event(log_dir, ag_id, "post", {"detections": 0})
        return

    print(f"[post:{ag_id}] ⚡ {len(detections)} potential ruling(s) detected:")
    for d in detections:
        print(f"  [{d.get('_confidence','?')}] {d['category']}: {d.get('note','')[:60]}")

    # Stage
    staged = stage_detections(detections, config, ag_id, dry_run)

    # Auto-push to board
    if staged > 0 and not dry_run and post.get("auto_stage_high_confidence", True):
        push_tool = config.get("auto_push_tool", "/home/cx/dptest/tools/auto-president-todo.py")
        r = subprocess.run(["python3", push_tool], capture_output=True, text=True, timeout=60)
        print(f"  [push] {r.stdout.strip()}")

    # Compliance check
    if post.get("compliance_check", False):
        print(f"[post:{ag_id}] compliance: {staged} staged, {len(detections)-staged} skipped")

    log_event(log_dir, ag_id, "post", {"detections": len(detections), "staged": staged})

def cmd_status(config):
    """Print current configuration status."""
    print(f"CHECK-AGENT config v{config.get('_version', '?')} ({config.get('_updated', '?')})")
    print(f"  global enabled: {config.get('global', {}).get('enabled', False)}")
    print()
    for ag_id, profile in config.get("ag_profiles", {}).items():
        if ag_id.startswith("_"):
            continue
        pre = profile.get("pre", {})
        post = profile.get("post", {})
        print(f"  {ag_id} ({profile.get('description','')}):")
        print(f"    PRE:  {'ON' if pre.get('enabled') else 'off'}  (delay≤{pre.get('max_delay_ms','?')}ms)")
        print(f"    POST: {'ON' if post.get('enabled', True) else 'off'}  (async={post.get('async', True)})")
        print(f"          plugins={post.get('detection_plugins', [])}")
        print(f"          auto_stage={post.get('auto_stage_high_confidence', False)}  compliance={post.get('compliance_check', False)}")
        print()

def main():
    import _cli
    _cli.parse_args(prog="tools/check-agent.py", allowed=('--by', '--category', '--config', '--doc', '--dry-run', '--note', '--response', '--session', '--target'),
                    description="check-agent")
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]
    config = load_config()

    if cmd == "--config":
        print(json.dumps(config, ensure_ascii=False, indent=2))
        return

    if cmd == "status":
        cmd_status(config)
        return

    if cmd not in ("pre", "post"):
        print(f"unknown command: {cmd}")
        print(__doc__)
        sys.exit(1)

    if len(sys.argv) < 3:
        print(f"usage: check-agent.py {cmd} <ag_id> [options]")
        sys.exit(1)

    ag_id = sys.argv[2]
    session_file = None
    response_text = None
    dry_run = "--dry-run" in sys.argv

    for i, arg in enumerate(sys.argv):
        if arg == "--session" and i + 1 < len(sys.argv):
            session_file = sys.argv[i + 1]
        if arg == "--response" and i + 1 < len(sys.argv):
            response_text = sys.argv[i + 1]

    if cmd == "pre":
        cmd_pre(config, ag_id, session_file)
    elif cmd == "post":
        cmd_post(config, ag_id, session_file, response_text, dry_run)

if __name__ == "__main__":
    main()
