#!/usr/bin/env python3
"""
post-check.py — AG 内部 POST 机制（统一引擎）

不是单独的「自动上台」，是 POST 阶段的统一动作引擎。
自动上台只是其中一个可配置动作。

架构：
  AG 输出 → POST-CHECK → [action_1, action_2, ..., action_N]
                              ↑ 可配置、可插拔、按 AG 开关

动作（actions）：
  - stage_rulings:     检测裁决标记 → 自动上台（当前已实现）
  - compliance_check:  合规校验（该上台没上台 → 报警）
  - cog_memory_update: COG 记忆更新（预留，等 COG 落地）
  - audit_log:         审计日志（始终开启）
  - custom:            自定义动作（插件式）

配置真源：reports/check-agent-config.json
触发方式：
  1. AG prompt 指令（每轮响应后执行）
  2. 外部 watcher 监控 session 文件（兜底）
  3. DSH hook（未来）

用法：
  python3 tools/post-check.py --ag chenxiaojiu --response "你的响应文本"
  python3 tools/post-check.py --ag chenxiaojiu --session /path/to/session.jsonl
  python3 tools/post-check.py --ag chenxiaojiu --actions stage_rulings,audit_log
  python3 tools/post-check.py --ag chenxiaojiu --dry-run
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

# === 路径常量 ===
CONFIG_FILE = Path("/home/cx/dptest/reports/check-agent-config.json")
PLUGIN_DIR = Path("/home/cx/dptest/tools/detection-plugins")
STAGED_LOG = Path("/home/cx/dptest/reports/staged-rulings.jsonl")
AUDIT_DIR = Path("/home/cx/dptest/reports/post-check-audit")
STAGE_TOOL = Path("/home/cx/dptest/tools/stage-president-item.py")
AUTO_PUSH_TOOL = Path("/home/cx/dptest/tools/auto-president-todo.py")


def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def load_config():
    with open(CONFIG_FILE) as f:
        return json.load(f)


def get_ag_config(config, ag_id):
    profiles = config.get("ag_profiles", {})
    if ag_id in profiles:
        p = profiles[ag_id]
    else:
        p = profiles.get("_default", {"post": {"enabled": True}})
    return p


def load_plugins(plugin_dir, enabled_ids=None):
    """Load detection plugins, filter by enabled_ids if provided."""
    plugins = []
    if not plugin_dir.exists():
        return plugins
    for pf in sorted(plugin_dir.glob("*.json")):
        try:
            with open(pf) as f:
                p = json.load(f)
            if not p.get("enabled", True):
                continue
            if enabled_ids and p.get("id") not in enabled_ids:
                continue
            plugins.append(p)
        except (json.JSONDecodeError, OSError):
            continue
    return plugins


# === ACTIONS ===

def action_stage_rulings(text, ag_id, config, dry_run=False):
    """检测裁决标记 → 自动上台。POST 的核心动作之一。"""
    profile = get_ag_config(config, ag_id)
    post = profile.get("post", {})
    enabled_plugins = set(post.get("detection_plugins", []))

    plugins = load_plugins(PLUGIN_DIR, enabled_plugins)
    if not plugins:
        return {"staged": 0, "detected": 0}

    # Detect
    detections = []
    for plugin in plugins:
        if "pattern" in plugin:
            try:
                flags = re.DOTALL if plugin.get("flags") == "DOTALL" else 0
                pattern = re.compile(plugin["pattern"], flags)
                for match in pattern.finditer(text):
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
            matched_kws = [kw for kw in plugin.get("keywords", []) if kw in text]
            if matched_kws:
                detections.append({
                    "category": "UNCLASSIFIED_RULING_REQUEST",
                    "doc": "session-text",
                    "note": f"Keyword: {matched_kws[:3]}",
                    "by": ag_id,
                    "_matched_by": plugin["id"],
                    "_confidence": "low",
                })

    # Dedup: drop low if high exists
    high = [d for d in detections if d.get("_confidence") == "high"]
    if high:
        detections = [d for d in detections if d.get("_confidence") != "low"]

    # Gate: only stage high-confidence (marker-based) detections.
    # Low-confidence (keyword-only) → WARN only, do NOT auto-stage.
    low_conf = [d for d in detections if d.get("_confidence") == "low"]
    stageable = [d for d in detections if d.get("_confidence") == "high"]

    if not stageable:
        if low_conf:
            return {"staged": 0, "detected": len(low_conf), "warned": len(low_conf), "note": "low-confidence only, WARN not staged"}
        return {"staged": 0, "detected": 0}

    # Stage (high-confidence only)
    staged = 0
    for d in stageable:
        category = d["category"]
        doc = d.get("doc", "unknown")
        note = d.get("note", "")
        by = d.get("by", ag_id)
        target = d.get("target", "")
        confidence = d.get("_confidence", "high")

        ruling_id = f"RUL-{category}-{doc}"
        if target:
            ruling_id += f"-{target.replace(',', '-')}"

        # Check already staged
        already = False
        if STAGED_LOG.exists():
            with open(STAGED_LOG) as f:
                for line in f:
                    try:
                        row = json.loads(line)
                        if row.get("id") == ruling_id:
                            already = True
                            break
                    except json.JSONDecodeError:
                        continue
        if already:
            continue

        if dry_run:
            staged += 1
            continue

        cmd = ["python3", str(STAGE_TOOL), "--category", category, "--doc", doc, "--note", note, "--by", by]
        if target:
            cmd += ["--target", target]

        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            staged += 1
            if STAGED_LOG.parent.exists():
                with open(STAGED_LOG, "a") as f:
                    f.write(json.dumps({"ts": now_iso(), "id": ruling_id, "category": category, "doc": doc, "by": by, "via": "post-check"}, ensure_ascii=False) + "\n")

    # Auto-push to board
    if staged > 0 and not dry_run and post.get("auto_stage_high_confidence", True):
        subprocess.run(["python3", str(AUTO_PUSH_TOOL)], capture_output=True, text=True, timeout=60)

    return {"staged": staged, "detected": len(stageable), "warned": len(low_conf)}


def action_compliance_check(text, ag_id, config, dry_run=False):
    """合规校验：检测是否有该上台但没上台的情况。"""
    # Heuristic: if text contains ruling-related keywords but no DSH_PENDING_RULING marker
    ruling_keywords = ["需要你裁决", "需要你确认", "需要你签字", "请批准", "是否核准", "请你拍板"]
    has_ruling_keyword = any(kw in text for kw in ruling_keywords)
    has_marker = "[DSH_PENDING_RULING]" in text

    if has_ruling_keyword and not has_marker:
        return {"compliant": False, "issue": "含裁决关键词但无 DSH_PENDING_RULING 标记"}
    return {"compliant": True, "issue": None}


def action_audit_log(text, ag_id, config, dry_run=False, extra=None):
    """审计日志（始终开启）。按 (ag, sha256(text)) 去重：同一 AG 同内容只落一条。"""
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    logfile = AUDIT_DIR / f"audit-{datetime.now().strftime('%Y%m%d')}.jsonl"

    sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""
    duplicate = False
    ts = now_iso()
    text_len = len(text)

    # Dedup: scan existing file for same (ag, sha256) -> skip duplicate write
    seen_keys = set()
    if logfile.exists():
        with open(logfile) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                row_sha = row.get("sha256", "") or ""
                key = (row.get("ag", ""), row_sha)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                if row.get("ag") == ag_id and row_sha == sha256 and row_sha:
                    duplicate = True
                    break

    if duplicate and not dry_run:
        return {"logged": False, "duplicate": True, "sha256": sha256}

    entry = {
        "ts": ts,
        "ag": ag_id,
        "text_len": text_len,
        "sha256": sha256,
        "text_preview": text[:200] if text else "",
        **(extra or {}),
    }
    with open(logfile, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"logged": True, "duplicate": False, "sha256": sha256}


def action_cog_memory_update(text, ag_id, config, dry_run=False):
    """COG 记忆更新（预留，等 COG 引擎落地后实现）。"""
    return {"status": "pending_cog", "note": "等待 COG 引擎落地"}


# === ACTION REGISTRY ===
ACTIONS = {
    "stage_rulings": action_stage_rulings,
    "compliance_check": action_compliance_check,
    "audit_log": action_audit_log,
    "cog_memory_update": action_cog_memory_update,
}


def run_post_check(ag_id, text, config, actions=None, dry_run=False):
    """Run POST-CHECK with specified actions."""
    if actions is None:
        # Default: all except cog_memory_update (not ready yet)
        actions = ["stage_rulings", "compliance_check", "audit_log"]

    results = {}
    for action_name in actions:
        action_fn = ACTIONS.get(action_name)
        if not action_fn:
            results[action_name] = {"error": f"unknown action: {action_name}"}
            continue
        try:
            results[action_name] = action_fn(text, ag_id, config, dry_run=dry_run)
        except Exception as e:
            results[action_name] = {"error": str(e)}

    # Always audit
    if "audit_log" not in results:
        action_audit_log(text, ag_id, config, dry_run=dry_run, extra={"actions": actions, "results": {k: v for k, v in results.items() if k != "audit_log"}})

    return results


def main():
    import argparse
    parser = argparse.ArgumentParser(description="POST-CHECK: AG 输出后统一动作引擎")
    parser.add_argument("--ag", required=True, help="AG id")
    parser.add_argument("--response", help="AG 响应文本（直接传入）")
    parser.add_argument("--response-file", help="AG 响应文本文件路径（避免 ARG_MAX）")
    parser.add_argument("--session", help="session.jsonl 文件路径（从中提取文本）")
    parser.add_argument("--actions", help="逗号分隔的动作列表（默认：stage_rulings,compliance_check,audit_log）")
    parser.add_argument("--dry-run", action="store_true", help="只检测不上台")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args()

    config = load_config()

    # Get text
    text = args.response or ""
    if not text and args.response_file:
        try:
            with open(args.response_file, errors="replace") as f:
                text = f.read()
        except (OSError, IOError):
            pass
    if not text and args.session:
        try:
            with open(args.session, errors="replace") as f:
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
        print("[post-check] no text to process")
        return

    # Parse actions
    actions = None
    if args.actions:
        actions = [a.strip() for a in args.actions.split(",")]

    # Run
    t0 = time.time()
    results = run_post_check(args.ag, text, config, actions=actions, dry_run=args.dry_run)
    elapsed_ms = int((time.time() - t0) * 1000)

    # Output
    if args.json:
        print(json.dumps({"ag": args.ag, "elapsed_ms": elapsed_ms, "results": results}, ensure_ascii=False, indent=2))
    else:
        print(f"[post-check:{args.ag}] {elapsed_ms}ms")
        for action_name, result in results.items():
            if "error" in result:
                print(f"  {action_name}: ❌ {result['error']}")
            elif action_name == "stage_rulings":
                if result["detected"] > 0:
                    print(f"  stage_rulings: ⚡ {result['detected']} detected, {result['staged']} staged")
                else:
                    print(f"  stage_rulings: ✅ no rulings")
            elif action_name == "compliance_check":
                if result.get("compliant"):
                    print(f"  compliance_check: ✅ compliant")
                else:
                    print(f"  compliance_check: ⚠️ {result.get('issue', 'issue found')}")
            elif action_name == "audit_log":
                print(f"  audit_log: ✅ logged")
            else:
                print(f"  {action_name}: {json.dumps(result, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
