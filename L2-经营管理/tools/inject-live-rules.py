#!/usr/bin/env python3
"""
inject-live-rules.py — 方案1：动态规则注入

每次 AG 响应前运行。检查 live-rules.json 是否变更，输出新增/修改的规则。
AG 看到输出后必须立即执行对应动作。

用法：
  python3 tools/inject-live-rules.py            # 检查规则变更
  python3 tools/inject-live-rules.py --all      # 输出全部规则（不管是否变更）

状态文件：reports/live-rules-last-seen.json（记录 AG 上次看到的规则版本）
"""
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

RULES_FILE = Path("/home/cx/dptest/reports/live-rules.json")
LAST_SEEN = Path("/home/cx/dptest/reports/live-rules-last-seen.json")
SHOW_ALL = "--all" in sys.argv

def now_iso():
    return datetime.now(timezone(timedelta(hours=8))).isoformat()

def load_json(path):
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)

def main():
    rules = load_json(RULES_FILE)
    if not rules:
        print("[inject] live-rules.json not found — no dynamic rules")
        return

    last_seen = load_json(LAST_SEEN)
    last_version = (last_seen or {}).get("version", 0)
    current_version = rules.get("_version", 0)

    if not SHOW_ALL and current_version == last_version:
        print(f"[inject] rules unchanged (v{current_version}) — no new rules to apply")
        return

    # Output new/changed rules
    print(f"[inject] ⚡ DYNAMIC RULES ACTIVE (v{current_version}, updated {rules.get('_updated','?')})")
    print()
    for rule in rules.get("rules", []):
        enforcement = rule.get("enforcement", "soft")
        marker = "🔴 HARD" if enforcement == "hard" else "🟡 SOFT"
        print(f"  [{rule['id']}] {marker}")
        print(f"    触发: {rule['trigger']}")
        print(f"    动作: {rule['action']}")
        print()

    # Update last-seen
    if not SHOW_ALL:
        LAST_SEEN.parent.mkdir(parents=True, exist_ok=True)
        with open(LAST_SEEN, "w") as f:
            json.dump({"version": current_version, "seen_at": now_iso()}, f, ensure_ascii=False)

if __name__ == "__main__":
    main()
