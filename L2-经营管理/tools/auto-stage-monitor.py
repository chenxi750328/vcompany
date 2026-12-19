#!/usr/bin/env python3
"""
auto-stage-monitor.py v2 — 方案2：代码层自动上台（插件架构）

核心变更：
  - 检测规则外置为 tools/detection-plugins/*.json（热加载，加规则不用改代码）
  - 每次扫描时重新加载插件（动态扩展）
  - 支持两种插件类型：regex（固定标记）和 keyword（自然语言兜底）

原理：
  AG 输出 → 会话文件 → 本脚本扫描 → 匹配插件规则 → 自动调 stage-president-item.py → 上台

用法：
  python3 tools/auto-stage-monitor.py            # 单次扫描
  python3 tools/auto-stage-monitor.py --watch    # 持续监控（每5秒）
  python3 tools/auto-stage-monitor.py --dry-run  # 只打印，不实际上台
  python3 tools/auto-stage-monitor.py --plugins  # 列出当前加载的插件
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

# 2026-10-28 修复（093212-B 总裁反馈「没看到，有问题」）：
# 原指向 DSH 0.1 会话目录（10-25 后无新会话），而现行实例是 DSH 0.2（~/.dsh-02）。
# 支持环境变量覆盖；默认指向 0.2。
DSH_SESSIONS = Path(os.environ.get("STAGE_SESSIONS_DIR", "/home/cx/.dsh-02/sessions"))
STAGE_TOOL = Path("/home/cx/dptest/tools/stage-president-item.py")
STAGED_LOG = Path("/home/cx/dptest/reports/staged-rulings.jsonl")
PLUGIN_DIR = Path("/home/cx/dptest/tools/detection-plugins")

DRY_RUN = "--dry-run" in sys.argv
WATCH = "--watch" in sys.argv
LIST_PLUGINS = "--plugins" in sys.argv

def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()

def load_staged():
    staged = set()
    if STAGED_LOG.exists():
        with open(STAGED_LOG) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    if row.get("id"):
                        staged.add(row["id"])
                except json.JSONDecodeError:
                    pass
    return staged

def save_staged(entry):
    STAGED_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(STAGED_LOG, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

def load_plugins():
    """Dynamically load all detection plugins (hot-reload)."""
    plugins = []
    if not PLUGIN_DIR.exists():
        return plugins
    for pf in sorted(PLUGIN_DIR.glob("*.json")):
        try:
            with open(pf) as f:
                plugin = json.load(f)
            if plugin.get("enabled", True):
                plugin["_source_file"] = str(pf)
                plugins.append(plugin)
        except (json.JSONDecodeError, OSError) as e:
            print(f"[plugin] WARN: failed to load {pf.name}: {e}", file=sys.stderr)
    return plugins

def list_plugins():
    plugins = load_plugins()
    print(f"[plugins] loaded {len(plugins)} detection plugins from {PLUGIN_DIR}")
    for p in plugins:
        ptype = "regex" if "pattern" in p else "keyword"
        print(f"  [{p['id']}] type={ptype} — {p.get('description','')}")
        if "pattern" in p:
            print(f"    pattern: {p['pattern'][:80]}...")
        if "keywords" in p:
            print(f"    keywords: {p['keywords'][:5]}{'...' if len(p['keywords'])>5 else ''}")
    return plugins

def extract_rulings_regex(session_file, plugin):
    """Extract rulings using a regex plugin."""
    rulings = []
    content = read_session_text(session_file)
    if not content:
        return rulings

    flags = re.DOTALL if plugin.get("flags") == "DOTALL" else 0
    try:
        pattern = re.compile(plugin["pattern"], flags)
    except re.error as e:
        print(f"[plugin] ERROR: bad regex in {plugin['id']}: {e}", file=sys.stderr)
        return rulings

    for match in pattern.finditer(content):
        raw = match.group(1)
        # Try direct parse first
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
            rulings.append(data)
    return rulings

def extract_rulings_keyword(session_file, plugin):
    """Extract potential rulings using keyword matching (fallback)."""
    rulings = []
    keywords = plugin.get("keywords", [])
    if not keywords:
        return rulings

    content = read_session_text(session_file)
    if not content:
        return rulings

    # Check if any keyword is present
    matched = [kw for kw in keywords if kw in content]
    if matched:
        # This is a soft match — flag for review, don't auto-stage
        rulings.append({
            "category": "UNCLASSIFIED_RULING_REQUEST",
            "doc": "session-text",
            "note": f"Keyword match: {matched[:3]}",
            "by": "unknown",
            "_matched_by": plugin["id"],
            "_confidence": "low",
        })
    return rulings

def extract_rulings(session_file, plugins):
    """Run all plugins against a session file."""
    all_rulings = []
    for plugin in plugins:
        if "pattern" in plugin:
            all_rulings.extend(extract_rulings_regex(session_file, plugin))
        elif "keywords" in plugin:
            all_rulings.extend(extract_rulings_keyword(session_file, plugin))
    return all_rulings

def read_session_text(session_file):
    """Read a session file; DSH 0.2 stores zstd-compressed (session.jsonl.zstd /
    session.v4.jsonl.zstd). Returns text or '' on any read error."""
    s = str(session_file)
    if s.endswith(".zstd"):
        try:
            import zstandard
            dctx = zstandard.ZstdDecompressor()
            with open(session_file, "rb") as f:
                data = dctx.stream_reader(f, closefd=False).read()
            return data.decode("utf-8", errors="replace")
        except Exception:
            try:
                r = subprocess.run(["zstd", "-dc", s], capture_output=True, timeout=30)
                if r.returncode == 0:
                    return r.stdout.decode("utf-8", errors="replace")
            except (OSError, subprocess.TimeoutExpired):
                pass
            return ""
    try:
        with open(session_file, errors="replace") as f:
            return f.read()
    except (OSError, IOError):
        return ""

def find_session_files():
    files = []
    if not DSH_SESSIONS.exists():
        return files
    seen = set()
    for pat in ("session.jsonl", "*.jsonl.zstd"):
        for p in DSH_SESSIONS.rglob(pat):
            if p in seen:
                continue
            seen.add(p)
            files.append((p.stat().st_mtime, p))
    files.sort(reverse=True)
    return [f[1] for f in files]

def stage_ruling(ruling, staged_set, plugins):
    category = ruling["category"]
    doc = ruling.get("doc", "unknown")
    note = ruling.get("note", "")
    by = ruling.get("by", "unknown")
    target = ruling.get("target", "")
    confidence = ruling.get("_confidence", "high")

    ruling_id = f"RUL-{category}-{doc}"
    if target:
        ruling_id += f"-{target.replace(',', '-')}"
    # Add a hash suffix for low-confidence matches
    if confidence == "low":
        import hashlib
        h = hashlib.md5(f"{category}{doc}{by}".encode()).hexdigest()[:8]
        ruling_id += f"-{h}"

    if ruling_id in staged_set:
        return None

    if DRY_RUN:
        print(f"[dry-run] would stage: {ruling_id} (confidence={confidence})")
        print(f"  category={category} doc={doc} by={by} note={note[:60]}")
        return ruling_id

    if confidence == "low":
        # Low confidence: log but don't auto-stage (needs human review)
        print(f"[skip] low-confidence match: {ruling_id} — not auto-staging")
        save_staged({"ts": now_iso(), "id": ruling_id, "status": "skipped-low-confidence", "note": note})
        return None

    cmd = [
        "python3", str(STAGE_TOOL),
        "--category", category,
        "--doc", doc,
        "--note", note,
        "--by", by,
    ]
    if target:
        cmd += ["--target", target]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        print(f"[ERROR] stage failed for {ruling_id}: {result.stderr.strip()}")
        return None

    out = result.stdout.strip()
    print(f"[stage] {ruling_id} → {out}")

    save_staged({
        "ts": now_iso(),
        "id": ruling_id,
        "category": category,
        "doc": doc,
        "note": note,
        "by": by,
        "target": target,
    })
    staged_set.add(ruling_id)
    return ruling_id

# 增量扫描：只看 mtime 新于上次扫描的文件（0.2 实例 416 个 zstd 会话文件，
# 全量解压不可行）。首次启动窗口=48h，可兜住停机期间漏掉的标记。
LAST_SCAN = {"ts": time.time() - 48 * 3600}

def scan_once(plugins):
    staged_set = load_staged()
    session_files = find_session_files()
    fresh = [sf for sf in session_files if sf.stat().st_mtime > LAST_SCAN["ts"] - 5]
    LAST_SCAN["ts"] = time.time()

    if not session_files:
        print("[monitor] no session files found")
        return 0

    new_count = 0
    for sf in fresh:
        rulings = extract_rulings(sf, plugins)
        for ruling in rulings:
            result = stage_ruling(ruling, staged_set, plugins)
            if result:
                new_count += 1

    if new_count > 0:
        if not DRY_RUN:
            auto_cmd = ["python3", "/home/cx/dptest/tools/auto-president-todo.py"]
            r = subprocess.run(auto_cmd, capture_output=True, text=True, timeout=60)
            print(f"[auto-push] {r.stdout.strip()}")
            if r.returncode != 0:
                print(f"[auto-push ERROR] {r.stderr.strip()}")
        else:
            print("[dry-run] would run auto-president-todo.py to push to board")

    print(f"[monitor] scanned {len(session_files)} files with {len(plugins)} plugins, staged {new_count} new")
    return new_count

def main():
    import _cli
    _cli.parse_args(prog="tools/auto-stage-monitor.py",
                    description="代码层自动上台（插件架构；--watch 持续监控 / --dry-run 只打印 / --plugins 列出插件）",
                    allowed=("--watch", "--dry-run", "--plugins"))
    if LIST_PLUGINS:
        list_plugins()
        return

    # Load plugins dynamically
    plugins = load_plugins()
    print(f"[monitor] auto-stage-monitor v2 started at {now_iso()}")
    print(f"  plugins loaded: {len(plugins)} (hot-reload on each scan)")
    print(f"  sessions: {DSH_SESSIONS}")
    print(f"  dry_run: {DRY_RUN}  watch: {WATCH}")
    print()

    if not WATCH:
        scan_once(plugins)
        return

    # Watch mode: re-load plugins on each scan (dynamic)
    print("[monitor] entering watch mode (5s interval, plugins hot-reloaded each scan)")
    try:
        while True:
            try:
                plugins = load_plugins()  # Hot-reload
                scan_once(plugins)
            except Exception as e:
                print(f"[monitor] scan error: {e}", file=sys.stderr)
            time.sleep(5)
    except KeyboardInterrupt:
        print("\n[monitor] stopped")

if __name__ == "__main__":
    main()
