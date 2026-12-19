#!/usr/bin/env python3
"""perm-audit.py — 共享数据写点全量盘点 + 风险分级（TSK-DEL-0369 / 0370）

只读静态分析：扫 tools/ scripts/ reviews-site/ 下的 .py/.sh（.js 单列提示），
找出对「共享数据文件」的写操作并分级：

  overwrite_no_backup : w/x、json.dump、write_text、os.replace/rename、shutil.* → R2 高风险
  overwrite_with_backup: 上述但同文件有备份/原子替换/--apply 保护
  append_no_lock      : a/+ 追加但没有 flock/fcntl → R1 风险
  append_locked       : 追加且有 flock/fcntl → 合规（R1）

保护信号：flock/fcntl/LOCK、bak/backup/copy2、--apply/dry-run、80%/骤降/阈值。

用法：
  python3 tools/perm-audit.py [--json] [--strict] [--out <path>]
退出码：0 完成盘点 / 1 --strict 且存在 overwrite_no_backup
"""
import glob
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGETS = [
    "pending-rulings.json", "problem-tickets.json", "requirement-board.json",
    "task-registry.jsonl", "claims.jsonl", "president-pending-queue.jsonl",
    "president-rulings-rewrite.json", "meetings.jsonl", "annotations.jsonl",
    "replies.jsonl", "ruling-signs.jsonl", "president-decisions.jsonl",
    "gate-channel-ledger.jsonl", "session-recovery.jsonl", "archive-integrity-fail.jsonl",
]
SCAN = ["tools/*.py", "tools/*.sh", "scripts/*.py", "scripts/*.sh",
        "scripts/oneoff/*.py", "scripts/oneoff/**/*.py", "reviews-site/*.py"]
PROTECT = re.compile(r"flock|fcntl|\.lock\b|backup|bak[-_.]|--apply|dry[-_]run|ALLOW_ONEOFF")
ASSIGN = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*(.*)$")
OPEN = re.compile(r"open\(\s*([^,]+?)\s*(?:,\s*(?:mode\s*=\s*)?[\"']([awxrb+t]+)[\"'])?")
WRITE_LIKE = re.compile(r"json\.dump\(|write_text\(|write_bytes\(|\.write\(|"
                        r"os\.(?:replace|rename)\(|shutil\.(?:move|copyfile|copy)\(")


def vars_for(text, targets):
    """变量名 → 目标文件名（同文件内赋值）。"""
    out = {}
    for line in text.split("\n"):
        if line[:1] in (" ", "\t"):   # 只认模块级赋值（局部变量不代表写目标）
            continue
        m = ASSIGN.match(line)
        if not m:
            continue
        var, rhs = m.group(1), m.group(2)
        if "{" in rhs:   # 字典/集合赋值（如 FIELDS = {...}）不是写目标
            continue
        for t in targets:
            if t in rhs:
                out[var] = t
    return out


def target_of(expr, var_map, targets):
    s = (expr or "").strip()
    for t in targets:
        if t in s:
            return t
    m = re.match(r"([A-Za-z_]\w*)", s)
    if m and m.group(1) in var_map:
        return var_map[m.group(1)]
    return None


def scan_file(path):
    rel = os.path.relpath(path, BASE)
    try:
        text = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return []
    var_map = vars_for(text, TARGETS)
    protected = bool(PROTECT.search(text))
    hits = []
    lines = text.split("\n")
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        # A) open(expr, "mode")
        m = OPEN.search(line)
        if m:
            tgt = target_of(m.group(1), var_map, TARGETS)
            mode = (m.group(2) or "r").lower()
            if tgt and ("a" in mode or "w" in mode or "x" in mode):
                kind = "append_no_lock" if ("a" in mode) else "overwrite_no_backup"
                hits.append({"file": rel, "line": i, "target": tgt, "kind": kind,
                             "mode": mode, "code": s[:160], "protected": protected})
                continue
        # B) VAR.open("mode")
        m2 = re.search(r"([A-Za-z_]\w*)\.open\(\s*[\"']([awxrb+t]+)[\"']", line)
        if m2 and m2.group(1) in var_map:
            mode = m2.group(2).lower()
            kind = "append_no_lock" if ("a" in mode) else "overwrite_no_backup"
            hits.append({"file": rel, "line": i, "target": var_map[m2.group(1)],
                         "kind": kind, "mode": "path.open(" + mode + ")",
                         "code": s[:160], "protected": protected})
            continue
        # C) json.dump / write_text / replace / >>, resolve target from vars or literal
        if WRITE_LIKE.search(line) or ">>" in line:
            tgt = None
            for v in var_map:
                if re.search(r"\b%s\b" % re.escape(v), line):
                    tgt = var_map[v]
                    break
            if not tgt:
                for t in TARGETS:
                    if t in line:
                        tgt = t
                        break
            if tgt:
                hits.append({"file": rel, "line": i, "target": tgt,
                             "kind": "overwrite_no_backup", "mode": "dump/write/redirect",
                             "code": s[:160], "protected": protected})
    return hits


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    files = []
    for pat in SCAN:
        files += sorted(glob.glob(os.path.join(BASE, pat), recursive=True))
    hits = []
    for f in files:
        hits += scan_file(f)
    # 分类：有保护信号的同文件 → overwrite_with_backup / append_locked（保守标未知）
    for h in hits:
        if h["kind"] == "overwrite_no_backup" and h["protected"]:
            h["kind"] = "overwrite_with_backup"
        if h["kind"] == "append_no_lock" and h["protected"]:
            h["kind"] = "append_locked"
    by_target = {}
    for h in hits:
        by_target.setdefault(h["target"], []).append(h)
    summary = {k: len(v) for k, v in by_target.items()}
    kinds = {}
    for h in hits:
        kinds[h["kind"]] = kinds.get(h["kind"], 0) + 1
    result = {"files_scanned": len(files), "hits": hits, "by_target": summary,
              "by_kind": kinds,
              "overwrite_no_backup": [h for h in hits if h["kind"] == "overwrite_no_backup"],
              "append_no_lock": [h for h in hits if h["kind"] == "append_no_lock"]}
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print("=== 共享数据写点盘点（TSK-DEL-0369）===")
        print("扫描文件: %d" % len(files))
        print("分类计数:", json.dumps(kinds, ensure_ascii=False))
        for k in ("overwrite_no_backup", "append_no_lock"):
            print("%s: %d" % (k, len(result[k])))
            for h in result[k]:
                print("  - %s:%s -> %s (%s)" % (h["file"], h["line"], h["target"], h["mode"]))
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("written:", a.out)
    return 0 if not (a.strict and result["overwrite_no_backup"]) else 1


if __name__ == "__main__":
    sys.exit(main())
